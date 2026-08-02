# BrightPath Lead Qualification & Communication Automation

> Built by a 10-year Python/AI instructor to explore what happens when
> LangGraph, Google Sheets, Slack, and HubSpot are connected into a
> real business workflow — not a tutorial, but a system that actually runs.

A potential client fills out a Google Form. From that moment, everything
is automatic until one single click: your Slack approval. Approve it and
the reply goes out, the contact lands in HubSpot, and a follow-up is
booked for 3 business days later.

```
Google Form
    |
    v
Apps Script --POST--> FastAPI webhook              Processing Status
                           |
                           +- read the sheet row .............. Received
                           +- AI decides Hot / Warm ........... Classified
                           +- write 5 AI columns back ......... Sheet Updated
                           +- AI writes the reply email draft
                           +- post to Slack with 3 buttons .... Awaiting Approval
                                    |
             +----------------------+----------------------+
             |                      |                      |
         [Approve]              [Reject]                [Edit]
             |                      |                      |
             v                      v                      v
     send the email ..... Email Sent                 edit the text
     save to HubSpot .... Stored in HubSpot          then approve
     book follow-up
             |
             v  (3 business days later, 10:00 Dhaka time)
     follow-up email .... Follow-up Sent
```

---

## Lead Classification Logic

| Criteria | Hot Lead | Warm Lead |
|---|---|---|
| Eagerness | Eager to start now | Interested but not urgent |
| Budget | >= $1000 / month | < $1000 / month |
| Problem clarity | > 70% | > 50% |
| Solution clarity | > 80% | > 60% |
| Start timeline | Immediately / within 1 month | Unknown / 3-6 months |

---

## Tech Stack

| Tool | Purpose |
|---|---|
| Python 3.13 | Core language (tested on 3.13.9, Windows 11) |
| FastAPI | Webhook receiver and API layer |
| LangChain + LangGraph | AI agent and workflow orchestration |
| Groq API (llama-3.3-70b-versatile) | LLM for classification and email drafting |
| Google Sheets API (gspread) | Read form submissions, write AI results back |
| Gmail SMTP | Send emails to clients |
| Slack SDK | Interactive approval buttons |
| HubSpot API (requests) | CRM contact and deal storage |
| APScheduler | Follow-up email scheduling |
| SQLite | Persist pending approvals and scheduled jobs across restarts |
| Ngrok | Local webhook testing only |

---

## What I Learned Building This

I have been teaching Python, AI, Data Science, and Computer Science
on Preply for 10 years. This project was a deliberate exercise in going
beyond theory - connecting real third-party services the way a production
system actually works.

**LangGraph - the most important lesson:**

Never use StateGraph(dict). It will not throw an error, but information
passing between nodes silently breaks. Always define state with TypedDict.

```python
# Wrong - breaks silently, no error message
graph = StateGraph(dict)

# Correct - always define structure explicitly
class LeadState(TypedDict):
    name: str
    budget: float
    problem: str
    classification: str

graph = StateGraph(LeadState)
```

**Other real-world discoveries:**

- Google Service Account - the JSON credential alone is not enough.
  The client_email inside it must be granted Editor access to the Sheet.
- Gmail App Password - the 16-character code has spaces. Strip them
  before passing to SMTP or authentication fails silently with no clear error.
- Slack interactive buttons - require a public URL and signature
  verification on every incoming request. Socket Mode must be OFF.
- APScheduler + SQLite - storing jobs in SQLite means follow-ups
  survive server restarts. In-memory scheduling loses everything on restart.
- Polling vs webhook - polling every 60 seconds is more reliable for
  local development than a Google Apps Script trigger that breaks every
  time the ngrok URL changes. Running both gives instant response with
  a 60-second safety net.

---

## File Structure

```
/project
  main.py              <- starts the app, scheduler, and backup check. No logic.
  webhook.py           <- the three endpoints and the order things happen in
  classifier.py        <- LangGraph agent: budget parsing, Groq call, answer checking
  prompts.py           <- every word sent to the LLM
  sheets.py            <- the only file that touches Google Sheets
  email_sender.py      <- the only file that opens an SMTP connection
  slack_handler.py     <- the only file that calls Slack
  hubspot_handler.py   <- the only file that calls HubSpot
  scheduler.py         <- follow-up timing and every-minute backup check
  database.py          <- the only file that writes SQL
  config.py            <- the only file that reads .env
  .env                 <- all credentials (never committed)
  requirements.txt     <- pinned dependencies
  CLAUDE.md            <- AI coding assistant instructions
```

