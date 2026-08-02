"""
prompts.py
==========
Every instruction we give the LLM lives in this one file.

Why one file:
  Prompts are the part you will change most often. If an email sounds
  wrong or a lead is classified badly, you edit the text here - never
  the code in classifier.py.

Three groups of prompts:
  1. CLASSIFICATION  -> is this lead Hot or Warm?
  2. EMAIL DRAFT     -> the reply email (different tone for Hot / Warm)
  3. FOLLOW-UP       -> the email sent 3 business days later

How the prompts are built:
  Plain string joining. No templating tricks, so the JSON examples
  inside the prompts stay readable exactly as written.
"""

import config


# ==========================================================
# 1. CLASSIFICATION
# ==========================================================

CLASSIFICATION_SYSTEM = (
    "You are a strict B2B lead qualification analyst for "
    + config.COMPANY_NAME + ", a company that provides "
    + config.COMPANY_SERVICES + ". "
    "You read a lead form submission and classify it. "
    "You are careful and never invent facts that are not in the form."
)


CLASSIFICATION_RULES = """
CLASSIFY THE LEAD AS EXACTLY ONE OF: "Hot" or "Warm".
There is no third option.

A lead is HOT only when ALL FOUR of these are true:
  1. The lead shows eagerness to work with us.
  2. Monthly budget is $1000 or more.
  3. Problem clarity is above 70% AND solution clarity is above 80%.
  4. They want to start immediately or within 1 month.

A lead is WARM when it looks like this:
  1. The lead shows interest but no urgency.
  2. Monthly budget is under $1000.
  3. Problem clarity is above 50% AND solution clarity is above 60%.
  4. The start timeline is unknown, or 3 to 6 months away.

IMPORTANT DEFAULT:
  If the lead does not clearly meet ALL FOUR Hot conditions,
  classify it as "Warm". When you are unsure, choose "Warm".

WHAT THE CLARITY NUMBERS MEAN:
  Problem clarity  = how clearly the lead described their actual problem.
  Solution clarity = how clearly we can tell what service would fix it.
  Judge both from the form answers only. Do not guess beyond them.
"""


CLASSIFICATION_OUTPUT = """
Return ONLY a JSON object. No markdown, no code fences, no extra text.
Use exactly these five keys:

{
  "ai_summary": "2 to 3 sentences describing who this lead is and what they need.",
  "lead_temperature": "Hot or Warm",
  "qualification": "One of: Qualified, Partially Qualified, Not Qualified",
  "reason": "1 to 2 sentences explaining why you chose that temperature and qualification.",
  "recommended_action": "One concrete next step for the sales team, in one short sentence."
}

Keep every value short enough to fit in a spreadsheet cell.
Write in plain English. Do not use bullet points or line breaks inside values.
"""


def build_classification_prompt(lead, budget_number):
    """Build the full classification prompt for one lead.

    lead          - the dictionary that sheets.get_row() returns
    budget_number - the monthly budget in USD as a number, or None
                    if it could not be read from the form text.
                    classifier.py works this number out, not the LLM.
    """
    if budget_number is None:
        budget_line = ("Budget in USD per month: UNKNOWN "
                       "(the answer was not a clear number)")
    else:
        budget_line = "Budget in USD per month: " + str(budget_number)

    return (
        CLASSIFICATION_RULES
        + "\n\nLEAD FORM SUBMISSION\n"
        + "--------------------\n"
        + "Full Name: " + lead["full_name"] + "\n"
        + "Company Name: " + lead["company_name"] + "\n"
        + "Business Type: " + lead["business_type"] + "\n"
        + "Problem they want solved: " + lead["problem"] + "\n"
        + "Estimated Monthly Budget (raw answer): " + lead["budget"] + "\n"
        + budget_line + "\n"
        + "When they want to start: " + lead["start_time"] + "\n"
        + "\n" + CLASSIFICATION_OUTPUT
    )


# ==========================================================
# 2. EMAIL DRAFT
#    Hot and Warm leads get a different tone and a different CTA.
# ==========================================================

EMAIL_SYSTEM = (
    "You write short, human, professional sales emails for "
    + config.SENDER_NAME + " at " + config.COMPANY_NAME + ". "
    "You never use placeholders like [Your Name] or [Company]. "
    "You never invent prices, dates, case studies or client names."
)


HOT_EMAIL_STYLE = """
TONE: urgent, excited and direct.
The lead is ready to move, so match their energy and get to the point fast.

CALL TO ACTION:
  Ask them to schedule a call this week. Use wording close to
  "Let's schedule a call this week".

LENGTH: 120 to 160 words.
"""


WARM_EMAIL_STYLE = """
TONE: friendly, informative and soft.
The lead is interested but not in a hurry, so do not push. Be helpful
and give them a reason to keep the conversation open.

CALL TO ACTION:
  Invite them to connect whenever they are ready. Use wording close to
  "We'd love to connect when you're ready".

LENGTH: 120 to 160 words.
"""


EMAIL_OUTPUT = """
Return ONLY a JSON object. No markdown, no code fences, no extra text.
Use exactly these two keys:

{
  "subject": "A short, specific subject line. No more than 60 characters.",
  "body": "The full email text, ready to send."
}

RULES FOR THE BODY:
  - Start with "Hi <first name>,"
  - Plain text only. No markdown, no bold, no bullet symbols.
  - Use \\n for line breaks between paragraphs.
  - Mention their company and their specific problem so it feels personal.
  - End with this exact sign-off:
        Best regards,
        SENDER_NAME
        COMPANY_NAME
  - Do not add anything after the sign-off.
"""


