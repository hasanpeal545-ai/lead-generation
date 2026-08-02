# CLAUDE.md

Single source of truth for this project. Read this file at the start of every
session before doing anything else.

Project: **AI-Powered Lead Qualification & Communication Automation System**

---

## 1. STRICT RULES (never break these)

1. **Simple Python syntax only.** No metaclasses, no decorators beyond
   FastAPI/APScheduler basics, no clever one-liners, no advanced typing
   generics. The owner must be able to read and understand every line.
2. **Decoupled files.** Every file must be replaceable with a different stack
   later. No cross-imports except through `config.py`. Each integration file
   exposes plain functions, not classes with hidden state.
3. **No hallucination. No unilateral project decisions.** If something is
   undefined (a column name, an API field, a template wording, a library
   choice), **ask the owner first**. Never invent an API, a field name, or a
   credential.
4. **Explain in Bengali before starting each new task.** All technical terms,
   buzzwords, and industry terms stay in **English as-is**
   (e.g. "এই file-টা Google Sheets API দিয়ে row read করবে").
5. **Test everything testable** after building it (API endpoints, integrations,
   etc.) and show visible results in the browser or the appropriate channel
   (Slack message, sheet row, inbox). Do **not** install extra tools or
   dependencies just to test.
6. **Follow industry standards** and common practices.
7. **Ask for credentials or URLs only when that specific step needs them** —
   not upfront, not in bulk.

---

## 2. SESSION RULES (build discipline)

- Build **one file at a time**.
- After each file, **stop and wait** for the owner to say `next` or `ok`.
- Do not skip ahead, do not create placeholder files for later steps.
- Build in this **exact order**:

| Step | File |
|------|------|
| 1 | `requirements.txt` |
| 2 | `.env` (template only — no real values) |
| 3 | `config.py` |
| 4 | `database.py` — SQLite *(proposed position — confirm)* |
| 5 | `sheets.py` |
| 6 | `prompts.py` |
| 7 | `classifier.py` |
| 8 | `email_sender.py` |
| 9 | `slack_handler.py` |
| 10 | `hubspot_handler.py` |
| 11 | `scheduler.py` |
| 12 | `webhook.py` |
| 13 | `main.py` |

`database.py` is placed right after `config.py` because `slack_handler.py`
(pending approvals) and `scheduler.py` (scheduled follow-ups) both depend on it.

`CLAUDE.md` must be approved by the owner **before Step 1 begins**.

---

## 3. TECH STACK (fixed — do not add anything else without asking)

| Purpose | Tool |
|---------|------|
| Language | Python (simple syntax only) |
| AI agent & workflow | LangChain + LangGraph |
| API / webhook layer | FastAPI |
| LLM | Groq API — model `llama-3.3-70b-versatile` |
| Spreadsheet | Google Sheets API (Service Account auth) |
| Email sending | Gmail SMTP |
| Owner approval | Slack (Bot + interactive buttons) |
| CRM | HubSpot Free Tier |
| Scheduling | APScheduler |
| Local webhook tunnel | Ngrok (**local testing only, never production**) |

---

## 4. FILE STRUCTURE

```
/project
  main.py              ← FastAPI app entry point
  webhook.py           ← Webhook receiver
  classifier.py        ← LangGraph AI classification agent
  sheets.py            ← Google Sheets read/write
  slack_handler.py     ← Slack message + approval flow
  email_sender.py      ← Gmail SMTP email sending
  hubspot_handler.py   ← HubSpot CRM integration
  scheduler.py         ← APScheduler follow-up logic
  database.py          ← All SQLite logic (pending approvals + follow-ups)
  prompts.py           ← All LLM prompts in one place
  config.py            ← Load all env variables
  .env                 ← All credentials (never commit this)
  service_account.json ← Google Service Account key (never commit this)
  requirements.txt     ← All dependencies
  CLAUDE.md            ← This file
```

**Responsibility boundaries (keep them strict):**

- `config.py` — the **only** file that reads environment variables. Everything
  else imports from `config`.
- `prompts.py` — the **only** file that holds prompt text. `classifier.py` and
  the email-draft logic import from here. No prompt strings anywhere else.
- `sheets.py` — the **only** file that talks to Google Sheets.
- `email_sender.py` — the **only** file that opens an SMTP connection.
- `slack_handler.py` — the **only** file that calls the Slack API.
- `hubspot_handler.py` — the **only** file that calls HubSpot.
- `database.py` — the **only** file that opens a SQLite connection or writes
  SQL. Everything else calls plain functions like `save_pending_approval(...)`.
- `main.py` — wiring only: create the FastAPI app, include the router from
  `webhook.py`, start APScheduler. No business logic.

---

## 5. GOOGLE FORM → SHEET COLUMNS (exact, in order)

The Google Form is already connected to a Google Sheet.

- **Spreadsheet file name:** `BrightPath Lead Database`
- **Worksheet (tab) name:** `Form Responses 1` — the tab Google Forms creates
  automatically. Do not confuse it with the spreadsheet name.

