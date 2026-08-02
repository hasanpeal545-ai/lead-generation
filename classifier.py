"""
classifier.py
=============
The LangGraph AI agent that decides if a lead is Hot or Warm.

The graph has three steps (LangGraph calls them "nodes"):

    START -> read_budget -> ask_llm -> check_result -> END

  1. read_budget   plain Python pulls the number out of the budget
                   text. The LLM is bad at arithmetic, so we do it here.
  2. ask_llm       sends the prompt to Groq and reads the JSON back.
                   Retries politely if we hit the free-tier rate limit.
  3. check_result  makes sure the answer only contains values we allow.
                   A broken answer becomes a safe "Warm" instead of a crash.

Other files just call one function:

    import classifier
    result = classifier.classify(lead)
"""

import json
import re
import time
from typing import TypedDict

from langchain_groq import ChatGroq
from langgraph.graph import StateGraph, START, END

import config
import prompts


# ==========================================================
# 0. THE STATE
#    This is the box of data that travels through the graph.
#    Each node reads what it needs and adds its own piece.
#
#    LangGraph needs this list of names up front. Without it,
#    each node's answer would wipe out the previous node's work.
# ==========================================================

class LeadState(TypedDict):
    lead: dict            # the row from the sheet
    budget_number: int    # filled by step 1 (can also be None)
    raw_reply: str        # filled by step 2 (the LLM text)
    result: dict          # filled by step 3 (the five clean fields)


# The only values we accept back from the LLM
ALLOWED_TEMPERATURES = ["Hot", "Warm"]
ALLOWED_QUALIFICATIONS = ["Qualified", "Partially Qualified", "Not Qualified"]


# ==========================================================
# 1. BUDGET READER  (plain Python, no AI)
# ==========================================================

def parse_budget(budget_text):
    """Turn the budget answer into a number of US dollars per month.

    Returns None when no number can be found.

    Examples:
        "$1500"            -> 1500
        "1k"               -> 1000
        "$1,000 - $2,500"  -> 1000   (a range: we take the lower number)
        "Less than $500"   -> 500
        "not sure"         -> None
    """
    if budget_text is None:
        return None

    text = str(budget_text).lower().replace(",", "")

    # First number in the text. For a range this is the lower end,
    # which keeps us on the safe side.
    match = re.search(r"(\d+(?:\.\d+)?)\s*(k?)", text)
    if match is None:
        return None

    number = float(match.group(1))
    if match.group(2) == "k":
        number = number * 1000

    return int(number)


# ==========================================================
# 2. THE LLM
# ==========================================================

def get_llm():
    """Create the Groq chat model."""
    return ChatGroq(
        model=config.GROQ_MODEL,
        api_key=config.GROQ_API_KEY,
        temperature=config.GROQ_TEMPERATURE,
    )


def is_rate_limit_error(error):
    """True when Groq said 'too many requests'."""
    text = str(error).lower()
    return "rate limit" in text or "429" in text or "too many requests" in text


def ask_groq(system_text, user_text):
    """Send one prompt to Groq and return the reply text.

    The free tier has rate limits, so we wait and try again a few times
    instead of crashing. Waits get longer each try: 5s, 10s, 15s.
    """
    llm = get_llm()
    messages = [
        {"role": "system", "content": system_text},
        {"role": "user", "content": user_text},
    ]

    attempt = 1
    while attempt <= config.GROQ_MAX_RETRIES:
        try:
            reply = llm.invoke(messages)
            return reply.content
        except Exception as error:
            if is_rate_limit_error(error) and attempt < config.GROQ_MAX_RETRIES:
                wait_seconds = 5 * attempt
                print("  Groq rate limit hit. Waiting "
                      + str(wait_seconds) + "s, then trying again...")
                time.sleep(wait_seconds)
                attempt = attempt + 1
            else:
                raise

    raise RuntimeError("Groq did not answer after "
                       + str(config.GROQ_MAX_RETRIES) + " tries.")


# ==========================================================
# 3. JSON READER
# ==========================================================

def read_json(text):
    """Turn the LLM reply into a dictionary.

    Models sometimes wrap JSON in ```json fences or add a sentence
    before it, so we cut out the part between the first { and last }.
    Returns None if nothing usable is found.
    """
    if text is None:
        return None

    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end < start:
        return None

    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None


# ==========================================================
# 4. THE THREE GRAPH NODES
#    Each one takes the state dictionary and returns what changed.
# ==========================================================

def read_budget_node(state):
    """Step 1 - work out the budget number."""
    lead = state["lead"]
    budget_number = parse_budget(lead.get("budget", ""))
    return {"budget_number": budget_number}


