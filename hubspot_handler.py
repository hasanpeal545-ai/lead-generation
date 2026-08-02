"""
hubspot_handler.py
==================
The ONLY file that talks to HubSpot.

What it does:
  - makes sure our 4 custom fields exist in HubSpot
  - looks for a contact by email address
  - creates the contact, or updates it if it is already there
  - keeps a running history of the emails we sent them

Why custom fields:
  HubSpot ships with firstname, lastname, email and company, but it
  has no place for "Lead Temperature", "Estimated Monthly Budget",
  "Business Type" or an email history. So we create those four once,
  the first time this file runs.

Other files just call one function:

    import hubspot_handler
    contact_id = hubspot_handler.save_contact(...)

We use plain HTTP calls with requests, not HubSpot's SDK. Fewer
dependencies, and you can read exactly what is being sent.
"""

import requests

import config


# How long to wait for HubSpot before giving up
TIMEOUT = 30

# Our four custom fields: internal name -> (label, field type)
CUSTOM_PROPERTIES = {
    "lead_temperature": ("Lead Temperature", "text"),
    "estimated_monthly_budget": ("Estimated Monthly Budget", "text"),
    "business_type": ("Business Type", "text"),
    "email_thread_history": ("Email Thread History", "textarea"),
}


def get_headers():
    """The headers every HubSpot request needs."""
    return {
        "Authorization": "Bearer " + config.HUBSPOT_API_TOKEN,
        "Content-Type": "application/json",
    }


def explain_error(response):
    """Turn a failed HubSpot response into a message you can act on."""
    if response.status_code == 401:
        return ("HubSpot rejected the token. Check HUBSPOT_API_TOKEN in "
                ".env (it starts with pat-).")
    if response.status_code == 403:
        return ("The private app is missing a scope. Open HubSpot -> "
                "Settings -> Integrations -> Private Apps -> your app -> "
                "Scopes, and tick: crm.objects.contacts.read, "
                "crm.objects.contacts.write, crm.schemas.contacts.read, "
                "crm.schemas.contacts.write. Then save and reinstall.")
    return ("HubSpot returned " + str(response.status_code) + ": "
            + response.text[:400])


# ==========================================================
# 1. MAKE SURE OUR CUSTOM FIELDS EXIST
# ==========================================================

def property_exists(property_name):
    """True if this contact field is already in HubSpot."""
    url = (config.HUBSPOT_BASE_URL + "/crm/v3/properties/contacts/"
           + property_name)
    response = requests.get(url, headers=get_headers(), timeout=TIMEOUT)

    if response.status_code == 200:
        return True
    if response.status_code == 404:
        return False

    raise RuntimeError(explain_error(response))


def create_property(property_name, label, field_type):
    """Create one custom contact field in HubSpot."""
    url = config.HUBSPOT_BASE_URL + "/crm/v3/properties/contacts"

    body = {
        "name": property_name,
        "label": label,
        "type": "string",
        "fieldType": field_type,
        "groupName": "contactinformation",
    }

    response = requests.post(url, headers=get_headers(), json=body,
                             timeout=TIMEOUT)

    if response.status_code not in (200, 201):
        raise RuntimeError(explain_error(response))


def setup_properties():
    """Create any of our 4 fields that are missing.

    Safe to run every time. Returns the list of fields it created.
    """
    created = []

    for property_name in CUSTOM_PROPERTIES:
        label, field_type = CUSTOM_PROPERTIES[property_name]
        if not property_exists(property_name):
            create_property(property_name, label, field_type)
            created.append(property_name)

    return created


# ==========================================================
# 2. FIND A CONTACT
# ==========================================================

def find_contact_by_email(email):
    """Look for a contact with this email address.

    Returns the contact dictionary, or None if there is no match.
    """
    url = config.HUBSPOT_BASE_URL + "/crm/v3/objects/contacts/search"

    body = {
        "filterGroups": [{
            "filters": [{
                "propertyName": "email",
                "operator": "EQ",
                "value": email,
            }]
        }],
        "properties": ["email", "firstname", "lastname",
                       "email_thread_history"],
        "limit": 1,
    }

    response = requests.post(url, headers=get_headers(), json=body,
                             timeout=TIMEOUT)

    if response.status_code != 200:
        raise RuntimeError(explain_error(response))

    results = response.json().get("results", [])
    if len(results) == 0:
        return None
    return results[0]


# ==========================================================
# 3. CREATE OR UPDATE
# ==========================================================

def split_name(full_name):
    """Split 'Peal Hasan' into ('Peal', 'Hasan').

    A single word becomes the first name with an empty last name.
    """
    parts = str(full_name).strip().split()
    if len(parts) == 0:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], " ".join(parts[1:])


def build_history_entry(subject, body):
    """Format one sent email for the history field."""
    return ("--- Email sent ---\n"
            + "Subject: " + str(subject) + "\n"
            + str(body) + "\n")