| # | Column | Filled by |
|---|--------|-----------|
| 1 | Timestamp | Form |
| 2 | Full Name | Form |
| 3 | Email Draft | **System** — the AI-generated draft is written here. The client does **not** fill this in the form. |
| 4 | Email Address | Form |
| 5 | Company Name | Form |
| 6 | Business Type | Form |
| 7 | What business problem would you like us to solve | Form |
| 8 | Estimated Monthly Budget | Form |
| 9 | When would you like to start | Form |
| 10 | AI Summary | **AI** |
| 11 | Lead Temperature (Hot / Warm) | **AI** |
| 12 | Qualification | **AI** |
| 13 | Reason | **AI** |
| 14 | Recommended Action | **AI** |
| 15 | Processing Status | **System** |

Column names must be matched **exactly as written above**. Never rename,
reorder, or guess a column.

---

## 6. WORKFLOW (7 steps)

### Step 1 — Receive & Read
- Google Form submits → a Google Apps Script `onFormSubmit` trigger POSTs to
  the FastAPI webhook endpoint.
- **Safety net:** APScheduler also re-reads the sheet every
  `config.POLL_SECONDS` (60s) and processes any row that has a Timestamp but
  an empty Processing Status. This covers a broken or missing Apps Script
  trigger.
- `process_new_lead(row, force=False)` **skips a row that already has a
  status**, so the webhook and the safety net can never double-send.
- System reads the new row from the Google Sheet.
- Processing Status → `Received`

### Step 2 — AI Classification
LangGraph agent classifies the lead using **this exact logic**:

**HOT Lead** — all of:
1. Shows eagerness to work with us
2. Budget **>= $1000/month**
3. Problem clarity **> 70%** AND solution clarity **> 80%**
4. Wants to start immediately or within 1 month

**WARM Lead** — all of:
1. Shows interest (but not urgency) to work with us
2. Budget **< $1000/month**
3. Problem clarity **> 50%** AND solution clarity **> 60%**
4. Start timeline is unknown or within 3–6 months

**Budget parsing rules** (the form value is free text):
- Extract the numeric value from any format **before** comparing to the $1000
  threshold.
- `"1k"` → `$1000`
- `"not sure"` / unclear / missing / non-numeric → treat the lead as **Warm**

- AI fills: AI Summary, Lead Temperature, Qualification, Reason,
  Recommended Action.
- Processing Status → `Classified`

### Step 3 — Store in Google Sheet
- Write the AI-generated fields back into the **same** sheet row.
- Processing Status → `Sheet Updated`

### Step 4 — Slack Approval Flow
- AI generates a reply email draft — **different template for Hot vs Warm**:

| Lead | Tone | CTA |
|------|------|-----|
| **Hot** | Urgent, excited, direct | *"Let's schedule a call this week"* |
| **Warm** | Friendly, informative, soft | *"We'd love to connect when you're ready"* |

- The draft is also written into the sheet's **Email Draft** column (col 3).
- Send to the owner's Slack channel with:
  - Lead summary
  - Full email draft
  - Three buttons: ✅ Approve / ❌ Reject / ✏️ Edit
- **Edit flow:** Slack does **not** let a user edit a bot's message — only the
  author can. So ✏️ Edit opens a **modal** pre-filled with the subject and
  body. The owner edits, presses Save, the Slack message is redrawn with the
  new text, and then they press Approve. The system sends the edited version.
- **Reject flow:** Processing Status → `Rejected`. **No email is sent to the
  client. No further action** — no HubSpot store, no follow-up scheduled.
- Processing Status → `Awaiting Approval`
- The pending approval is saved in **SQLite** (`database.py`) so it survives a
  server restart.

### Step 5 — Send Email to Client
- After Slack approval, send the email to the client's Email Address from the
  form, via Gmail SMTP.
- Processing Status → `Email Sent`

### Step 6 — Store in HubSpot
- Create or update a Contact with: Full Name, Email Address, Company Name,
  Business Type, Budget, Lead Temperature (Hot/Warm), Email thread history.
- Processing Status → `Stored in HubSpot`
- Send a Slack message to the owner:
  `✅ [Name] has been stored in HubSpot as a [Hot/Warm] lead.`

### Step 7 — Follow-up Email (Auto Scheduler)
- After Step 5, schedule a follow-up email for **3 days later**.
- Timezone: **Asia/Dhaka (UTC+6)**
- **All 7 days of the week count** — weekends are not skipped
  (`config.FOLLOWUP_SKIP_WEEKENDS = False`; set it to `True` to go back to
  Monday–Friday only, the original spec).
- It always goes out at **10:00 Dhaka time**
  (`config.FOLLOWUP_SEND_HOUR`), so a client never gets an email at 3 AM.
- Follow-up content must reference the original conversation.
- The scheduled job is saved in **SQLite** (`database.py`) so it survives a
  server restart — on startup, `main.py` re-loads pending follow-ups.
- Processing Status → `Follow-up Sent`

---

## 7. PROCESSING STATUS VALUES (exact strings)

Column 15 must only ever contain one of these, written exactly:

```
Received
Classified
Sheet Updated
Awaiting Approval
Rejected
Email Sent
Stored in HubSpot
Follow-up Sent
```

