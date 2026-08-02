"""
scheduler.py
============
Sends the follow-up email a few days after the first one.

The rules:
  - timezone is Asia/Dhaka (UTC+6)
  - the wait is config.FOLLOWUP_DAYS days, counting all 7 days of the
    week. Set config.FOLLOWUP_SKIP_WEEKENDS = True to count only
    Monday to Friday instead.
  - it always goes out at config.FOLLOWUP_SEND_HOUR, so a client
    never gets an email at 3 in the morning
  - the follow-up refers back to the first email
  - it goes into the same Gmail thread as the first email

Surviving a restart:
  Every scheduled follow-up is written to SQLite before the job is
  handed to APScheduler. If the server stops, main.py calls
  restore_followups() on the next start and puts them back.

Other files call two functions:

    import scheduler
    scheduler.start()                  # once, from main.py
    scheduler.schedule_followup(lead_id)   # after the email is sent
"""

import datetime
import json

import pytz
from apscheduler.schedulers.background import BackgroundScheduler

import classifier
import config
import database
import email_sender
import hubspot_handler
import prompts
import sheets
import slack_handler


DHAKA = pytz.timezone(config.TIMEZONE)
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"

scheduler = BackgroundScheduler(timezone=DHAKA)


# ==========================================================
# 1. BUSINESS DAY MATHS  (no scheduler involved, easy to test)
# ==========================================================

def now_in_dhaka():
    """The current time in Asia/Dhaka."""
    return datetime.datetime.now(DHAKA)


def is_business_day(some_date):
    """True for Monday to Friday. weekday(): Monday is 0, Sunday is 6."""
    return some_date.weekday() < 5


def add_days(start_time, days, skip_weekends=None):
    """Move forward by a number of days.

    skip_weekends = False -> every day counts, all 7 days of the week
                             Monday + 3 -> Thursday
                             Friday + 3 -> Monday

    skip_weekends = True  -> Saturday and Sunday do not count, so the
                             answer always lands Monday to Friday
                             Friday + 3 -> Wednesday

    Leave skip_weekends out and it follows config.FOLLOWUP_SKIP_WEEKENDS.
    """
    if skip_weekends is None:
        skip_weekends = config.FOLLOWUP_SKIP_WEEKENDS

    if not skip_weekends:
        return start_time + datetime.timedelta(days=days)

    result = start_time
    counted = 0

    while counted < days:
        result = result + datetime.timedelta(days=1)
        if is_business_day(result):
            counted = counted + 1

    return result


def followup_time_for(start_time=None):
    """When the follow-up for an email sent now should go out.

    The hour is forced to config.FOLLOWUP_SEND_HOUR so a follow-up
    never lands in the client's inbox in the middle of the night.
    """
    if start_time is None:
        start_time = now_in_dhaka()

    run_at = add_days(start_time, config.FOLLOWUP_DAYS)

    # None means "keep the same time of day as the first email"
    if config.FOLLOWUP_SEND_HOUR is not None:
        run_at = run_at.replace(hour=config.FOLLOWUP_SEND_HOUR,
                                minute=config.FOLLOWUP_SEND_MINUTE,
                                second=0, microsecond=0)

    return run_at


def to_text(when):
    """Datetime -> 'YYYY-MM-DD HH:MM:SS' for storing in SQLite."""
    return when.strftime(TIME_FORMAT)


def from_text(text):
    """'YYYY-MM-DD HH:MM:SS' from SQLite -> a Dhaka datetime."""
    plain = datetime.datetime.strptime(text, TIME_FORMAT)
    return DHAKA.localize(plain)


# ==========================================================
# 2. WRITE THE FOLLOW-UP EMAIL
# ==========================================================

def write_followup_email(lead):
    """Ask the LLM for the follow-up text.

    Returns (subject, body). Falls back to a simple hand-written
    email if the LLM answer cannot be read, so a lead is never
    left without a follow-up.
    """
    prompt_text = prompts.build_followup_prompt(
        {
            "full_name": lead["full_name"],
            "company_name": lead["company"],
            "problem": "",
        },
        lead["email_subject"],
        lead["email_body"],
    )

    reply = classifier.ask_groq(prompts.EMAIL_SYSTEM, prompt_text)
    answer = classifier.read_json(reply)

    if answer is None or "body" not in answer:
        first_name = lead["full_name"].split()[0]
        subject = "Re: " + lead["email_subject"]
        body = (
            "Hi " + first_name + ",\n\n"
            "I wanted to follow up on my earlier email about "
            + lead["company"] + ". Are you still looking at this?\n\n"
            "Even a one-line reply helps me know how to be useful.\n\n"
            "Best regards,\n"
            + config.SENDER_NAME + "\n"
            + config.COMPANY_NAME
        )
        return subject, email_sender.tidy_body(body)

    subject = answer.get("subject", "Re: " + lead["email_subject"])
    return subject, email_sender.tidy_body(answer["body"])


