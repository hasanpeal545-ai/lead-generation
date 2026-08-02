"""
database.py
===========
The ONLY file that touches SQLite. All SQL lives here.

Why we need it:
  - A Slack approval can be clicked hours later. If the server restarts
    in between, the lead data must still be there.
  - A follow-up is scheduled 3 business days ahead. That schedule must
    survive a restart too.

Other files just call simple functions:

    import database
    lead_id = database.save_lead(...)
    lead = database.get_lead(lead_id)

Two tables:
  leads      -> one row per form submission
  followups  -> one row per scheduled follow-up email
"""

import sqlite3
import datetime
import pytz

import config


# ==========================================================
# 1. CONNECTION
# ==========================================================

def get_connection():
    """Open a fresh connection to leads.db.

    We open a new connection every time instead of keeping one open.
    Reason: APScheduler runs jobs in a different thread, and SQLite
    does not like one connection being shared across threads.
    """
    conn = sqlite3.connect(config.DATABASE_PATH)
    conn.row_factory = sqlite3.Row      # lets us read columns by name
    return conn


def now_text():
    """Current time in Asia/Dhaka as plain text."""
    dhaka = pytz.timezone(config.TIMEZONE)
    return datetime.datetime.now(dhaka).strftime("%Y-%m-%d %H:%M:%S")


def row_to_dict(row):
    """Turn a database row into a normal Python dictionary."""
    if row is None:
        return None
    return dict(row)


# ==========================================================
# 2. CREATE TABLES
#    Safe to run every time the app starts.
# ==========================================================

def setup_database():
    """Create the tables if they do not exist yet."""
    conn = get_connection()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS leads (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            row_number      INTEGER,
            full_name       TEXT,
            email           TEXT,
            company         TEXT,
            business_type   TEXT,
            budget          TEXT,
            temperature     TEXT,
            email_subject   TEXT,
            email_body      TEXT,
            message_id      TEXT,
            slack_ts        TEXT,
            status          TEXT,
            created_at      TEXT
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS followups (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            lead_id         INTEGER,
            run_at          TEXT,
            sent            INTEGER,
            created_at      TEXT
        )
    """)

    # For databases created before message_id existed
    add_column_if_missing(conn, "leads", "message_id", "TEXT")

    conn.commit()
    conn.close()


def add_column_if_missing(conn, table_name, column_name, column_type):
    """Add a column to an existing table, but only if it is not there.

    SQLite's CREATE TABLE IF NOT EXISTS does nothing when the table
    already exists, so a new column has to be added separately.
    """
    rows = conn.execute("PRAGMA table_info(" + table_name + ")").fetchall()
    existing = [row["name"] for row in rows]

    if column_name not in existing:
        conn.execute("ALTER TABLE " + table_name
                     + " ADD COLUMN " + column_name + " " + column_type)


# ==========================================================
# 3. LEADS - write
# ==========================================================

def save_lead(row_number, full_name, email, company, business_type, budget):
    """Save a new lead and return its id."""
    conn = get_connection()
    cursor = conn.execute("""
        INSERT INTO leads (
            row_number, full_name, email, company, business_type,
            budget, temperature, email_subject, email_body,
            message_id, slack_ts, status, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, '', '', '', '', '', ?, ?)
    """, (
        row_number, full_name, email, company, business_type,
        budget, config.STATUS_RECEIVED, now_text()
    ))
    lead_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return lead_id


def save_draft(lead_id, temperature, subject, body):
    """Store the AI classification result and the email draft."""
    conn = get_connection()
    conn.execute("""
        UPDATE leads
        SET temperature = ?, email_subject = ?, email_body = ?
        WHERE id = ?
    """, (temperature, subject, body, lead_id))
    conn.commit()
    conn.close()


def save_slack_ts(lead_id, slack_ts):
    """Remember which Slack message belongs to this lead."""
    conn = get_connection()
    conn.execute("UPDATE leads SET slack_ts = ? WHERE id = ?", (slack_ts, lead_id))
    conn.commit()
    conn.close()


def update_email_body(lead_id, body):
    """Replace the draft with the version the owner edited in Slack."""
    conn = get_connection()
    conn.execute("UPDATE leads SET email_body = ? WHERE id = ?", (body, lead_id))
    conn.commit()
    conn.close()


def save_message_id(lead_id, message_id):
    """Remember the Message-ID of the email we sent.

    The follow-up email points back at this id so Gmail shows both
    emails in the same conversation thread.
    """
    conn = get_connection()
    conn.execute("UPDATE leads SET message_id = ? WHERE id = ?",
                 (message_id, lead_id))
    conn.commit()
    conn.close()


def update_status(lead_id, status):
    """Update the Processing Status of a lead."""
    conn = get_connection()
    conn.execute("UPDATE leads SET status = ? WHERE id = ?", (status, lead_id))
    conn.commit()
    conn.close()


# ==========================================================
# 4. LEADS - read
# ==========================================================

def get_lead(lead_id):
    """Get one lead as a dictionary. Returns None if not found."""
    conn = get_connection()
    row = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
    conn.close()
    return row_to_dict(row)


def get_lead_by_slack_ts(slack_ts):
    """Find the lead that a Slack button click belongs to."""
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM leads WHERE slack_ts = ?", (slack_ts,)
    ).fetchone()
    conn.close()
    return row_to_dict(row)


def get_leads_awaiting_approval():
    """All leads that are still waiting for a Slack decision."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM leads WHERE status = ? ORDER BY id",
        (config.STATUS_AWAITING_APPROVAL,)
    ).fetchall()
    conn.close()
    return [row_to_dict(row) for row in rows]


