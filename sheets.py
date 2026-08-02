"""
sheets.py
=========
The ONLY file that talks to Google Sheets.

What it does:
  - reads a lead row from the sheet
  - writes the AI results back into the same row
  - updates the Processing Status at every step

Other files just call simple functions:

    import sheets
    lead = sheets.get_row(5)
    sheets.update_status(5, config.STATUS_RECEIVED)

Setup reminder:
  The Google Sheet must be shared (Editor access) with the
  client_email found inside service_account.json.
"""

import gspread

import config


# ==========================================================
# 1. COLUMN NUMBERS
#    The sheet has 15 columns, A to O, in this exact order.
# ==========================================================

COL_TIMESTAMP = 1            # A
COL_FULL_NAME = 2            # B
COL_EMAIL_DRAFT = 3          # C   <- system writes the AI draft here
COL_EMAIL_ADDRESS = 4        # D
COL_COMPANY_NAME = 5         # E
COL_BUSINESS_TYPE = 6        # F
COL_PROBLEM = 7              # G
COL_BUDGET = 8               # H
COL_START_TIME = 9           # I
COL_AI_SUMMARY = 10          # J   <- AI
COL_LEAD_TEMPERATURE = 11    # K   <- AI
COL_QUALIFICATION = 12       # L   <- AI
COL_REASON = 13              # M   <- AI
COL_RECOMMENDED_ACTION = 14  # N   <- AI
COL_PROCESSING_STATUS = 15   # O   <- system

TOTAL_COLUMNS = 15

# The exact header text expected in row 1
EXPECTED_HEADERS = [
    "Timestamp",
    "Full Name",
    "Email Draft",
    "Email Address",
    "Company Name",
    "Business Type",
    "What business problem would you like us to solve",
    "Estimated Monthly Budget",
    "When would you like to start",
    "AI Summary",
    "Lead Temperature",
    "Qualification",
    "Reason",
    "Recommended Action",
    "Processing Status",
]


# ==========================================================
# 2. CONNECTION
#    We connect once and reuse it (saves API calls).
# ==========================================================

_worksheet = None


def get_worksheet():
    """Open the 'BrightPath Lead Database' tab and keep it in memory."""
    global _worksheet

    if _worksheet is not None:
        return _worksheet

    client = gspread.service_account(filename=config.GOOGLE_SERVICE_ACCOUNT_JSON)
    spreadsheet = client.open_by_key(config.GOOGLE_SHEET_ID)
    _worksheet = spreadsheet.worksheet(config.SHEET_TAB_NAME)
    return _worksheet


# ==========================================================
# 3. READ
# ==========================================================

def get_headers():
    """Return the 15 column names from row 1."""
    worksheet = get_worksheet()
    return worksheet.row_values(1)


def get_last_row_number():
    """Row number of the newest form submission.

    Row 1 is the header, so the first real lead is row 2.
    Returns 1 when the sheet has no leads yet.
    """
    worksheet = get_worksheet()
    timestamps = worksheet.col_values(COL_TIMESTAMP)
    return len(timestamps)


def get_row(row_number):
    """Read one lead row and return it as a dictionary."""
    worksheet = get_worksheet()
    values = worksheet.row_values(row_number)

    # Google trims empty cells at the end, so pad the list back to 15
    while len(values) < TOTAL_COLUMNS:
        values.append("")

    return {
        "row_number": row_number,
        "timestamp": values[COL_TIMESTAMP - 1],
        "full_name": values[COL_FULL_NAME - 1],
        "email_draft": values[COL_EMAIL_DRAFT - 1],
        "email_address": values[COL_EMAIL_ADDRESS - 1],
        "company_name": values[COL_COMPANY_NAME - 1],
        "business_type": values[COL_BUSINESS_TYPE - 1],
        "problem": values[COL_PROBLEM - 1],
        "budget": values[COL_BUDGET - 1],
        "start_time": values[COL_START_TIME - 1],
        "ai_summary": values[COL_AI_SUMMARY - 1],
        "lead_temperature": values[COL_LEAD_TEMPERATURE - 1],
        "qualification": values[COL_QUALIFICATION - 1],
        "reason": values[COL_REASON - 1],
        "recommended_action": values[COL_RECOMMENDED_ACTION - 1],
        "processing_status": values[COL_PROCESSING_STATUS - 1],
    }


def get_latest_lead():
    """Read the newest lead row. Returns None if the sheet is empty."""
    row_number = get_last_row_number()
    if row_number < 2:
        return None
    return get_row(row_number)


