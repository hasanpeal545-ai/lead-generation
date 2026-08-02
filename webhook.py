"""
webhook.py
==========
Where everything is joined together.

Three doors into the app:

  GET  /health              is the server alive? open this in a browser
  POST /webhook/form        the Google Form was submitted
  POST /slack/interactive   you clicked a button in Slack

The whole journey:

  form submitted
      -> read the sheet row            Processing Status: Received
      -> AI decides Hot or Warm        Processing Status: Classified
      -> write the 5 AI columns        Processing Status: Sheet Updated
      -> AI writes the email draft
      -> post it to Slack              Processing Status: Awaiting Approval

  you press Approve
      -> send the email                Processing Status: Email Sent
      -> save to HubSpot               Processing Status: Stored in HubSpot
      -> book the follow-up

  you press Reject
      -> nothing else happens          Processing Status: Rejected

Why background tasks:
  Slack wants an answer within 3 seconds or it shows you an error.
  Sending an email and writing to HubSpot takes longer than that. So
  we answer immediately and do the slow work behind the scenes.
"""

import json
import traceback
import urllib.parse

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

import classifier
import config
import database
import email_sender
import hubspot_handler
import prompts
import scheduler
import sheets
import slack_handler


router = APIRouter()


# ==========================================================
# 1. HELPERS
# ==========================================================

def write_email_draft(lead, lead_temperature, ai_summary):
    """Ask the LLM for the reply email. Returns (subject, body)."""
    prompt_text = prompts.build_email_prompt(lead, lead_temperature,
                                             ai_summary)
    reply = classifier.ask_groq(prompts.EMAIL_SYSTEM, prompt_text)
    answer = classifier.read_json(reply)

    if answer is None or "body" not in answer:
        first_name = lead["full_name"].split()[0]
        subject = "Thanks for reaching out"
        body = (
            "Hi " + first_name + ",\n\n"
            "Thanks for getting in touch about " + lead["company_name"]
            + ". I would love to hear more about what you are trying to "
            "solve.\n\n"
            "Best regards,\n"
            + config.SENDER_NAME + "\n"
            + config.COMPANY_NAME
        )
        return subject, email_sender.tidy_body(body)

    return (answer.get("subject", "Thanks for reaching out"),
            email_sender.tidy_body(answer["body"]))


def draft_for_sheet(subject, body):
    """How the draft is stored in the sheet's Email Draft column."""
    return "Subject: " + subject + "\n\n" + body


def report_failure(row_number, lead_id, step_name, error):
    """Say what broke, in the sheet and in Slack, without crashing."""
    print("FAILED at " + step_name + ": " + str(error))
    traceback.print_exc()

    try:
        if row_number:
            sheets.update_status(row_number, config.STATUS_ERROR)
        if lead_id:
            database.update_status(lead_id, config.STATUS_ERROR)
    except Exception:
        pass

    try:
        slack_handler.send_notification(
            ":warning: Something went wrong while " + step_name
            + " (sheet row " + str(row_number) + "):\n```"
            + str(error)[:500] + "```"
        )
    except Exception:
        pass


# ==========================================================
# 2. A NEW LEAD ARRIVES
# ==========================================================

def process_new_lead(row_number, force=False):
    """Steps 1 to 4 of the workflow. Runs in the background.

    force=True re-runs a row that already has a status. Normally we
    skip those, because the Apps Script and the backup check can both
    spot the same new row and we must not email the client twice.
    """
    lead_id = None

    try:
        # --- step 1: read the row ---
        lead = sheets.get_row(row_number)

        if not force and lead["processing_status"].strip() != "":
            print("Row " + str(row_number) + " already says '"
                  + lead["processing_status"] + "' - skipping")
            return

        sheets.update_status(row_number, config.STATUS_RECEIVED)

        lead_id = database.save_lead(
            row_number=row_number,
            full_name=lead["full_name"],
            email=lead["email_address"],
            company=lead["company_name"],
            business_type=lead["business_type"],
            budget=lead["budget"],
        )
        print("Lead " + str(lead_id) + " received from row " + str(row_number))

        # --- step 2: the AI classifies it ---
        result = classifier.classify(lead)
        sheets.update_status(row_number, config.STATUS_CLASSIFIED)
        print("Lead " + str(lead_id) + " is " + result["lead_temperature"])

        # --- step 3: write the AI columns back ---
        sheets.save_ai_fields(
            row_number,
            result["ai_summary"],
            result["lead_temperature"],
            result["qualification"],
            result["reason"],
            result["recommended_action"],
        )
        sheets.update_status(row_number, config.STATUS_SHEET_UPDATED)

        # --- step 4: write the email draft and ask for approval ---
        subject, body = write_email_draft(
            lead, result["lead_temperature"], result["ai_summary"]
        )

        database.save_draft(lead_id, result["lead_temperature"], subject, body)
        sheets.save_email_draft(row_number, draft_for_sheet(subject, body))

        db_lead = database.get_lead(lead_id)
        slack_ts = slack_handler.send_approval_request(
            lead_id, db_lead, subject, body
        )

        database.save_slack_ts(lead_id, slack_ts)
        database.update_status(lead_id, config.STATUS_AWAITING_APPROVAL)
        sheets.update_status(row_number, config.STATUS_AWAITING_APPROVAL)

        print("Lead " + str(lead_id) + " is waiting for your approval")

    except Exception as error:
        report_failure(row_number, lead_id, "processing a new lead", error)