def ask_llm_node(state):
    """Step 2 - ask Groq to classify the lead."""
    lead = state["lead"]
    prompt_text = prompts.build_classification_prompt(
        lead, state["budget_number"]
    )
    reply_text = ask_groq(prompts.CLASSIFICATION_SYSTEM, prompt_text)
    return {"raw_reply": reply_text}


def check_result_node(state):
    """Step 3 - clean up the answer so the sheet never gets junk."""
    answer = read_json(state["raw_reply"])

    if answer is None:
        # The model did not return usable JSON. Fall back safely.
        return {"result": {
            "ai_summary": "Could not read the AI response.",
            "lead_temperature": "Warm",
            "qualification": "Partially Qualified",
            "reason": "The AI reply was not valid JSON, so this lead was "
                      "marked Warm for manual review.",
            "recommended_action": "Review this lead by hand.",
        }}

    temperature = str(answer.get("lead_temperature", "")).strip().title()
    if temperature not in ALLOWED_TEMPERATURES:
        temperature = "Warm"

    qualification = str(answer.get("qualification", "")).strip().title()
    if qualification not in ALLOWED_QUALIFICATIONS:
        qualification = "Partially Qualified"

    return {"result": {
        "ai_summary": str(answer.get("ai_summary", "")).strip(),
        "lead_temperature": temperature,
        "qualification": qualification,
        "reason": str(answer.get("reason", "")).strip(),
        "recommended_action": str(answer.get("recommended_action", "")).strip(),
    }}


# ==========================================================
# 5. BUILD THE GRAPH
#    Built once when this file is first imported.
# ==========================================================

def build_graph():
    """Wire the three nodes together in a straight line."""
    builder = StateGraph(LeadState)

    builder.add_node("read_budget", read_budget_node)
    builder.add_node("ask_llm", ask_llm_node)
    builder.add_node("check_result", check_result_node)

    builder.add_edge(START, "read_budget")
    builder.add_edge("read_budget", "ask_llm")
    builder.add_edge("ask_llm", "check_result")
    builder.add_edge("check_result", END)

    return builder.compile()


graph = build_graph()


# ==========================================================
# 6. THE FUNCTION EVERY OTHER FILE CALLS
# ==========================================================

def classify(lead):
    """Classify one lead.

    lead - the dictionary that sheets.get_row() returns

    Returns a dictionary with these five keys:
        ai_summary, lead_temperature, qualification,
        reason, recommended_action
    """
    final_state = graph.invoke({"lead": lead})
    return final_state["result"]


# ==========================================================
# 7. SELF TEST
#    Run:  venv\Scripts\python.exe classifier.py
#    Reads the newest lead from the real sheet and classifies it.
#    Nothing is written back to the sheet in this test.
# ==========================================================

if __name__ == "__main__":
    import sheets

    print("=" * 70)
    print("  PART 1 - BUDGET READER (no AI, just Python)")
    print("=" * 70)

    budget_samples = [
        "$1500",
        "1k",
        "$1,000 - $2,500",
        "$1000 - $2, 500",
        "Less than $500",
        "not sure",
        "",
    ]
    for sample in budget_samples:
        result = parse_budget(sample)
        if result is None:
            shown = "None  -> treated as Warm"
        else:
            shown = "$" + str(result)
        print("  " + ("'" + sample + "'").ljust(22) + " -> " + shown)

    print()
    print("=" * 70)
    print("  PART 2 - CLASSIFY THE NEWEST LEAD IN YOUR SHEET")
    print("=" * 70)

    lead = sheets.get_latest_lead()
    if lead is None:
        print("  No lead found in the sheet. Submit the Google Form once.")
        raise SystemExit(1)

    print("  Row " + str(lead["row_number"]) + ": " + lead["full_name"]
          + " / " + lead["company_name"])
    print("  Budget answer : " + lead["budget"])
    print("  Start time    : " + lead["start_time"])
    print("  Problem       : " + lead["problem"])
    print()
    print("  Model         : " + config.GROQ_MODEL)
    print("  Asking Groq...")
    print()

    start_time = time.time()
    result = classify(lead)
    seconds = round(time.time() - start_time, 1)

    print("-" * 70)
    print("  RESULT  (took " + str(seconds) + " seconds)")
    print("-" * 70)
    for key in result:
        print("  " + key)
        print("      " + result[key])
        print()

    print("=" * 70)
    expected_keys = ["ai_summary", "lead_temperature", "qualification",
                     "reason", "recommended_action"]
    missing = [k for k in expected_keys if k not in result or result[k] == ""]

    if len(missing) == 0:
        print("  RESULT: STEP 7 PASSED - all 5 AI fields were produced")
    else:
        print("  RESULT: these fields came back empty -> " + str(missing))
    print("=" * 70)
