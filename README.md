# BrightPath Lead Qualification Engine

An AI lead-qualification pipeline for a consulting practice. A prospect fills in
a Google Form; from that moment every step runs on its own until exactly one
human decision — a button press in Slack. A LangGraph agent parses the budget in
Python, scores the lead as Hot or Warm against a fixed rule set, writes five
analysis columns back into the source sheet, drafts a reply email in a tone
matched to the temperature, and waits for approval. On approval the mail goes
out over Gmail SMTP, the contact is created or merged in HubSpot with its full
email history, and a follow-up is booked three days out. Every pending approval
and scheduled job is persisted to SQLite, so a restart loses nothing.

Built as a study in wiring real third-party services together — the failure
modes that only show up once Google, Slack, Groq and HubSpot are all in the same
request path.

![The approval step in Slack](docs/slack-approval.png)

*The only manual step: lead summary, the AI-drafted reply, and three buttons.
Edit opens a modal, because Slack does not let a user edit a bot's message.*

* * *

## Architecture

```
Google Form submission
        |
        +-- Apps Script onFormSubmit --POST--+     instant
        |                                    |
        +-- APScheduler sheet poll (60s) ----+     safety net
                                             |
                                             v
                                 FastAPI  /webhook/form
                                             |
                                             v
                    +--------------------------------------------+
                    |         LangGraph classification agent      |
                    |                                            |
                    |  read_budget  ->  ask_llm  ->  check_result |
                    |  (pure Python)   (Groq)      (validation)   |
                    +--------------------------------------------+
                                             |
             Google Sheet  <-----------------+     5 AI columns + draft
                                             |
                                             v
                              Slack  [Approve] [Reject] [Edit]
                                             |
                +----------------------------+----------------------------+
                |                            |                            |
                v                            v                            v
          Gmail SMTP                    flow stops                   modal popup
                |                    Status: Rejected            edit -> save -> approve
                v
          HubSpot contact
          + email history
                |
                v
          APScheduler  ---- 3 days, 10:00 Asia/Dhaka ---->  follow-up email
                                                            (same Gmail thread)
```

Processing Status is written to the sheet at every stage, so progress is visible
without opening a log:

```
Received -> Classified -> Sheet Updated -> Awaiting Approval
         -> Email Sent -> Stored in HubSpot -> Follow-up Sent
```

`Rejected` and `Error` are terminal.

* * *

## Tech Stack

| Layer | Technology |
|---|---|
| Language | Python 3.13 |
| API / webhook | FastAPI + Uvicorn |
| Agent workflow | LangChain 1.3 + LangGraph 1.2 |
| LLM | Groq — `llama-3.3-70b-versatile` |
| Spreadsheet | Google Sheets API via `gspread`, Service Account auth |
| Email | Gmail SMTP over SSL, `smtplib` |
| Approval UI | Slack Bot + Block Kit buttons and modals |
| CRM | HubSpot v3 REST API via `requests` |
| Scheduling | APScheduler 3.11, `pytz` |
| Persistence | SQLite via stdlib `sqlite3` |
| Tunnel | Ngrok — local development only |

* * *

## Features

- **Deterministic budget parsing.** The form field is free text — `"1k"`,
  `"$1,000 - $2,500"`, `"Less than $500"`, `"not sure"`. A regex resolves it to
  a number before the prompt is built, so the model never does arithmetic. A
  range resolves to its lower bound; an unreadable answer downgrades the lead to
  Warm.
- **Two email registers.** Hot leads get an urgent, direct draft closing on
  *"Let's schedule a call this week"*. Warm leads get a soft, informative one
  closing on *"We'd love to connect when you're ready"*.
- **Editable drafts.** Slack does not let a user edit a bot's message, so the
  Edit button opens a modal pre-filled with the subject and body. Saving redraws
  the Slack message and rewrites the sheet's draft column.
- **Threaded follow-ups.** The `Message-ID` of the first email is stored and set
  as `In-Reply-To` on the follow-up, so Gmail groups both into one conversation
  instead of two unrelated emails.
- **Restart-safe scheduling.** Follow-ups live in SQLite, not memory. On startup
  they are re-registered with APScheduler; anything whose time passed while the
  process was down fires a minute later.
- **Idempotent processing.** A row carrying any Processing Status is skipped, so
  the Apps Script trigger and the 60-second poll cannot both email one prospect.