# ==========================================================
# 3. THE JOB THAT RUNS LATER
# ==========================================================

def send_followup(followup_id, lead_id):
    """Runs 3 business days after the first email.

    Everything is wrapped in try/except: a failure here must never
    take the whole app down, because it runs in a background thread.
    """
    try:
        lead = database.get_lead(lead_id)
        if lead is None:
            print("Follow-up skipped: lead " + str(lead_id) + " is gone.")
            return

        subject, body = write_followup_email(lead)

        # Reply to the first email so Gmail keeps one conversation
        email_sender.send_email(
            lead["email"], subject, body,
            reply_to_message_id=lead.get("message_id"),
        )

        # Keep HubSpot's history complete
        hubspot_handler.add_email_to_history(lead["email"], subject, body)

        # Tell the sheet and the database
        sheets.update_status(lead["row_number"], config.STATUS_FOLLOWUP_SENT)
        database.update_status(lead_id, config.STATUS_FOLLOWUP_SENT)
        database.mark_followup_sent(followup_id)

        slack_handler.send_notification(
            ":envelope: Follow-up email sent to " + lead["full_name"]
            + " (" + lead["email"] + ")."
        )

        print("Follow-up sent to " + lead["email"])

    except Exception as error:
        print("Follow-up FAILED for lead " + str(lead_id) + ": " + str(error))
        try:
            slack_handler.send_notification(
                ":warning: Follow-up email failed for lead "
                + str(lead_id) + ": " + str(error)[:200]
            )
        except Exception:
            pass


# ==========================================================
# 4. SCHEDULING
# ==========================================================

def job_id_for(followup_id):
    """The name APScheduler uses for this job."""
    return "followup_" + str(followup_id)


def schedule_followup(lead_id, run_at=None):
    """Book the follow-up for a lead. Call this after the email is sent.

    Returns the datetime it will run.
    """
    if run_at is None:
        run_at = followup_time_for()

    # Save it first, so a crash right now still leaves a record
    followup_id = database.add_followup(lead_id, to_text(run_at))

    scheduler.add_job(
        send_followup,
        trigger="date",
        run_date=run_at,
        args=[followup_id, lead_id],
        id=job_id_for(followup_id),
        replace_existing=True,
    )

    return run_at


def restore_followups():
    """Put unsent follow-ups back after a restart.

    Anything whose time already passed while the server was off is
    run 1 minute from now instead of being lost.
    """
    restored = 0
    pending = database.get_pending_followups()
    now = now_in_dhaka()

    for item in pending:
        run_at = from_text(item["run_at"])

        if run_at < now:
            run_at = now + datetime.timedelta(minutes=1)

        scheduler.add_job(
            send_followup,
            trigger="date",
            run_date=run_at,
            args=[item["id"], item["lead_id"]],
            id=job_id_for(item["id"]),
            replace_existing=True,
        )
        restored = restored + 1

    return restored


def cancel_followup(followup_id):
    """Remove a booked follow-up (used when a lead is rejected)."""
    try:
        scheduler.remove_job(job_id_for(followup_id))
        return True
    except Exception:
        return False


def start_polling(check_function):
    """Run check_function over and over, every config.POLL_SECONDS.

    main.py passes in webhook.check_for_new_leads. We take it as an
    argument instead of importing webhook here, because webhook.py
    already imports this file and two files cannot import each other.

    max_instances=1 stops a slow check from piling up on itself.
    """
    if config.POLL_SECONDS <= 0:
        return False

    scheduler.add_job(
        check_function,
        trigger="interval",
        seconds=config.POLL_SECONDS,
        id="backup_sheet_check",
        replace_existing=True,
        max_instances=1,
    )
    return True


def list_jobs():
    """Every job currently waiting, as plain dictionaries."""
    jobs = []
    for job in scheduler.get_jobs():
        jobs.append({
            "id": job.id,
            "next_run": job.next_run_time.strftime("%Y-%m-%d %I:%M %p %Z"),
        })
    return jobs


