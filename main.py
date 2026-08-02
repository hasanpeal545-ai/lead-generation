"""
main.py
=======
The front door. Start the whole system with:

    venv\\Scripts\\python.exe main.py

Then open http://127.0.0.1:8000/health in a browser.

This file contains NO business logic. All it does is:
  1. create the FastAPI app
  2. add the three endpoints from webhook.py
  3. create the SQLite tables if they are missing
  4. start APScheduler and reload any follow-ups that were pending
  5. stop the scheduler cleanly when you press Ctrl+C

Everything else lives in its own file, so you can swap any part out
later without touching this one.
"""

from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.responses import RedirectResponse

import config
import database
import scheduler
import webhook


# How the server listens.
# 127.0.0.1 means "this computer only" - Ngrok is what makes it
# reachable from the internet.
HOST = "127.0.0.1"
PORT = 8000


@asynccontextmanager
async def lifespan(app):
    """Runs once when the server starts, and once when it stops.

    Everything before `yield` happens at startup.
    Everything after `yield` happens at shutdown.
    """
    # ---------- startup ----------
    print()
    print("=" * 66)
    print("  LEAD AUTOMATION SYSTEM")
    print("=" * 66)

    database.setup_database()
    print("  Database ready      : " + config.DATABASE_PATH)

    restored = scheduler.start()
    print("  Scheduler running   : " + config.TIMEZONE)
    print("  Follow-ups reloaded : " + str(restored))

    # Backup check, in case the Google Apps Script does not fire
    polling = scheduler.start_polling(webhook.check_for_new_leads)
    if polling:
        print("  Backup sheet check  : every "
              + str(config.POLL_SECONDS) + " seconds")
    else:
        print("  Backup sheet check  : off")

    print("  LLM model           : " + config.GROQ_MODEL)
    print("  Sheet tab           : " + config.SHEET_TAB_NAME)
    print("  Sending email as    : " + config.GMAIL_ADDRESS)

    missing = config.get_missing_keys()
    if len(missing) > 0:
        print("  WARNING - empty in .env: " + ", ".join(missing))

    print("-" * 66)
    print("  Open in your browser: http://" + HOST + ":" + str(PORT) + "/health")
    print("-" * 66)
    print()

    yield

    # ---------- shutdown ----------
    scheduler.shutdown()
    print()
    print("  Scheduler stopped. Goodbye.")


app = FastAPI(
    title="Lead Qualification Automation",
    description="Google Form -> AI -> Slack approval -> Email -> HubSpot",
    version="1.0",
    lifespan=lifespan,
)

# The three doors: /health, /webhook/form, /slack/interactive
app.include_router(webhook.router)


@app.get("/", include_in_schema=False)
def home():
    """Opening the bare address just shows the status page."""
    return RedirectResponse("/health")


if __name__ == "__main__":
    uvicorn.run(app, host=HOST, port=PORT)