# ==========================================================
# 5. FOLLOW-UPS
# ==========================================================

def add_followup(lead_id, run_at):
    """Schedule a follow-up. run_at is text: 'YYYY-MM-DD HH:MM:SS'."""
    conn = get_connection()
    cursor = conn.execute("""
        INSERT INTO followups (lead_id, run_at, sent, created_at)
        VALUES (?, ?, 0, ?)
    """, (lead_id, run_at, now_text()))
    followup_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return followup_id


def get_pending_followups():
    """All follow-ups that have not been sent yet.

    main.py calls this on startup to put them back into APScheduler.
    """
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM followups WHERE sent = 0 ORDER BY run_at"
    ).fetchall()
    conn.close()
    return [row_to_dict(row) for row in rows]


def mark_followup_sent(followup_id):
    """Mark a follow-up as done so it never runs twice."""
    conn = get_connection()
    conn.execute("UPDATE followups SET sent = 1 WHERE id = ?", (followup_id,))
    conn.commit()
    conn.close()


def delete_lead(lead_id):
    """Remove a lead and its follow-ups. Used for cleaning up test data."""
    conn = get_connection()
    conn.execute("DELETE FROM followups WHERE lead_id = ?", (lead_id,))
    conn.execute("DELETE FROM leads WHERE id = ?", (lead_id,))
    conn.commit()
    conn.close()


# ==========================================================
# 6. SELF TEST
#    Run:  venv\Scripts\python.exe database.py
#    It creates a fake lead, walks it through the whole flow,
#    prints what is stored, then deletes the test data.
# ==========================================================

if __name__ == "__main__":
    print("=" * 62)
    print("  DATABASE SELF TEST")
    print("=" * 62)
    print("  File: " + config.DATABASE_PATH)
    print()

    setup_database()
    print("  1. Tables created (or already existed)")

    # --- create a fake lead ---
    lead_id = save_lead(
        row_number=99,
        full_name="Test Person",
        email="test@example.com",
        company="Test Company Ltd",
        business_type="E-commerce",
        budget="$1500"
    )
    print("  2. Lead saved with id = " + str(lead_id))

    # --- classification + draft ---
    save_draft(lead_id, "Hot", "Let's talk this week",
               "Hi Test Person, we would love to schedule a call...")
    update_status(lead_id, config.STATUS_CLASSIFIED)
    print("  3. Draft + temperature saved")

    # --- slack ---
    save_slack_ts(lead_id, "1234567890.123456")
    update_status(lead_id, config.STATUS_AWAITING_APPROVAL)
    print("  4. Slack message id saved")

    # --- owner edited the text in Slack ---
    update_email_body(lead_id, "Hi Test Person, EDITED BY OWNER in Slack.")
    print("  5. Edited email body saved")

    # --- follow-up ---
    followup_id = add_followup(lead_id, "2026-08-06 10:00:00")
    print("  6. Follow-up scheduled with id = " + str(followup_id))

    # --- read everything back ---
    print()
    print("-" * 62)
    print("  WHAT IS STORED IN THE 'leads' TABLE")
    print("-" * 62)
    lead = get_lead(lead_id)
    for key in lead:
        print("  " + key.ljust(16) + str(lead[key]))

    print()
    print("-" * 62)
    print("  LOOKUP BY SLACK MESSAGE ID (this is how a button click works)")
    print("-" * 62)
    found = get_lead_by_slack_ts("1234567890.123456")
    print("  Found lead: " + found["full_name"] + "  (" + found["temperature"] + ")")

    print()
    print("-" * 62)
    print("  PENDING FOLLOW-UPS (what main.py reloads after a restart)")
    print("-" * 62)
    for item in get_pending_followups():
        print("  followup id " + str(item["id"])
              + "  ->  lead " + str(item["lead_id"])
              + "  at " + item["run_at"]
              + "  sent=" + str(item["sent"]))

    # --- mark it sent ---
    mark_followup_sent(followup_id)
    still_pending = len(get_pending_followups())
    print()
    print("  After marking it sent, pending follow-ups = " + str(still_pending))

    # --- clean up so the real database stays empty ---
    delete_lead(lead_id)
    print("  Test data deleted. Database is clean again.")

    print()
    print("=" * 62)
    if get_lead(lead_id) is None:
        print("  RESULT: STEP 4 PASSED")
    else:
        print("  RESULT: FAILED - test data was not removed")
    print("=" * 62)