def build_email_prompt(lead, lead_temperature, ai_summary):
    """Build the reply-email prompt for one lead.

    lead_temperature - "Hot" or "Warm"; picks which style block is used.
    ai_summary       - the summary the classifier already produced.
    """
    if lead_temperature == "Hot":
        style = HOT_EMAIL_STYLE
    else:
        style = WARM_EMAIL_STYLE

    output_rules = EMAIL_OUTPUT
    output_rules = output_rules.replace("SENDER_NAME", config.SENDER_NAME)
    output_rules = output_rules.replace("COMPANY_NAME", config.COMPANY_NAME)

    return (
        "Write a reply email to a new lead who filled in our contact form.\n"
        + "\n" + style
        + "\nLEAD DETAILS\n"
        + "------------\n"
        + "Full Name: " + lead["full_name"] + "\n"
        + "Company Name: " + lead["company_name"] + "\n"
        + "Business Type: " + lead["business_type"] + "\n"
        + "Problem they want solved: " + lead["problem"] + "\n"
        + "When they want to start: " + lead["start_time"] + "\n"
        + "Lead temperature: " + lead_temperature + "\n"
        + "Our summary of this lead: " + ai_summary + "\n"
        + "\nWHAT WE DO\n"
        + "----------\n"
        + config.COMPANY_NAME + " provides " + config.COMPANY_SERVICES + ".\n"
        + "\n" + output_rules
    )


# ==========================================================
# 3. FOLLOW-UP EMAIL
#    Sent 3 business days after the first email.
# ==========================================================

FOLLOWUP_STYLE = """
TONE: polite, light and low pressure. This is a second touch, not a chase.

WHAT IT MUST DO:
  - Clearly refer back to the first email we sent them.
  - Remind them briefly of the problem they told us about.
  - Make it easy to reply, even with a one-line answer.
  - Do not repeat the first email word for word.
  - Do not sound automated or annoyed.

LENGTH: 80 to 120 words. Shorter than the first email.
"""


def build_followup_prompt(lead, original_subject, original_body):
    """Build the follow-up prompt, 3 business days after the first email."""
    output_rules = EMAIL_OUTPUT
    output_rules = output_rules.replace("SENDER_NAME", config.SENDER_NAME)
    output_rules = output_rules.replace("COMPANY_NAME", config.COMPANY_NAME)

    return (
        "Write a follow-up email. We emailed this lead "
        + str(config.FOLLOWUP_DAYS)
        + " days ago and they have not replied yet.\n"
        + "\n" + FOLLOWUP_STYLE
        + "\nLEAD DETAILS\n"
        + "------------\n"
        + "Full Name: " + lead["full_name"] + "\n"
        + "Company Name: " + lead["company_name"] + "\n"
        + "Problem they want solved: " + lead["problem"] + "\n"
        + "\nTHE FIRST EMAIL WE ALREADY SENT THEM\n"
        + "------------------------------------\n"
        + "Subject: " + original_subject + "\n"
        + original_body + "\n"
        + "\n" + output_rules
        + "\nFor the subject line, reply to the same thread by using:\n"
        + "  Re: " + original_subject + "\n"
    )


# ==========================================================
# 4. SELF TEST
#    Run:  venv\Scripts\python.exe prompts.py
#    No API call is made. It only prints the finished prompts
#    so you can read exactly what the LLM will receive.
# ==========================================================

if __name__ == "__main__":
    sample_lead = {
        "full_name": "Peal Hasan",
        "company_name": "SP Automation Agency",
        "business_type": "Professional Services",
        "problem": "Can response quickly to the Customer",
        "budget": "$1000 - $2, 500",
        "start_time": "Immedietly",
    }

    print("=" * 70)
    print("  COMPANY DETAILS USED IN EVERY EMAIL")
    print("=" * 70)
    print("  Company  : " + config.COMPANY_NAME)
    print("  Sender   : " + config.SENDER_NAME)
    print("  Services : " + config.COMPANY_SERVICES)

    print()
    print("=" * 70)
    print("  1. CLASSIFICATION PROMPT")
    print("=" * 70)
    print(build_classification_prompt(sample_lead, 1000))

    print()
    print("=" * 70)
    print("  2a. EMAIL PROMPT - HOT LEAD")
    print("=" * 70)
    print(build_email_prompt(sample_lead, "Hot",
                             "Peal Hasan runs a professional services agency "
                             "and needs faster customer response."))

    print()
    print("=" * 70)
    print("  2b. EMAIL PROMPT - WARM LEAD (only the style block differs)")
    print("=" * 70)
    print(WARM_EMAIL_STYLE)

    print()
    print("=" * 70)
    print("  3. FOLLOW-UP PROMPT")
    print("=" * 70)
    print(build_followup_prompt(
        sample_lead,
        "Let's speed up your customer response times",
        "Hi Peal,\n\nThanks for reaching out...\n\nBest regards,\n"
        + config.SENDER_NAME + "\n" + config.COMPANY_NAME))

    print()
    print("=" * 70)
    print("  RESULT: STEP 6 PASSED - all 3 prompts built without errors")
    print("=" * 70)