def save_contact(full_name, email, company, business_type, budget,
                 lead_temperature, email_subject, email_body):
    """Create the contact, or update it if the email already exists.

    The email is added to the end of the existing history, so nothing
    that was already stored is lost.

    Returns a dictionary:
        contact_id - the HubSpot id
        was_new    - True if we created it, False if we updated it
    """
    first_name, last_name = split_name(full_name)
    new_entry = build_history_entry(email_subject, email_body)

    existing = find_contact_by_email(email)

    properties = {
        "email": email,
        "firstname": first_name,
        "lastname": last_name,
        "company": company,
        "business_type": business_type,
        "estimated_monthly_budget": budget,
        "lead_temperature": lead_temperature,
    }

    if existing is None:
        # --- brand new contact ---
        properties["email_thread_history"] = new_entry

        url = config.HUBSPOT_BASE_URL + "/crm/v3/objects/contacts"
        response = requests.post(url, headers=get_headers(),
                                 json={"properties": properties},
                                 timeout=TIMEOUT)

        if response.status_code not in (200, 201):
            raise RuntimeError(explain_error(response))

        return {"contact_id": response.json()["id"], "was_new": True}

    # --- contact already there: add to the history ---
    contact_id = existing["id"]
    old_history = existing.get("properties", {}).get("email_thread_history")
    if old_history is None:
        old_history = ""

    properties["email_thread_history"] = old_history + "\n" + new_entry

    url = config.HUBSPOT_BASE_URL + "/crm/v3/objects/contacts/" + contact_id
    response = requests.patch(url, headers=get_headers(),
                              json={"properties": properties},
                              timeout=TIMEOUT)

    if response.status_code != 200:
        raise RuntimeError(explain_error(response))

    return {"contact_id": contact_id, "was_new": False}


def add_email_to_history(email, subject, body):
    """Append one more email to a contact's history.

    Used after the follow-up email goes out.
    Does nothing if the contact is not in HubSpot.
    """
    existing = find_contact_by_email(email)
    if existing is None:
        return False

    contact_id = existing["id"]
    old_history = existing.get("properties", {}).get("email_thread_history")
    if old_history is None:
        old_history = ""

    url = config.HUBSPOT_BASE_URL + "/crm/v3/objects/contacts/" + contact_id
    response = requests.patch(
        url,
        headers=get_headers(),
        json={"properties": {
            "email_thread_history": old_history + "\n"
                                    + build_history_entry(subject, body)
        }},
        timeout=TIMEOUT,
    )

    if response.status_code != 200:
        raise RuntimeError(explain_error(response))

    return True


# Account details are the same every time, so we fetch them once
_account = None


def get_account():
    """Your HubSpot account id and web address. Fetched once, then reused."""
    global _account

    if _account is not None:
        return _account

    url = config.HUBSPOT_BASE_URL + "/account-info/v3/details"
    response = requests.get(url, headers=get_headers(), timeout=TIMEOUT)

    if response.status_code != 200:
        # Not important enough to stop the app over
        _account = {"portalId": "", "uiDomain": "app.hubspot.com"}
        return _account

    _account = response.json()
    return _account


def contact_url(contact_id):
    """A link you can open in the browser to see the contact."""
    account = get_account()
    return ("https://" + str(account.get("uiDomain", "app.hubspot.com"))
            + "/contacts/" + str(account.get("portalId", ""))
            + "/contact/" + str(contact_id))


# ==========================================================
# 4. SELF TEST
#    Run:  venv\Scripts\python.exe hubspot_handler.py
#    This creates a REAL contact in your HubSpot. You can delete
#    it afterwards from the HubSpot UI.
# ==========================================================

if __name__ == "__main__":
    print("=" * 70)
    print("  HUBSPOT SELF TEST")
    print("=" * 70)

    # --- step 1: custom fields ---
    print("  1. Checking our 4 custom fields...")
    created = setup_properties()

    for property_name in CUSTOM_PROPERTIES:
        if property_name in created:
            print("     CREATED  " + property_name)
        else:
            print("     already there  " + property_name)

    # --- step 2: create or update a contact ---
    print()
    print("  2. Saving a contact...")

    result = save_contact(
        full_name="Peal Hasan",
        email="pealh184@gmail.com",
        company="SP Automation Agency",
        business_type="Professional Services",
        budget="$1000 - $2, 500",
        lead_temperature="Hot",
        email_subject="Let's speed up your customer response times",
        email_body="Hi Peal,\n\nThanks for reaching out about SP Automation "
                   "Agency...\n\nBest regards,\n" + config.SENDER_NAME,
    )

    if result["was_new"]:
        print("     CREATED a new contact")
    else:
        print("     UPDATED the existing contact")
    print("     Contact id: " + result["contact_id"])

    # --- step 3: read it back ---
    print()
    print("  3. Reading it back from HubSpot...")

    saved = find_contact_by_email("pealh184@gmail.com")
    if saved is None:
        print("     FAILED - could not find the contact we just saved")
        raise SystemExit(1)

    print("     Found: " + str(saved["properties"].get("firstname"))
          + " " + str(saved["properties"].get("lastname")))

    # --- step 4: prove the history appends instead of overwriting ---
    print()
    print("  4. Adding a follow-up email to the history...")
    add_email_to_history(
        "pealh184@gmail.com",
        "Re: Let's speed up your customer response times",
        "Hi Peal,\n\nJust following up on my earlier note...",
    )

    saved = find_contact_by_email("pealh184@gmail.com")
    history = saved["properties"].get("email_thread_history", "")
    entries = history.count("--- Email sent ---")
    print("     Emails now stored in the history: " + str(entries))

    print()
    print("=" * 70)
    if entries >= 2:
        print("  RESULT: STEP 10 PASSED")
    else:
        print("  RESULT: history did not append properly")
    print("=" * 70)
    print("  Open this link to see the contact:")
    print("  " + contact_url(result["contact_id"]))
    print("=" * 70)