- **Signed webhooks.** Slack interactions are verified against the signing
  secret; the form endpoint requires a shared secret. Malformed or unsigned
  requests get `401`, never a stack trace.
- **Self-testing modules.** Every file runs standalone and prints a visible
  result — a masked credential report, a sheet round-trip, a real Slack message,
  a real HubSpot contact.

* * *

## Lead Classification

A lead is **Hot** only when all four conditions hold. Anything else is **Warm** —
there is no third bucket, and ambiguity resolves downward.

| Criterion | Hot | Warm |
|---|---|---|
| Intent | Eager to start | Interested, not urgent |
| Budget | >= $1000 / month | < $1000 / month |
| Problem clarity | > 70% | > 50% |
| Solution clarity | > 80% | > 60% |
| Timeline | Now or within 1 month | Unknown, or 3–6 months |

The rules live in `prompts.py` as plain English inside `CLASSIFICATION_RULES`.
Editing that string changes how leads are judged; no Python is involved.

* * *

## Quick Start

```bash
git clone https://github.com/hasanpeal545-ai/lead-generation
cd lead-generation

python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt

# credentials
copy .env.example .env          # then fill it in
# place service_account.json in the project root

venv\Scripts\python.exe config.py     # verify: masked credential report
venv\Scripts\python.exe main.py       # start the system
```

In a second terminal, expose the port so Slack and Google can reach it:

```bash
ngrok.exe http 8000
```

Open `http://127.0.0.1:8000/health` for a live status page: loaded settings,
leads awaiting approval, and the next run time of every scheduled job.

`main.py` is required for everything, including outbound follow-ups. Ngrok is
only needed for **inbound** traffic — Slack button clicks and the form webhook.

### Prerequisites

**Google Sheet** — 15 columns, these names, this order:

```
Timestamp | Full Name | Email Draft | Email Address | Company Name |
Business Type | What business problem would you like us to solve |
Estimated Monthly Budget | When would you like to start | AI Summary |
Lead Temperature | Qualification | Reason | Recommended Action |
Processing Status
```

Share the sheet as **Editor** with the `client_email` found inside
`service_account.json`. The key file alone grants nothing.

**HubSpot private app** — four scopes:

```
crm.objects.contacts.read     crm.objects.contacts.write
crm.schemas.contacts.read     crm.schemas.contacts.write
```

The schema scopes let the app create its own custom properties on first run:
`lead_temperature`, `estimated_monthly_budget`, `business_type`,
`email_thread_history`.

**Slack app** — Socket Mode **off** (it hides the Request URL field),
Interactivity **on**, Request URL `https://<ngrok-url>/slack/interactive`, and
the bot invited to the channel.

**Google Apps Script** — open the Sheet, then `Extensions -> Apps Script`. Do
not open `script.google.com` directly; with several Google accounts signed in it
resolves the wrong one and reports the file as missing.

```javascript
var WEBHOOK_URL = "https://<ngrok-url>/webhook/form";
var SECRET      = "<FORM_WEBHOOK_SECRET from .env>";
var TAB_NAME    = "Form Responses 1";

function onFormSubmit(e) {
  var rowNumber = (e && e.range)
    ? e.range.getRow()
    : SpreadsheetApp.getActiveSpreadsheet()
        .getSheetByName(TAB_NAME).getLastRow();

  var response = UrlFetchApp.fetch(WEBHOOK_URL, {
    "method": "post",
    "contentType": "application/json",
    "payload": JSON.stringify({ "secret": SECRET, "row_number": rowNumber }),
    "muteHttpExceptions": true
  });

  Logger.log("row " + rowNumber + " -> HTTP " + response.getResponseCode());
}

function testWebhook() { onFormSubmit(null); }
```

Then `Triggers -> Add Trigger`: function `onFormSubmit`, source **From
spreadsheet**, type **On form submit**. A function named `onFormSubmit` does not
run by itself — without the trigger, only the 60-second poll will pick the row
up. The **Deploy** button is never needed; that is for web apps.

* * *

## Environment Variables

`.env` holds credentials only. Non-secret settings live in `config.py`.