`Rejected` is a terminal state — the flow stops there.

Status must be updated at **every** step so progress is trackable in the sheet.

---

## 8. .env VARIABLES

`.env` holds credentials only. It is a **template with empty values** in this
repo — real values are filled in by the owner.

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

- `GOOGLE_SERVICE_ACCOUNT_JSON` holds a **file path** (`./service_account.json`),
  **not** raw JSON. The key file sits next to `.env` in the project root.
- **Never hardcode a credential anywhere.** Always read via `config.py`.
- `.env` and `service_account.json` must never be committed.

---

## 9. CONSTRAINTS

- No paid tools beyond the ones listed in the tech stack.
- **Groq free tier has rate limits** — handle errors gracefully (catch,
  retry/backoff where sensible, log, and never crash the webhook).
- Ngrok is for local testing only — not production.
- Never hardcode credentials — always `.env` via `config.py`.
- Always update Processing Status at each step.

---

## 10. TESTING RULE

After building each testable file, test it and show a **visible** result:

| File | Visible proof |
|------|---------------|
| `config.py` | Print loaded keys (masked) |
| `sheets.py` | A row read printed / a test cell written in the sheet |
| `classifier.py` | Classification JSON printed for a sample lead |
| `email_sender.py` | A real test email landing in an inbox |
| `slack_handler.py` | A real message with buttons in the Slack channel |
| `hubspot_handler.py` | The contact visible in the HubSpot UI |
| `database.py` | Rows printed back after a test insert |
| `scheduler.py` | Printed next-run datetime in Asia/Dhaka |
| `webhook.py` / `main.py` | Response visible in the browser at `/docs` |

No extra tooling or dependencies just for testing.

---

## 11. PERSISTENCE (SQLite via `database.py`)

- Database file: **`leads.db`** in the project root.
- **SQLite** stores pending Slack approvals and scheduled follow-ups so data
  survives a server restart.
- All SQL lives in `database.py`. No other file writes SQL.
- Uses the stdlib `sqlite3` module — no extra dependency.
- On startup `main.py` re-loads pending follow-ups back into APScheduler.
- A new connection is opened per call (APScheduler runs jobs in another
  thread, and SQLite dislikes shared cross-thread connections).

**Schema**

```
leads      id, row_number, full_name, email, company, business_type,
           budget, temperature, email_subject, email_body,
           slack_ts, status, created_at

followups  id, lead_id, run_at, sent, created_at
```

`slack_ts` is the Slack message timestamp — it is how a button click is
traced back to its lead.

---

## 12. DECISIONS ALREADY MADE (do not re-ask)

| Question | Decision |
|----------|----------|
| Sheet tab name | `Form Responses 1` (`BrightPath Lead Database` is the file name) |
| 14 vs 15 columns | Owner fixes the **sheet** to 15 columns; code stays at 15 |
| Column 3 "Email Draft" | System writes the AI draft here; client does not fill it |
| Hot email tone | Urgent, excited, direct → CTA *"Let's schedule a call this week"* |
| Warm email tone | Friendly, informative, soft → CTA *"We'd love to connect when you're ready"* |
| Budget parsing | Extract number from any format; `1k` = 1000; unclear/missing = Warm |
| Slack Reject | Status → `Rejected`, no email, no further action |
| Service account | File path `./service_account.json`, not raw JSON |
| Persistence | SQLite, new file `database.py`, file `leads.db` |
| Google Sheets library | `gspread` (simpler syntax) |
| HubSpot client | plain `requests` against the REST API |
| Environment | virtual environment in `venv/` |
| Dependency versions | pinned exactly (`==`) to tested versions |

---

## 13. VERIFIED ENVIRONMENT (tested at Step 1)

- Python **3.13.9**, Windows 11, venv at `venv/`
- Run anything with: `venv\Scripts\python.exe <file>`
- **LangChain 1.3.14 / LangGraph 1.2.10 are installed — the v1 API.**
  Do **not** use old v0.x tutorial syntax in `classifier.py`.
- `StateGraph(dict)` compiles but **silently loses state between nodes** —
  each node's return value replaces the whole state instead of merging.
  Always declare a `TypedDict` state schema (`classifier.py` → `LeadState`).
- Groq **decommissioned `llama3-70b-8192`**. Using `llama-3.3-70b-versatile`
  (Groq's own replacement). Other models this key can reach:
  `llama-3.1-8b-instant`, `openai/gpt-oss-120b`, `qwen/qwen3.6-27b`.
- `pytz` timezone `Asia/Dhaka` confirmed working with APScheduler 3.11.3.

---

## 14. STILL OPEN (ask before the file that needs it)

- Non-secret settings (sheet tab name, `leads.db` path, Groq model name) —
  keep as plain constants in `config.py`, or move them into `.env`?
- How the Google Form actually reaches the webhook — Google Forms cannot POST
  on its own; a Google Apps Script `onFormSubmit` trigger is needed. To be
  handled at Step 12 (`webhook.py`).
- Whether to add a `.gitignore` (not in the approved file list).