Each file is intentionally decoupled. Any layer can be swapped
(HubSpot to another CRM, Groq to OpenAI) with minimal changes elsewhere.

---

## Setup

### 1. Clone and create virtual environment

```bash
git clone https://github.com/yourusername/brightpath-lead-automation
cd brightpath-lead-automation
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Fill in .env

```
GROQ_API_KEY=
GOOGLE_SHEET_ID=
GOOGLE_SERVICE_ACCOUNT_JSON=./service_account.json
GMAIL_ADDRESS=
GMAIL_APP_PASSWORD=
SLACK_BOT_TOKEN=
SLACK_CHANNEL_ID=
SLACK_SIGNING_SECRET=
HUBSPOT_API_TOKEN=
```

### 3. Google Sheet - 15 columns in this exact order

```
Timestamp | Full Name | Email Draft | Email Address | Company Name |
Business Type | What business problem would you like us to solve |
Estimated Monthly Budget | When would you like to start | AI Summary |
Lead Temperature | Qualification | Reason | Recommended Action |
Processing Status
```

Share the sheet with the client_email from service_account.json as Editor.

### 4. HubSpot Private App scopes

```
crm.objects.contacts.read    crm.objects.contacts.write
crm.schemas.contacts.read    crm.schemas.contacts.write
```

The last two let the app create its own custom fields on first run:
Lead Temperature, Budget, Business Type, Email Thread History.

### 5. Slack App settings

- Socket Mode: Off (hides the Request URL field if on)
- Interactivity: On
- Request URL: https://<your-ngrok-url>/slack/interactive
- Invite the bot to your channel: /invite @LeadBot

### 6. Google Apps Script

Open the Sheet then Extensions -> Apps Script.
Do NOT open script.google.com directly if you have multiple Google accounts.

```javascript
var WEBHOOK_URL = "https://<your-ngrok-url>/webhook/form";
var SECRET      = "<FORM_WEBHOOK_SECRET from .env>";
var TAB_NAME    = "BrightPath Lead Database";

function onFormSubmit(e) {
  var rowNumber;
  if (e && e.range) {
    rowNumber = e.range.getRow();
  } else {
    rowNumber = SpreadsheetApp.getActiveSpreadsheet()
                  .getSheetByName(TAB_NAME).getLastRow();
  }
  var response = UrlFetchApp.fetch(WEBHOOK_URL, {
    "method": "post",
    "contentType": "application/json",
    "payload": JSON.stringify({"secret": SECRET, "row_number": rowNumber}),
    "muteHttpExceptions": true
  });
  Logger.log("row " + rowNumber + " -> HTTP " + response.getResponseCode());
}

function testWebhook() { onFormSubmit(null); }
```

Add trigger: Triggers (clock icon) -> Add Trigger

```
Function:      onFormSubmit
Event source:  From spreadsheet
Event type:    On form submit
```

A 60-second polling backup runs alongside this. If the trigger fails,
the backup catches the row within a minute.

---

## Running

Two terminals, both from the project folder:

```bash
# Terminal 1 - the main system
venv\Scripts\python.exe main.py

# Terminal 2 - public URL for Slack buttons and form webhook
ngrok.exe http 8000
```

Open http://127.0.0.1:8000/health to see what is loaded,
which leads are waiting for approval, and when the next jobs run.

| Process | Needed for |
|---|---|
| main.py | everything - classification, emails, follow-ups, polling |
| ngrok | only incoming requests: Slack buttons and form webhook |

Follow-ups do not need ngrok. If the computer was off at the scheduled
time, the follow-up sends within a minute of the next start. Nothing is
lost because every pending job is stored in leads.db.

---

## Testing Each File Individually

Every file has a self-test at the bottom:

```bash
venv\Scripts\python.exe config.py          # masked credentials report
venv\Scripts\python.exe database.py        # insert, read back, clean up
venv\Scripts\python.exe sheets.py          # column check, read, safe write test
venv\Scripts\python.exe prompts.py         # prints the finished prompts
venv\Scripts\python.exe classifier.py      # classifies the newest lead for real
venv\Scripts\python.exe email_sender.py    # sends two real test emails
venv\Scripts\python.exe slack_handler.py   # posts a real message with buttons
venv\Scripts\python.exe hubspot_handler.py # creates a real contact
venv\Scripts\python.exe scheduler.py       # date maths and restart recovery
venv\Scripts\python.exe webhook.py         # runs the whole flow on newest row
```

sheets.py restores the old value after its write test.
database.py and scheduler.py delete their test rows.

---

## Processing Status Flow

Column 15 always holds one of these:

```
Received -> Classified -> Sheet Updated -> Awaiting Approval
         -> Email Sent -> Stored in HubSpot -> Follow-up Sent