| Variable | Description |
|---|---|
| `GROQ_API_KEY` | Groq console API key, `gsk_...` |
| `GOOGLE_SHEET_ID` | The id between `/d/` and `/edit` in the sheet URL |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Path to the key file, not the JSON itself |
| `GMAIL_ADDRESS` | Sending account |
| `GMAIL_APP_PASSWORD` | 16-character App Password, not the login password |
| `SLACK_BOT_TOKEN` | Bot User OAuth Token, `xoxb-...` |
| `SLACK_CHANNEL_ID` | Target channel, `C...` |
| `SLACK_SIGNING_SECRET` | Verifies that interactions came from Slack |
| `HUBSPOT_API_TOKEN` | Private app token, `pat-...` |
| `FORM_WEBHOOK_SECRET` | Shared word between the Apps Script and the webhook |

## Configuration

Behaviour lives in `config.py`, one file, no credentials.

| Setting | Default | Effect |
|---|---|---|
| `SHEET_TAB_NAME` | `Form Responses 1` | The tab, not the spreadsheet name |
| `GROQ_MODEL` | `llama-3.3-70b-versatile` | Groq retires models; swap here |
| `GROQ_TEMPERATURE` | `0.3` | Lower is steadier |
| `GROQ_MAX_RETRIES` | `3` | Backoff on free-tier rate limits |
| `COMPANY_NAME` / `SENDER_NAME` | BrightPath / Peal Hasan | Email signature |
| `COMPANY_SERVICES` | one line | How the AI describes the business |
| `BUDGET_THRESHOLD` | `1000` | USD/month; at or above this a lead can be Hot |
| `FOLLOWUP_DAYS` | `3` | Days to wait |
| `FOLLOWUP_SKIP_WEEKENDS` | `False` | `True` counts Mon–Fri only |
| `FOLLOWUP_SEND_HOUR` | `10` | Dhaka time, so nothing arrives at 3 AM |
| `POLL_SECONDS` | `60` | Backup sheet check; `0` disables it |
| `TIMEZONE` | `Asia/Dhaka` | Applied to every date calculation |

Email tone is not code either — `HOT_EMAIL_STYLE`, `WARM_EMAIL_STYLE` and
`FOLLOWUP_STYLE` in `prompts.py`.

* * *

## Project Structure

```
lead-generation/
├── main.py                 app entry point: FastAPI, scheduler, poller. No logic.
├── webhook.py              three endpoints and the order of operations
├── classifier.py           LangGraph agent: budget parsing, Groq call, validation
├── prompts.py              every word sent to the LLM
├── sheets.py               the only module that touches Google Sheets
├── email_sender.py         the only module that opens an SMTP connection
├── slack_handler.py        the only module that calls Slack
├── hubspot_handler.py      the only module that calls HubSpot
├── scheduler.py            follow-up timing, restart recovery, 60s poll
├── database.py             the only module that writes SQL
├── config.py               the only module that reads .env
├── requirements.txt        pinned to tested versions
├── CLAUDE.md               build rules and decision log
├── docs/                   screenshots used by this README
├── .env                    credentials — never committed
└── service_account.json    Google key — never committed
```

Boundaries are strict on purpose: one integration per file, plain functions
rather than classes with hidden state, and no cross-imports except through
`config`. Swapping HubSpot for another CRM, or Groq for another provider, means
rewriting one file.

Every module carries a self-test:

```bash
venv\Scripts\python.exe config.py           # masked credential report
venv\Scripts\python.exe database.py         # insert, read back, clean up
venv\Scripts\python.exe sheets.py           # header check, read, reversible write
venv\Scripts\python.exe prompts.py          # renders the finished prompts
venv\Scripts\python.exe classifier.py       # classifies the newest live row
venv\Scripts\python.exe email_sender.py     # sends two real emails
venv\Scripts\python.exe slack_handler.py    # posts a real interactive message
venv\Scripts\python.exe hubspot_handler.py  # creates a real contact
venv\Scripts\python.exe scheduler.py        # date maths and restart recovery
venv\Scripts\python.exe webhook.py          # the whole flow, end to end
```

`sheets.py` restores the original cell after its write test; `database.py` and
`scheduler.py` delete their fixtures. The Slack, HubSpot and email tests create
real objects by design — an integration that has not been observed working has
not been tested.

* * *

## Design Notes

**LangGraph state must be declared.** `StateGraph(dict)` compiles, runs, and
raises nothing — but each node's return value *replaces* the state instead of
merging into it, so data written by node 1 vanishes before node 2 reads it. The
symptom arrives later and in disguise, as a `KeyError` that reads like a missing
argument. A single-node smoke test cannot catch it, because there is no second
node to lose anything.

