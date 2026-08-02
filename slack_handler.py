"""
slack_handler.py
================
The ONLY file that talks to Slack.

What it does:
  - posts the lead + email draft to your channel with 3 buttons
  - opens an edit popup when you click the pencil button
  - rewrites the message after you decide
  - sends you plain notifications (for example the HubSpot one)
  - checks that a button click really came from Slack

About the Edit button:
  Slack does not let a person edit a message that a bot wrote. Only
  the author can edit a message. So the pencil button opens a popup
  (Slack calls it a "modal") with the draft already filled in. You
  change the text, press Save, and the Slack message updates. Then
  you press Approve.

Who calls what:
  webhook.py receives the button clicks and calls the functions here.
  This file never decides anything - it only talks to Slack.
"""

import json

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError
from slack_sdk.signature import SignatureVerifier

import config


client = WebClient(token=config.SLACK_BOT_TOKEN)
verifier = SignatureVerifier(config.SLACK_SIGNING_SECRET)


# Names for the three buttons and the popup.
# webhook.py checks these names to know what you clicked.
ACTION_APPROVE = "approve_lead"
ACTION_REJECT = "reject_lead"
ACTION_EDIT = "edit_lead"
MODAL_CALLBACK = "edit_email_modal"

# Slack refuses text longer than 3000 characters in one block
SLACK_TEXT_LIMIT = 2900


def shorten(text, limit=SLACK_TEXT_LIMIT):
    """Cut text down so Slack accepts it."""
    if text is None:
        return ""
    if len(text) <= limit:
        return text
    return text[:limit] + "\n... (shortened)"


# ==========================================================
# 1. BUILD THE MESSAGE
# ==========================================================

def build_approval_blocks(lead_id, lead, subject, body):
    """Build the Slack message: lead summary, draft, three buttons."""

    if lead.get("temperature", "") == "Hot":
        headline = "Hot Lead - approval needed"
        emoji = ":fire:"
    else:
        headline = "Warm Lead - approval needed"
        emoji = ":sun_behind_cloud:"

    summary = (
        "*Name:* " + str(lead.get("full_name", "")) + "\n"
        + "*Company:* " + str(lead.get("company", "")) + "\n"
        + "*Business type:* " + str(lead.get("business_type", "")) + "\n"
        + "*Budget:* " + str(lead.get("budget", "")) + "\n"
        + "*Email:* " + str(lead.get("email", "")) + "\n"
        + "*Sheet row:* " + str(lead.get("row_number", ""))
    )

    return [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": emoji + " " + headline},
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": summary},
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": "*Subject:* " + shorten(subject, 200)},
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": "```" + shorten(body) + "```"},
        },
        {
            "type": "actions",
            "block_id": "decision_buttons",
            "elements": [
                {
                    "type": "button",
                    "action_id": ACTION_APPROVE,
                    "style": "primary",
                    "text": {"type": "plain_text", "text": "Approve"},
                    "value": str(lead_id),
                },
                {
                    "type": "button",
                    "action_id": ACTION_REJECT,
                    "style": "danger",
                    "text": {"type": "plain_text", "text": "Reject"},
                    "value": str(lead_id),
                },
                {
                    "type": "button",
                    "action_id": ACTION_EDIT,
                    "text": {"type": "plain_text", "text": "Edit"},
                    "value": str(lead_id),
                },
            ],
        },
    ]


# ==========================================================
# 2. SEND AND UPDATE
# ==========================================================

def send_approval_request(lead_id, lead, subject, body):
    """Post the approval message. Returns the Slack message id (ts).

    Save that ts with the lead - it is how a button click is traced
    back to the right lead later.
    """
    blocks = build_approval_blocks(lead_id, lead, subject, body)

    response = client.chat_postMessage(
        channel=config.SLACK_CHANNEL_ID,
        blocks=blocks,
        text="Lead approval needed: " + str(lead.get("full_name", "")),
    )
    return response["ts"]


def update_approval_message(slack_ts, lead_id, lead, subject, body):
    """Redraw the message with the edited draft, buttons still there."""
    blocks = build_approval_blocks(lead_id, lead, subject, body)

    client.chat_update(
        channel=config.SLACK_CHANNEL_ID,
        ts=slack_ts,
        blocks=blocks,
        text="Lead approval needed: " + str(lead.get("full_name", "")),
    )


def close_approval_message(slack_ts, lead, decision_line):
    """Replace the message after a decision, so the buttons disappear.

    decision_line is something like
        ":white_check_mark: Approved by you - email sent"
    """
    blocks = [
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": decision_line},
        },
        {
            "type": "context",
            "elements": [{
                "type": "mrkdwn",
                "text": str(lead.get("full_name", "")) + " - "
                        + str(lead.get("company", "")) + " - "
                        + str(lead.get("email", "")),
            }],
        },
    ]

    client.chat_update(
        channel=config.SLACK_CHANNEL_ID,
        ts=slack_ts,
        blocks=blocks,
        text=decision_line,
    )


def send_notification(text):
    """Send a plain message to the channel (no buttons)."""
    client.chat_postMessage(channel=config.SLACK_CHANNEL_ID, text=text)


# ==========================================================
# 3. THE EDIT POPUP
# ==========================================================

