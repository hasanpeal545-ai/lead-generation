"""
config.py
=========
The ONLY file that reads the .env file.

Every other file gets its values from here:

    import config
    print(config.GROQ_API_KEY)

Two kinds of things live here:
  1. CREDENTIALS  - secret, loaded from .env
  2. SETTINGS     - not secret, written directly in this file
"""

import os
from dotenv import load_dotenv

# The folder this file sits in (so the app works from any directory)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Read the .env file into the environment
load_dotenv(os.path.join(BASE_DIR, ".env"))


# ==========================================================
# 1. CREDENTIALS  (from .env - never hardcode these)
# ==========================================================

# ---------- Groq (LLM) ----------
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")

# ---------- Google Sheets ----------
GOOGLE_SHEET_ID = os.getenv("GOOGLE_SHEET_ID", "")
GOOGLE_SERVICE_ACCOUNT_JSON = os.getenv(
    "GOOGLE_SERVICE_ACCOUNT_JSON", "./service_account.json"
)

# ---------- Gmail (SMTP) ----------
GMAIL_ADDRESS = os.getenv("GMAIL_ADDRESS", "")

# Google shows the App Password in 4 groups with spaces.
# We remove the spaces so it works either way.
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "")

# ---------- Slack ----------
SLACK_BOT_TOKEN = os.getenv("SLACK_BOT_TOKEN", "")
SLACK_CHANNEL_ID = os.getenv("SLACK_CHANNEL_ID", "")
SLACK_SIGNING_SECRET = os.getenv("SLACK_SIGNING_SECRET", "")

# ---------- Our own webhook password ----------
# The form webhook sits on a public URL, so anyone who finds it could
# make us run classifications. The Google Apps Script sends this same
# word back to prove the request is really from your form.
# Leave it empty to turn the check off.
FORM_WEBHOOK_SECRET = os.getenv("FORM_WEBHOOK_SECRET", "")

# ---------- HubSpot ----------
HUBSPOT_API_TOKEN = os.getenv("HUBSPOT_API_TOKEN", "")


# ==========================================================
# 2. SETTINGS  (not secret - change them right here)
# ==========================================================

# ---------- Google Sheet ----------
# "BrightPath Lead Database" is the name of the whole spreadsheet file.
# The tab inside it is the one Google Forms created automatically.
SHEET_TAB_NAME = "Form Responses 1"

# ---------- LLM ----------
# The original plan was "llama3-70b-8192", but Groq decommissioned it.
# This is Groq's own replacement: same Llama family, same 70B size.
GROQ_MODEL = "llama-3.3-70b-versatile"
GROQ_TEMPERATURE = 0.3          # low = steady, predictable answers
GROQ_MAX_RETRIES = 3            # Groq free tier has rate limits

# ---------- Your company (used in every email) ----------
# TODO: confirm these three lines - they go out to real clients.
COMPANY_NAME = "BrightPath"
SENDER_NAME = "Peal Hasan"
COMPANY_SERVICES = "AI-powered business automation for small and mid-size companies"

# ---------- Lead rules ----------
BUDGET_THRESHOLD = 1000         # USD per month: >= 1000 can be Hot

# ---------- Follow-up ----------
TIMEZONE = "Asia/Dhaka"         # UTC+6
FOLLOWUP_DAYS = 3               # how many days to wait after the first email

# Do weekends count?
#   False = all 7 days of the week count (Saturday and Sunday included)
#   True  = only Monday to Friday count
FOLLOWUP_SKIP_WEEKENDS = False

# What time of day the follow-up goes out, in Dhaka time.
# A fixed morning hour keeps emails out of the middle of the night.
#   None = the same time of day the first email was sent
FOLLOWUP_SEND_HOUR = 10
FOLLOWUP_SEND_MINUTE = 0

# ---------- Gmail SMTP ----------
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465                 # 465 = SSL

# ---------- HubSpot ----------
HUBSPOT_BASE_URL = "https://api.hubapi.com"

# ---------- Safety net ----------
# The Google Apps Script pushes new leads to us the moment the form is
# submitted. If that ever stops working, this backup check finds any
# row with an empty Processing Status and runs it anyway.
#   POLL_SECONDS = 0  turns the backup check off
POLL_SECONDS = 60

# ---------- Local database ----------
DATABASE_PATH = "leads.db"


# ==========================================================
# 3. PROCESSING STATUS  (exact text written to the Sheet)
#    Always use these constants - never type the text by hand.
# ==========================================================