```python
# Silently lossy: node 2 sees only what node 1 returned
builder = StateGraph(dict)

# Correct: each key is its own channel, untouched keys survive
class LeadState(TypedDict):
    lead: dict            # the sheet row
    budget_number: int    # written by read_budget
    raw_reply: str        # written by ask_llm
    result: dict          # written by check_result

builder = StateGraph(LeadState)
```

**Arithmetic belongs in Python, not the prompt.** Budget is free text, and the
Hot/Warm boundary is a numeric comparison. Resolving `"$1,000 - $2,500"` to
`1000` with a regex and passing the number into the prompt removes an entire
class of model error. The model still sees the raw string, so it can reason
about qualifiers like "less than".

**Validate on the way out.** `check_result` accepts only `Hot`/`Warm` and three
qualification values. Unparseable JSON degrades to a Warm lead flagged for
manual review rather than an exception in a background task. Free-tier rate
limits are retried with backoff, never surfaced as a 500.

**Formatting is not the model's job.** Asking for `\n` in a JSON string works
until it doesn't — one draft arrived as `...can help. Best regards, Peal Hasan
BrightPath` on a single line. `tidy_body()` now strips whatever sign-off the
model produced and rebuilds paragraph breaks and signature deterministically.

**Two paths in, one guard.** An Apps Script trigger is instant but fragile: it
breaks on a changed tunnel URL, a revoked authorisation, or a missing trigger
registration. A 60-second poll is slow but cannot break. Running both, with a
status check that skips any row already touched, gives instant response and a
bounded worst case without risking a duplicate email.

**Persist before you schedule.** The follow-up row is written to SQLite before
the APScheduler job is created, so a crash between the two leaves a recoverable
record rather than a silent gap. A fresh connection is opened per call —
APScheduler runs jobs on another thread and SQLite objects to sharing.

**Credential lessons that cost time.** A Google service-account key grants
nothing until its `client_email` is added to the sheet's sharing list. Gmail
prints App Passwords in four space-separated groups, and SMTP auth fails
unhelpfully unless they are stripped. Slack's `SignatureVerifier` raises on a
missing timestamp header instead of returning `False`, which turns an unsigned
probe into a 500 unless it is guarded.

* * *

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Buttons do nothing | Server or tunnel down, stale Slack URL | Restart both, re-save the Request URL |
| No Request URL field in Slack | Socket Mode enabled | Turn Socket Mode off |
| Form submitted, nothing happens | Trigger not registered | Add the trigger; the poll still catches it within 60s |
| Apps Script logs `401` | `SECRET` differs from `FORM_WEBHOOK_SECRET` | Make them identical |
| Apps Script will not open | Multiple Google accounts, `authuser=2` | Open the Sheet first, then Extensions |
| `exceeds grid limits` | Sheet narrower than 15 columns | Insert the missing columns |
| `SpreadsheetNotFound` | Not shared with the service account | Share as Editor with `client_email` |
| HubSpot `403` | Missing scope | Add all four, commit, re-copy the token |
| Custom fields not visible | Not on the record sidebar | Contact -> About -> gear -> add them |
| `ERR_NGROK_334` | Free plan allows one tunnel | Stop the other at `dashboard.ngrok.com/agents` |
| `model_decommissioned` | Groq retired the model | Update `GROQ_MODEL` |
| Mail lands in spam | Free `@gmail.com` sending automated outreach | See below |

Deliverability is not a code problem. Automated outreach from a consumer Gmail
address will be filtered regardless of message content. Production use means a
domain you control with SPF, DKIM and DMARC configured — at which point only
`GMAIL_ADDRESS` and `GMAIL_APP_PASSWORD` change.

* * *

## Deployment

Ngrok is a development tool. For a permanent installation, run the app on a
small VPS or a container host, point the Slack Request URL and the Apps Script
at its real hostname, and supervise the process. No application code changes —
only two URLs. Moving off SQLite is only worth it on a host with ephemeral
storage, and touches `database.py` alone.

* * *

## Author

**Peal Hasan** — Python, AI, Data Science and Computer Science instructor.

Built to close the gap between teaching integration patterns and operating them:
the service-account sharing model, Slack's authorship rules, silent state loss in
a graph runtime, and what a scheduler owes you after a restart.

## License

MIT