def get_unprocessed_rows():
    """Row numbers of leads the system has not touched yet.

    A row counts as untouched when it has a Timestamp (so the form
    really was submitted) but the Processing Status is still empty.

    This is one API call for the whole sheet, so it is cheap enough
    to run every minute.
    """
    worksheet = get_worksheet()
    all_rows = worksheet.get_all_values()

    waiting = []
    row_number = 0

    for values in all_rows:
        row_number = row_number + 1

        if row_number == 1:      # the header row
            continue

        while len(values) < TOTAL_COLUMNS:
            values.append("")

        timestamp = values[COL_TIMESTAMP - 1].strip()
        status = values[COL_PROCESSING_STATUS - 1].strip()

        if timestamp != "" and status == "":
            waiting.append(row_number)

    return waiting


# ==========================================================
# 4. WRITE
# ==========================================================

def update_status(row_number, status):
    """Write the Processing Status (column O)."""
    worksheet = get_worksheet()
    worksheet.update_cell(row_number, COL_PROCESSING_STATUS, status)


def save_email_draft(row_number, draft_text):
    """Write the AI-generated email draft (column C)."""
    worksheet = get_worksheet()
    worksheet.update_cell(row_number, COL_EMAIL_DRAFT, draft_text)


def save_ai_fields(row_number, ai_summary, lead_temperature,
                   qualification, reason, recommended_action):
    """Write all 5 AI columns (J to N) in a single API call.

    One call instead of five keeps us well inside the free quota.
    """
    worksheet = get_worksheet()
    range_name = "J" + str(row_number) + ":N" + str(row_number)
    values = [[
        ai_summary,
        lead_temperature,
        qualification,
        reason,
        recommended_action,
    ]]
    worksheet.update(range_name=range_name, values=values)


# ==========================================================
# 5. SELF TEST
#    Run:  venv\Scripts\python.exe sheets.py
#
#    This test writes ONE cell and then puts the old value back,
#    so your sheet is left exactly as it was.
# ==========================================================

if __name__ == "__main__":
    print("=" * 66)
    print("  GOOGLE SHEETS SELF TEST")
    print("=" * 66)

    # --- connect ---
    try:
        worksheet = get_worksheet()
        print("  CONNECTED")
        print("  Spreadsheet : " + worksheet.spreadsheet.title)
        print("  Tab         : " + worksheet.title)
        print("  Size        : " + str(worksheet.row_count) + " rows x "
              + str(worksheet.col_count) + " cols")
    except gspread.exceptions.SpreadsheetNotFound:
        print("  FAILED: spreadsheet not found.")
        print("  -> Share the sheet (Editor) with the service account email.")
        raise SystemExit(1)
    except gspread.exceptions.WorksheetNotFound:
        print("  FAILED: tab '" + config.SHEET_TAB_NAME + "' not found.")
        print("  -> Check the tab name at the bottom of the sheet.")
        raise SystemExit(1)

    # --- check the headers ---
    print()
    print("-" * 66)
    print("  COLUMN CHECK (row 1 must match the 15 expected names)")
    print("-" * 66)

    headers = get_headers()
    problems = 0

    for i in range(TOTAL_COLUMNS):
        expected = EXPECTED_HEADERS[i]
        if i < len(headers):
            actual = headers[i]
        else:
            actual = ""

        if actual == expected:
            print("  OK    " + str(i + 1).rjust(2) + ". " + expected)
        else:
            print("  WRONG " + str(i + 1).rjust(2) + ". expected '" + expected
                  + "'  but found '" + actual + "'")
            problems = problems + 1

    # --- read the newest lead ---
    print()
    print("-" * 66)
    print("  NEWEST LEAD IN THE SHEET")
    print("-" * 66)

    last_row = get_last_row_number()
    lead = get_latest_lead()

    if lead is None:
        print("  The sheet has no leads yet (only the header row).")
    else:
        print("  Reading row " + str(last_row))
        for key in lead:
            value = str(lead[key])
            if len(value) > 60:
                value = value[:60] + "..."
            print("    " + key.ljust(20) + value)

    # --- write test: change one cell, then restore it ---
    print()
    print("-" * 66)
    print("  WRITE TEST (writes one cell, then restores the old value)")
    print("-" * 66)

    if lead is None:
        print("  Skipped - no lead row to test on.")
    else:
        old_status = lead["processing_status"]
        print("  Old Processing Status : '" + old_status + "'")

        update_status(last_row, "WRITE TEST OK")
        after_write = get_row(last_row)["processing_status"]
        print("  After writing         : '" + after_write + "'")

        update_status(last_row, old_status)
        after_restore = get_row(last_row)["processing_status"]
        print("  After restoring       : '" + after_restore + "'")

        if after_write == "WRITE TEST OK" and after_restore == old_status:
            print("  Write + restore worked. Your sheet is unchanged.")
        else:
            print("  Something went wrong with the write test.")
            problems = problems + 1

    print()
    print("=" * 66)
    if problems == 0:
        print("  RESULT: STEP 5 PASSED")
    else:
        print("  RESULT: " + str(problems) + " problem(s) found - see above")
    print("=" * 66)