# ==========================================================
# 5. START AND STOP
# ==========================================================

def start():
    """Start the scheduler and reload anything that was pending."""
    if not scheduler.running:
        scheduler.start()
    return restore_followups()


def shutdown():
    """Stop the scheduler cleanly."""
    if scheduler.running:
        scheduler.shutdown(wait=False)


# ==========================================================
# 6. SELF TEST
#    Run:  venv\Scripts\python.exe scheduler.py
#    Nothing is emailed. It only proves the date maths, the
#    scheduling, and that a restart brings jobs back.
# ==========================================================

if __name__ == "__main__":
    print("=" * 72)
    print("  PART 1 - DATE MATHS")
    print("=" * 72)
    print("  Wait            : " + str(config.FOLLOWUP_DAYS) + " days")
    print("  Skip weekends   : " + str(config.FOLLOWUP_SKIP_WEEKENDS)
          + "   (False = all 7 days count)")
    print("  Send at         : "
          + str(config.FOLLOWUP_SEND_HOUR).rjust(2, "0") + ":"
          + str(config.FOLLOWUP_SEND_MINUTE).rjust(2, "0") + " Dhaka time")
    print()
    print("  First email sent at 11:47 PM  ->  follow-up goes out:")
    print()

    # A known Monday, so the weekday names are easy to check.
    # Late at night on purpose, to show the hour being corrected.
    monday = DHAKA.localize(datetime.datetime(2026, 8, 3, 23, 47, 0))

    for offset in range(0, 7):
        start_day = monday + datetime.timedelta(days=offset)
        end_day = followup_time_for(start_day)
        print("  " + start_day.strftime("%a %d %b %I:%M %p")
              + "   ->   " + end_day.strftime("%a %d %b %I:%M %p"))

    print()
    print("  Weekends are counted like any other day, and the time is")
    print("  always pulled back to the morning.")

    print()
    print("=" * 72)
    print("  PART 2 - SCHEDULING A REAL JOB")
    print("=" * 72)

    database.setup_database()

    # A throwaway lead so we do not touch anything real
    test_lead_id = database.save_lead(
        row_number=999,
        full_name="Scheduler Test",
        email="nobody@example.com",
        company="Test Co",
        business_type="Testing",
        budget="$0",
    )
    print("  Temporary lead created, id = " + str(test_lead_id))

    scheduler.start()
    print("  Scheduler started. Timezone = " + str(scheduler.timezone))

    right_now = now_in_dhaka()
    run_at = schedule_followup(test_lead_id)

    print()
    print("  Email would be sent : " + right_now.strftime("%a %d %b %Y, %I:%M %p"))
    print("  Follow-up booked for: " + run_at.strftime("%a %d %b %Y, %I:%M %p"))
    print("  Waiting             : " + str(config.FOLLOWUP_DAYS) + " days")

    print()
    print("  Jobs waiting in APScheduler:")
    for job in list_jobs():
        print("    " + job["id"] + "  ->  " + job["next_run"])

    print()
    print("=" * 72)
    print("  PART 3 - DOES IT SURVIVE A RESTART?")
    print("=" * 72)

    print("  Saved in SQLite:")
    for item in database.get_pending_followups():
        print("    followup " + str(item["id"]) + "  lead " + str(item["lead_id"])
              + "  at " + item["run_at"] + "  sent=" + str(item["sent"]))

    print()
    print("  Pretending the server stopped...")
    shutdown()
    scheduler.remove_all_jobs()
    print("  Jobs in memory now: " + str(len(list_jobs())))

    print()
    print("  Starting again and reloading from SQLite...")
    scheduler.start()
    count = restore_followups()
    print("  Restored " + str(count) + " job(s):")
    for job in list_jobs():
        print("    " + job["id"] + "  ->  " + job["next_run"])

    # --- clean up so nothing fires later ---
    scheduler.remove_all_jobs()
    shutdown()
    database.delete_lead(test_lead_id)

    print()
    print("  Test data deleted. Pending follow-ups left: "
          + str(len(database.get_pending_followups())))

    print()
    print("=" * 72)
    if count == 1:
        print("  RESULT: STEP 11 PASSED")
    else:
        print("  RESULT: expected 1 restored job, got " + str(count))
    print("=" * 72)