# ==========================================================
# 2b. THE BACKUP CHECK
#     Runs every config.POLL_SECONDS seconds, started by main.py.
# ==========================================================

def check_for_new_leads():
    """Catch any lead the Apps Script did not deliver.

    Reads the sheet, and runs anything with an empty Processing
    Status. If the Apps Script is working normally this finds
    nothing, because that row already says "Received".
    """
    try:
        waiting = sheets.get_unprocessed_rows()
    except Exception as error:
        print("Backup check could not read the sheet: " + str(error))
        return

    if len(waiting) == 0:
        return

    print("Backup check found " + str(len(waiting))
          + " row(s) the Apps Script missed: " + str(waiting))

    for row_number in waiting:
        process_new_lead(row_number)


# ==========================================================
# 3. YOU PRESSED APPROVE
# ==========================================================

def approve_lead(lead_id, slack_ts):
    """Steps 5 to 7. Runs in the background."""
    lead = database.get_lead(lead_id)
    if lead is None:
        return

    try:
        # --- step 5: send the email ---
        message_id = email_sender.send_email(
            lead["email"], lead["email_subject"], lead["email_body"]
        )
        database.save_message_id(lead_id, message_id)
        database.update_status(lead_id, config.STATUS_EMAIL_SENT)
        sheets.update_status(lead["row_number"], config.STATUS_EMAIL_SENT)
        print("Email sent to " + lead["email"])

        # --- step 6: store in HubSpot ---
        hubspot_handler.save_contact(
            full_name=lead["full_name"],
            email=lead["email"],
            company=lead["company"],
            business_type=lead["business_type"],
            budget=lead["budget"],
            lead_temperature=lead["temperature"],
            email_subject=lead["email_subject"],
            email_body=lead["email_body"],
        )
        database.update_status(lead_id, config.STATUS_STORED_IN_HUBSPOT)
        sheets.update_status(lead["row_number"],
                             config.STATUS_STORED_IN_HUBSPOT)

        slack_handler.send_notification(
            ":white_check_mark: " + lead["full_name"]
            + " has been stored in HubSpot as a "
            + lead["temperature"] + " lead."
        )

        # --- step 7: book the follow-up ---
        run_at = scheduler.schedule_followup(lead_id)

        slack_handler.close_approval_message(
            slack_ts, lead,
            ":white_check_mark: *Approved.* Email sent to "
            + lead["email"] + "\nFollow-up booked for "
            + run_at.strftime("%a %d %b %Y at %I:%M %p") + " (Dhaka time)."
        )

    except Exception as error:
        report_failure(lead["row_number"], lead_id, "approving the lead", error)


# ==========================================================
# 4. YOU PRESSED REJECT
# ==========================================================

def reject_lead(lead_id, slack_ts):
    """No email, no HubSpot, no follow-up. The lead stops here."""
    lead = database.get_lead(lead_id)
    if lead is None:
        return

    try:
        database.update_status(lead_id, config.STATUS_REJECTED)
        sheets.update_status(lead["row_number"], config.STATUS_REJECTED)

        slack_handler.close_approval_message(
            slack_ts, lead,
            ":x: *Rejected.* No email was sent and nothing else will happen."
        )
        print("Lead " + str(lead_id) + " rejected")

    except Exception as error:
        report_failure(lead["row_number"], lead_id, "rejecting the lead", error)


# ==========================================================
# 5. YOU SAVED THE EDIT POPUP
# ==========================================================

