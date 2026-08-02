"""
email_sender.py
===============
The ONLY file that sends email. Uses Gmail's SMTP server.

Other files just call one function:

    import email_sender
    message_id = email_sender.send_email(
        "client@example.com", "Subject here", "Body here"
    )

Why an App Password:
    Google stopped allowing normal passwords over SMTP. You must turn
    on 2-Step Verification and create a 16-character App Password.
    config.py removes the spaces Google shows it with.

Why we keep the Message-ID:
    Every email has an id. If we save the id of the first email, the
    follow-up can point back at it and Gmail will show both messages
    in the SAME conversation thread instead of as two separate emails.
"""

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import make_msgid, formataddr

import config


# ==========================================================
# 0. TIDY UP THE LLM's LINE BREAKS
# ==========================================================

# Sign-offs a model might write. We cut from whichever comes first
# and put our own clean one back.
SIGN_OFFS = [
    "Best regards",
    "Kind regards",
    "Warm regards",
    "Best wishes",
    "Sincerely",
    "Regards,",
    "Cheers",
]


def tidy_body(text):
    """Give every email the same clean shape.

    The LLM is not consistent. Sometimes it writes the sign-off on
    its own lines, sometimes it runs the whole thing together as
    "... can help. Best regards, Peal Hasan BrightPath".

    Rather than hope the model behaves, we fix it here in Python:
      - one blank line between paragraphs
      - no trailing spaces
      - the sign-off always on three separate lines
    """
    if text is None:
        return ""

    body = str(text).replace("\r\n", "\n")

    # Drop whatever sign-off the model wrote - ours goes back below
    cut_at = len(body)
    for phrase in SIGN_OFFS:
        found = body.find(phrase)
        if found != -1 and found < cut_at:
            cut_at = found
    body = body[:cut_at]

    # Rebuild the paragraphs with one blank line between them
    paragraphs = []
    for line in body.split("\n"):
        line = line.strip()
        if line != "":
            paragraphs.append(line)

    body = "\n\n".join(paragraphs)

    return (body
            + "\n\nBest regards,\n"
            + config.SENDER_NAME + "\n"
            + config.COMPANY_NAME)


# ==========================================================
# 1. BUILD THE MESSAGE
# ==========================================================

def build_message(to_address, subject, body, reply_to_message_id=None):
    """Put together one plain-text email and return it.

    reply_to_message_id - the Message-ID of the first email.
                          Pass it for follow-ups so Gmail keeps both
                          emails in the same thread. Leave it None
                          for the first email.
    """
    message = EmailMessage()

    # Shows in the client's inbox as: Peal Hasan <hasanpeal545@gmail.com>
    message["From"] = formataddr((config.SENDER_NAME, config.GMAIL_ADDRESS))
    message["To"] = to_address
    message["Subject"] = subject

    # Our own id for this email, so a follow-up can refer back to it.
    # We use the sender's own domain (gmail.com). Without this, Python
    # uses the computer's name, which is not a real domain and makes
    # spam filters suspicious.
    sender_domain = config.GMAIL_ADDRESS.split("@")[-1]
    message["Message-ID"] = make_msgid(domain=sender_domain)

    if reply_to_message_id is not None and reply_to_message_id != "":
        message["In-Reply-To"] = reply_to_message_id
        message["References"] = reply_to_message_id

    message.set_content(body)
    return message


# ==========================================================
# 2. SEND
# ==========================================================

def send_email(to_address, subject, body, reply_to_message_id=None):
    """Send one email. Returns the Message-ID of what was sent.

    Raises an error if sending fails, so the caller can update the
    Processing Status and tell you about it in Slack.
    """
    message = build_message(to_address, subject, body, reply_to_message_id)

    context = ssl.create_default_context()

    try:
        server = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT,
                                  context=context, timeout=30)
        server.login(config.GMAIL_ADDRESS, config.GMAIL_APP_PASSWORD)
        server.send_message(message)
        server.quit()
    except smtplib.SMTPAuthenticationError:
        raise RuntimeError(
            "Gmail refused the login. Check GMAIL_ADDRESS and "
            "GMAIL_APP_PASSWORD in .env. The App Password is 16 "
            "characters and needs 2-Step Verification turned on."
        )

    return message["Message-ID"]


def check_connection():
    """Log in to Gmail and log straight out again.

    Proves the credentials work without sending anything.
    Returns True, or raises an error explaining what went wrong.
    """
    context = ssl.create_default_context()

    try:
        server = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT,
                                  context=context, timeout=30)
        server.login(config.GMAIL_ADDRESS, config.GMAIL_APP_PASSWORD)
        server.quit()
        return True
    except smtplib.SMTPAuthenticationError:
        raise RuntimeError(
            "Gmail refused the login. Check GMAIL_ADDRESS and "
            "GMAIL_APP_PASSWORD in .env."
        )


# ==========================================================
# 3. SELF TEST
#    Run:  venv\Scripts\python.exe email_sender.py
#    This sends a REAL email. Check the inbox afterwards.
# ==========================================================

TEST_RECIPIENT = "pealh184@gmail.com"


if __name__ == "__main__":
    print("=" * 70)
    print("  GMAIL SMTP SELF TEST")
    print("=" * 70)
    print("  Server    : " + config.SMTP_HOST + ":" + str(config.SMTP_PORT))
    print("  From      : " + config.SENDER_NAME + " <" + config.GMAIL_ADDRESS + ">")
    print("  To        : " + TEST_RECIPIENT)
    print()

    # --- step 1: can we log in at all? ---
    print("  1. Logging in to Gmail...")
    check_connection()
    print("     LOGIN OK - the App Password works")

    # --- step 2: send a real email in the Hot-lead style ---
    print()
    print("  2. Sending a real test email...")

    test_subject = "Test from your lead automation system"

    test_body = (
        "Hi Peal,\n\n"
        "This is an automated test from the lead qualification system "
        "you are building. If you can read this, Gmail SMTP is working.\n\n"
        "What has been proved:\n"
        "  - the App Password in .env is correct\n"
        "  - the system can send email to a lead's address\n"
        "  - the sign-off below is built from config.py\n\n"
        "No client was contacted. This is only a test.\n\n"
        "Best regards,\n"
        + config.SENDER_NAME + "\n"
        + config.COMPANY_NAME
    )

    message_id = send_email(TEST_RECIPIENT, test_subject, test_body)

    print("     SENT")
    print("     Message-ID: " + message_id)

    # --- step 3: send a follow-up in the same thread ---
    print()
    print("  3. Sending a follow-up that replies to that email...")

    followup_body = (
        "Hi Peal,\n\n"
        "This second email is a threading test. In Gmail it should "
        "appear INSIDE the same conversation as the first one, not as "
        "a separate email.\n\n"
        "That is how the real 3-business-day follow-up will behave.\n\n"
        "Best regards,\n"
        + config.SENDER_NAME + "\n"
        + config.COMPANY_NAME
    )

    followup_id = send_email(
        TEST_RECIPIENT,
        "Re: " + test_subject,
        followup_body,
        reply_to_message_id=message_id,
    )

    print("     SENT")
    print("     Message-ID: " + followup_id)

    print()
    print("=" * 70)
    print("  RESULT: STEP 8 PASSED")
    print("=" * 70)
    print("  Now open " + TEST_RECIPIENT + " and check that:")
    print("    - both emails arrived")
    print("    - they are grouped as ONE conversation, not two")
    print("    - the sender shows as '" + config.SENDER_NAME + "'")
    print("=" * 70)