def open_edit_modal(trigger_id, lead_id, slack_ts, subject, body):
    """Open the popup with the current draft filled in.

    trigger_id comes from the button click and is only valid for a
    few seconds, so webhook.py must call this straight away.

    private_metadata is a small note Slack hands back to us when you
    press Save, so we know which lead and which message to update.
    """
    note = json.dumps({"lead_id": lead_id, "slack_ts": slack_ts})

    view = {
        "type": "modal",
        "callback_id": MODAL_CALLBACK,
        "private_metadata": note,
        "title": {"type": "plain_text", "text": "Edit the email"},
        "submit": {"type": "plain_text", "text": "Save"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "blocks": [
            {
                "type": "input",
                "block_id": "subject_block",
                "label": {"type": "plain_text", "text": "Subject"},
                "element": {
                    "type": "plain_text_input",
                    "action_id": "subject_input",
                    "initial_value": shorten(subject, 150),
                },
            },
            {
                "type": "input",
                "block_id": "body_block",
                "label": {"type": "plain_text", "text": "Email body"},
                "element": {
                    "type": "plain_text_input",
                    "action_id": "body_input",
                    "multiline": True,
                    "initial_value": shorten(body),
                },
            },
        ],
    }

    client.views_open(trigger_id=trigger_id, view=view)


# ==========================================================
# 4. READ WHAT SLACK SENT US
# ==========================================================

def verify_request(raw_body, timestamp, signature):
    """True when the request really came from your Slack app.

    Anyone can send a POST to our public webhook URL, so every
    interaction must be checked against the signing secret.

    A request with missing or broken headers is simply not valid.
    We catch the error here so a junk request gets a clean "no"
    instead of crashing the server.
    """
    if not timestamp or not signature:
        return False

    try:
        return verifier.is_valid(body=raw_body, timestamp=timestamp,
                                 signature=signature)
    except Exception:
        return False


def read_button_click(payload):
    """Pull the useful parts out of a button click.

    Returns a dictionary:
        action     - approve_lead / reject_lead / edit_lead
        lead_id    - which lead (a number)
        slack_ts   - which message
        trigger_id - needed to open the popup
        user_name  - who clicked
    """
    action = payload["actions"][0]

    return {
        "action": action["action_id"],
        "lead_id": int(action["value"]),
        "slack_ts": payload["message"]["ts"],
        "trigger_id": payload.get("trigger_id", ""),
        "user_name": payload.get("user", {}).get("username", "you"),
    }


def read_modal_submit(payload):
    """Pull the edited text out of the popup when you press Save.

    Returns a dictionary:
        lead_id, slack_ts, subject, body
    """
    view = payload["view"]
    note = json.loads(view["private_metadata"])
    values = view["state"]["values"]

    return {
        "lead_id": int(note["lead_id"]),
        "slack_ts": note["slack_ts"],
        "subject": values["subject_block"]["subject_input"]["value"],
        "body": values["body_block"]["body_input"]["value"],
    }


# ==========================================================
# 5. SELF TEST
#    Run:  venv\Scripts\python.exe slack_handler.py
#    Posts a REAL message to your channel. Go and look at it.
#    The buttons will not work yet - webhook.py (step 12) does that.
# ==========================================================

if __name__ == "__main__":
    print("=" * 70)
    print("  SLACK SELF TEST")
    print("=" * 70)

    # --- who are we? ---
    try:
        me = client.auth_test()
        print("  Bot name  : " + me["user"])
        print("  Workspace : " + me["team"])
        print("  Channel   : " + config.SLACK_CHANNEL_ID)
    except SlackApiError as error:
        print("  FAILED to log in: " + str(error.response["error"]))
        print("  -> Check SLACK_BOT_TOKEN in .env (it starts with xoxb-)")
        raise SystemExit(1)

    # --- post a sample approval message ---
    sample_lead = {
        "full_name": "Peal Hasan",
        "company": "SP Automation Agency",
        "business_type": "Professional Services",
        "budget": "$1000 - $2, 500",
        "email": "pealh184@gmail.com",
        "row_number": 2,
        "temperature": "Hot",
    }

    sample_subject = "Let's speed up your customer response times"

    sample_body = (
        "Hi Peal,\n\n"
        "Thanks for reaching out about SP Automation Agency. Slow customer "
        "response times cost real revenue, and that is exactly the kind of "
        "problem we fix.\n\n"
        "Since you want to start immediately, let's schedule a call this "
        "week to map out what automation would look like for your team.\n\n"
        "Best regards,\n"
        + config.SENDER_NAME + "\n"
        + config.COMPANY_NAME
    )

    print()
    print("  Posting the approval message...")

    try:
        message_ts = send_approval_request(999, sample_lead,
                                           sample_subject, sample_body)
        print("  POSTED. Slack message id (ts) = " + message_ts)
    except SlackApiError as error:
        code = error.response["error"]
        print("  FAILED: " + code)
        if code == "not_in_channel":
            print("  -> Invite the bot: type /invite @" + me["user"]
                  + " in the channel")
        elif code == "channel_not_found":
            print("  -> Check SLACK_CHANNEL_ID in .env")
        elif code == "missing_scope":
            print("  -> Add the 'chat:write' scope to the app, then reinstall")
        raise SystemExit(1)

    # --- send a plain notification too ---
    print("  Posting a plain notification...")
    send_notification(
        ":white_check_mark: Peal Hasan has been stored in HubSpot "
        "as a Hot lead.  _(this is a test message)_"
    )
    print("  POSTED.")

    print()
    print("=" * 70)
    print("  RESULT: STEP 9 PASSED")
    print("=" * 70)
    print("  Open Slack and check that you see:")
    print("    - a red 'Hot Lead' header with the lead details")
    print("    - the full email draft in a grey box")
    print("    - three buttons: Approve (green), Reject (red), Edit")
    print("    - a second plain message below it")
    print()
    print("  The buttons do nothing yet. They start working in step 12,")
    print("  when webhook.py is running and Slack knows where to send")
    print("  the clicks.")
    print("=" * 70)