def save_edited_draft(lead_id, slack_ts, subject, body):
    """Replace the draft with your edited version."""
    lead = database.get_lead(lead_id)
    if lead is None:
        return

    try:
        database.save_draft(lead_id, lead["temperature"], subject, body)
        sheets.save_email_draft(lead["row_number"],
                                draft_for_sheet(subject, body))

        updated = database.get_lead(lead_id)
        slack_handler.update_approval_message(slack_ts, lead_id, updated,
                                              subject, body)
        print("Lead " + str(lead_id) + " draft edited")

    except Exception as error:
        report_failure(lead["row_number"], lead_id, "saving your edit", error)


# ==========================================================
# 6. THE THREE DOORS
# ==========================================================

@router.get("/health", response_class=HTMLResponse)
def health():
    """A small status page you can open in a browser."""
    waiting = database.get_leads_awaiting_approval()
    followups = database.get_pending_followups()

    rows = ""
    for lead in waiting:
        rows = rows + ("<tr><td>" + str(lead["id"]) + "</td><td>"
                       + str(lead["full_name"]) + "</td><td>"
                       + str(lead["temperature"]) + "</td><td>"
                       + str(lead["status"]) + "</td></tr>")
    if rows == "":
        rows = "<tr><td colspan='4'>Nothing waiting</td></tr>"

    job_rows = ""
    for job in scheduler.list_jobs():
        job_rows = job_rows + ("<tr><td>" + job["id"] + "</td><td>"
                               + job["next_run"] + "</td></tr>")
    if job_rows == "":
        job_rows = "<tr><td colspan='2'>No jobs</td></tr>"

    return """
<html>
<head><title>Lead Automation</title></head>
<body style="font-family: sans-serif; max-width: 700px; margin: 40px auto;">
  <h1>Lead automation is running</h1>
  <table border="1" cellpadding="8" cellspacing="0">
    <tr><td>LLM model</td><td>""" + config.GROQ_MODEL + """</td></tr>
    <tr><td>Sheet tab</td><td>""" + config.SHEET_TAB_NAME + """</td></tr>
    <tr><td>Sends email as</td><td>""" + config.GMAIL_ADDRESS + """</td></tr>
    <tr><td>Follow-up after</td><td>""" + str(config.FOLLOWUP_DAYS) + """ days at """ + str(config.FOLLOWUP_SEND_HOUR) + """:00 """ + config.TIMEZONE + """</td></tr>
    <tr><td>Follow-ups booked</td><td>""" + str(len(followups)) + """</td></tr>
  </table>

  <h2>Waiting for your approval in Slack</h2>
  <table border="1" cellpadding="8" cellspacing="0">
    <tr><th>id</th><th>name</th><th>temperature</th><th>status</th></tr>
    """ + rows + """
  </table>

  <h2>Scheduled jobs</h2>
  <table border="1" cellpadding="8" cellspacing="0">
    <tr><th>job</th><th>next run</th></tr>
    """ + job_rows + """
  </table>

  <h2>Endpoints</h2>
  <ul>
    <li><code>POST /webhook/form</code> - Google Form submitted</li>
    <li><code>POST /slack/interactive</code> - Slack button clicked</li>
  </ul>
</body>
</html>
"""


@router.post("/webhook/form")
async def form_webhook(request: Request, background_tasks: BackgroundTasks):
    """Called by the Google Apps Script when the form is submitted.

    Expects JSON like:
        {"secret": "...", "row_number": 5}

    row_number is optional. Without it we take the newest row.
    """
    try:
        data = await request.json()
    except Exception:
        data = {}

    # Check our shared word, if one is set
    if config.FORM_WEBHOOK_SECRET != "":
        if data.get("secret", "") != config.FORM_WEBHOOK_SECRET:
            raise HTTPException(status_code=401, detail="wrong secret")

    row_number = data.get("row_number")
    if row_number is None:
        row_number = sheets.get_last_row_number()
    row_number = int(row_number)

    if row_number < 2:
        raise HTTPException(status_code=400, detail="row 1 is the header")

    # Answer straight away, then do the slow work
    background_tasks.add_task(process_new_lead, row_number)

    return {"ok": True, "row_number": row_number,
            "message": "Lead is being processed"}