STATUS_RECEIVED = "Received"
STATUS_CLASSIFIED = "Classified"
STATUS_SHEET_UPDATED = "Sheet Updated"
STATUS_AWAITING_APPROVAL = "Awaiting Approval"
STATUS_REJECTED = "Rejected"
STATUS_EMAIL_SENT = "Email Sent"
STATUS_STORED_IN_HUBSPOT = "Stored in HubSpot"
STATUS_FOLLOWUP_SENT = "Follow-up Sent"

# Not in the original plan, but a row must never get stuck with no
# explanation. If a step crashes, the sheet says so and Slack tells you.
STATUS_ERROR = "Error"


# ==========================================================
# 4. PATH HELPERS
#    Turn relative paths into full paths.
# ==========================================================

if not os.path.isabs(GOOGLE_SERVICE_ACCOUNT_JSON):
    GOOGLE_SERVICE_ACCOUNT_JSON = os.path.join(BASE_DIR, GOOGLE_SERVICE_ACCOUNT_JSON)
GOOGLE_SERVICE_ACCOUNT_JSON = os.path.normpath(GOOGLE_SERVICE_ACCOUNT_JSON)

if not os.path.isabs(DATABASE_PATH):
    DATABASE_PATH = os.path.join(BASE_DIR, DATABASE_PATH)
DATABASE_PATH = os.path.normpath(DATABASE_PATH)


# ==========================================================
# 5. CHECKS
# ==========================================================

# Every credential that must be filled in for the app to run
REQUIRED_KEYS = [
    "GROQ_API_KEY",
    "GOOGLE_SHEET_ID",
    "GMAIL_ADDRESS",
    "GMAIL_APP_PASSWORD",
    "SLACK_BOT_TOKEN",
    "SLACK_CHANNEL_ID",
    "SLACK_SIGNING_SECRET",
    "HUBSPOT_API_TOKEN",
]


def get_missing_keys():
    """Return a list of credentials that are still empty."""
    missing = []
    for key in REQUIRED_KEYS:
        value = globals().get(key, "")
        if value == "" or value is None:
            missing.append(key)
    return missing


def mask(value):
    """Hide a secret so it is safe to print. Shows only the ends."""
    if value == "" or value is None:
        return "(EMPTY)"
    if len(value) <= 8:
        return "*" * len(value)
    return value[:4] + "..." + value[-4:] + "  (" + str(len(value)) + " chars)"


# ==========================================================
# 6. SELF TEST
#    Run:  venv\Scripts\python.exe config.py
# ==========================================================

if __name__ == "__main__":
    print("=" * 60)
    print("  CREDENTIALS (masked - real values are never printed)")
    print("=" * 60)
    print("  GROQ_API_KEY          " + mask(GROQ_API_KEY))
    print("  GOOGLE_SHEET_ID       " + mask(GOOGLE_SHEET_ID))
    print("  GMAIL_ADDRESS         " + mask(GMAIL_ADDRESS))
    print("  GMAIL_APP_PASSWORD    " + mask(GMAIL_APP_PASSWORD))
    print("  SLACK_BOT_TOKEN       " + mask(SLACK_BOT_TOKEN))
    print("  SLACK_CHANNEL_ID      " + mask(SLACK_CHANNEL_ID))
    print("  SLACK_SIGNING_SECRET  " + mask(SLACK_SIGNING_SECRET))
    print("  HUBSPOT_API_TOKEN     " + mask(HUBSPOT_API_TOKEN))

    print()
    print("=" * 60)
    print("  SETTINGS")
    print("=" * 60)
    print("  Sheet tab             " + SHEET_TAB_NAME)
    print("  LLM model             " + GROQ_MODEL)
    print("  Budget threshold      $" + str(BUDGET_THRESHOLD) + "/month")
    print("  Timezone              " + TIMEZONE)
    print("  Follow-up after       " + str(FOLLOWUP_BUSINESS_DAYS) + " business days")
    print("  SMTP                  " + SMTP_HOST + ":" + str(SMTP_PORT))

    print()
    print("=" * 60)
    print("  FILE CHECK")
    print("=" * 60)
    if os.path.exists(GOOGLE_SERVICE_ACCOUNT_JSON):
        print("  FOUND    service account json")
    else:
        print("  MISSING  service account json -> " + GOOGLE_SERVICE_ACCOUNT_JSON)
    print("  Database will be at   " + DATABASE_PATH)

    print()
    print("=" * 60)
    missing_keys = get_missing_keys()
    if len(missing_keys) == 0:
        print("  RESULT: all 8 required credentials are filled in")
    else:
        print("  RESULT: " + str(len(missing_keys)) + " credential(s) still empty:")
        for key in missing_keys:
            print("     - " + key)
    print("=" * 60)