```

Rejected ends the flow with no email sent.
Error means a step failed - Slack will have the details.

A row that already has a status is never processed again.
This stops both the Apps Script and the backup check from
emailing the same client twice.

---

## Settings You Can Change

All in config.py. No credentials here - those stay in .env.

| Setting | Default | What it does |
|---|---|---|
| SHEET_TAB_NAME | BrightPath Lead Database | the tab name |
| GROQ_MODEL | llama-3.3-70b-versatile | change if Groq retires this model |
| GROQ_TEMPERATURE | 0.3 | lower = more consistent answers |
| BUDGET_THRESHOLD | 1000 | USD/month - at or above this a lead can be Hot |
| FOLLOWUP_DAYS | 3 | business days to wait |
| FOLLOWUP_SKIP_WEEKENDS | True | counts Monday-Friday only |
| FOLLOWUP_SEND_HOUR | 10 | Dhaka time, nothing lands at 3 AM |
| POLL_SECONDS | 60 | backup sheet check interval |

To change email tone edit HOT_EMAIL_STYLE, WARM_EMAIL_STYLE,
FOLLOWUP_STYLE in prompts.py.

To change classification rules edit CLASSIFICATION_RULES in prompts.py.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Buttons do nothing | ngrok or server is down, or Slack URL is stale | restart both, re-save URL in Slack app |
| No Request URL box in Slack | Socket Mode is on | turn Socket Mode off |
| Form submitted, nothing happens | Apps Script trigger missing | Apps Script -> Triggers -> Add Trigger. Backup catches it within 1 min |
| Apps Script log says 401 | SECRET and FORM_WEBHOOK_SECRET differ | make them identical |
| Apps Script opens wrong account | multiple Google accounts signed in | open Sheet first -> Extensions -> Apps Script |
| exceeds grid limits | sheet has fewer than 15 columns | add the missing columns |
| Sheet not found | not shared with service account | share as Editor with client_email |
| HubSpot 403 | missing scope | add all 4 scopes, re-copy the token |
| Custom fields invisible in HubSpot | not added to sidebar | open contact -> About -> gear icon -> add fields |
| Ngrok ERR_NGROK_334 | free plan allows one tunnel | stop at dashboard.ngrok.com/agents |
| Emails land in spam | free @gmail.com sending automated mail | see note below |
| model_decommissioned | Groq retired the model | update GROQ_MODEL in config.py |

About email spam: Automated sales email from a free @gmail.com address
is often filtered. For real clients, send from your own domain with SPF, DKIM,
and DMARC configured. Only GMAIL_ADDRESS and GMAIL_APP_PASSWORD in .env
need to change - no code changes required.

---

## Never Commit These

.gitignore already covers them:

```
.env                   every credential
service_account.json   the Google key
leads.db               lead data
venv/                  the virtual environment
ngrok.exe              downloaded tool
```

---

## Going to Production

Ngrok is for local testing only. For a permanent setup:

1. Deploy to a server - Railway, Render, or a VPS (Ubuntu 22.04, KVM 1 is enough)
2. Point the Slack Request URL and Apps Script at the server's real address
3. Replace SQLite with PostgreSQL so data survives container restarts
4. Keep the app running with a process manager

Nothing in the code has to change - only the two URLs and the database connection.

The rules this project was built to are in CLAUDE.md.
Read that before changing anything significant.

---

## Author

**Peal Hasan**
Python / AI / Data Science / Computer Science Instructor - Preply (10 years)

Built as a hands-on exploration of LangGraph agent design, third-party API
integration, and real automation workflows - the kind of things that only
become clear when you move from teaching the theory to running the system.
#   l e a d - g e n e r a t i o n  
 