@router.post("/slack/interactive")
async def slack_interactive(request: Request,
                            background_tasks: BackgroundTasks):
    """Called by Slack when you click a button or save the edit popup."""
    raw_body = await request.body()

    # --- make sure this really came from Slack ---
    timestamp = request.headers.get("X-Slack-Request-Timestamp", "")
    signature = request.headers.get("X-Slack-Signature", "")

    if not slack_handler.verify_request(raw_body, timestamp, signature):
        raise HTTPException(status_code=401, detail="bad Slack signature")

    # Slack sends this as form data: payload=<json>
    form = urllib.parse.parse_qs(raw_body.decode("utf-8"))
    payload = json.loads(form["payload"][0])

    kind = payload.get("type", "")

    # --- you saved the edit popup ---
    if kind == "view_submission":
        edit = slack_handler.read_modal_submit(payload)
        background_tasks.add_task(
            save_edited_draft, edit["lead_id"], edit["slack_ts"],
            edit["subject"], edit["body"]
        )
        # Tells Slack to close the popup
        return JSONResponse({"response_action": "clear"})

    # --- you clicked a button ---
    if kind == "block_actions":
        click = slack_handler.read_button_click(payload)

        if click["action"] == slack_handler.ACTION_EDIT:
            # The popup must open within 3 seconds, so do it now,
            # not in the background.
            lead = database.get_lead(click["lead_id"])
            if lead is not None:
                slack_handler.open_edit_modal(
                    click["trigger_id"], click["lead_id"],
                    click["slack_ts"], lead["email_subject"],
                    lead["email_body"]
                )
            return JSONResponse({"ok": True})

        if click["action"] == slack_handler.ACTION_APPROVE:
            background_tasks.add_task(approve_lead, click["lead_id"],
                                      click["slack_ts"])
            return JSONResponse({"ok": True})

        if click["action"] == slack_handler.ACTION_REJECT:
            background_tasks.add_task(reject_lead, click["lead_id"],
                                      click["slack_ts"])
            return JSONResponse({"ok": True})

    return JSONResponse({"ok": True})


# ==========================================================
# 7. SELF TEST
#    Run:  venv\Scripts\python.exe webhook.py
#
#    Uses FastAPI's TestClient, so no server has to be started.
#    It DOES run the real flow on the newest sheet row: the sheet
#    is updated and a real Slack message is posted.
# ==========================================================

if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    database.setup_database()

    print("=" * 72)
    print("  TEST 1 - THE HEALTH PAGE")
    print("=" * 72)
    response = client.get("/health")
    print("  GET /health -> " + str(response.status_code))
    print("  Page contains the model name: "
          + str(config.GROQ_MODEL in response.text))

    print()
    print("=" * 72)
    print("  TEST 2 - SECURITY")
    print("=" * 72)

    response = client.post("/webhook/form", json={"row_number": 2})
    print("  form webhook with NO secret      -> " + str(response.status_code)
          + "  (401 is correct)")

    response = client.post("/webhook/form",
                           json={"secret": "wrong", "row_number": 2})
    print("  form webhook with WRONG secret   -> " + str(response.status_code)
          + "  (401 is correct)")

    response = client.post("/slack/interactive",
                           data={"payload": "{}"})
    print("  slack door with no signature     -> " + str(response.status_code)
          + "  (401 is correct)")

    print()
    print("=" * 72)
    print("  TEST 3 - THE REAL FLOW ON YOUR NEWEST SHEET ROW")
    print("=" * 72)

    row = sheets.get_last_row_number()
    print("  Newest row in the sheet: " + str(row))
    print("  Sending it through the webhook...")
    print()

    response = client.post("/webhook/form",
                           json={"secret": config.FORM_WEBHOOK_SECRET,
                                 "row_number": row})
    print("  Webhook answered: " + str(response.status_code) + " "
          + str(response.json()))
    print()
    print("  (the background work has now finished - see the log above)")

    print()
    print("-" * 72)
    print("  WHAT THE SHEET SAYS NOW")
    print("-" * 72)
    saved = sheets.get_row(row)
    for key in ["lead_temperature", "qualification", "processing_status"]:
        print("    " + key.ljust(20) + str(saved[key]))
    print("    ai_summary          " + str(saved["ai_summary"])[:60] + "...")
    print("    email_draft         " + str(saved["email_draft"])[:60] + "...")

    print()
    print("=" * 72)
    if saved["processing_status"] == config.STATUS_AWAITING_APPROVAL:
        print("  RESULT: STEP 12 PASSED")
        print("  Go and look at Slack - a real approval message is waiting.")
    else:
        print("  RESULT: status is '" + str(saved["processing_status"])
              + "', expected '" + config.STATUS_AWAITING_APPROVAL + "'")
    print("=" * 72)
