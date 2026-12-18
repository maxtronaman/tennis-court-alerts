#!/usr/bin/env python3
"""
Long-running loop for the court checker (used by the GitHub workflow).

Checks every CHECK_EVERY seconds for RUN_SECONDS, then exits so the workflow
can start the next run. Between QUIET_FROM and QUIET_TO (Vancouver time) it
does nothing: no logins, no requests. Saves state.json to the repo now and
then so nothing is lost if a run is cut short.
"""
import os
import random
import subprocess
import sys
import time
from datetime import datetime

import checker
from checker import check_once, load_state, save_state, STATE_FILE
from tc_common import TZ, log
from tc_notify import notify
from tc_site import Site

QUIET_FROM = int(os.environ.get("QUIET_FROM", "0"))
QUIET_TO = int(os.environ.get("QUIET_TO", "6"))


def quiet_now():
    h = datetime.now(TZ).hour
    if QUIET_FROM <= QUIET_TO:
        return QUIET_FROM <= h < QUIET_TO
    return h >= QUIET_FROM or h < QUIET_TO


def commit_state():
    """Push state.json to the repo (only works inside GitHub Actions)."""
    if not os.environ.get("GITHUB_ACTIONS"):
        return
    try:
        subprocess.run(["git", "add", STATE_FILE], check=True)
        if subprocess.run(["git", "diff", "--cached", "--quiet"]).returncode == 0:
            return
        subprocess.run(["git", "commit", "-q", "-m", "update court state"], check=True)
        subprocess.run(["git", "pull", "--rebase", "-q"], check=True)
        subprocess.run(["git", "push", "-q"], check=True)
        log("state saved to repo")
    except Exception as e:
        log(f"could not save state to repo: {e}")


def main():
    mode = os.environ.get("MODE", "check").strip().lower() or "check"
    if mode != "check":
        return checker.main()

    user, pw = os.environ.get("TC_USERNAME"), os.environ.get("TC_PASSWORD")
    if not user or not pw:
        sys.exit("TC_USERNAME and TC_PASSWORD must be set")

    run_for = int(os.environ.get("RUN_SECONDS", "19800"))
    every = int(os.environ.get("CHECK_EVERY", "90"))
    commit_every = int(os.environ.get("COMMIT_EVERY", "1800"))
    start = time.time()
    last_commit = start
    state = load_state()
    site = None
    failed = False

    def left():
        return run_for - (time.time() - start)

    try:
        while left() > 0:
            if quiet_now():
                if site is not None:
                    log(f"quiet hours ({QUIET_FROM}:00-{QUIET_TO}:00), pausing")
                    site = None
                time.sleep(max(1, min(600, left())))
                continue
            if site is None:
                site = Site(user, pw)
                site.login()
            try:
                check_once(site, state, "check")
            except PermissionError:
                log("session expired, signing in again")
                site.login()
                check_once(site, state, "check")
            save_state(state)
            if time.time() - last_commit > commit_every:
                commit_state()
                last_commit = time.time()
            if left() < every:
                break
            time.sleep(every + random.uniform(-10, 10))
    except Exception as e:
        failed = True
        log(f"ERROR: {e}")
        if time.time() - state.get("last_error_alert", 0) > 12 * 3600:
            notify(f"⚠️ Tennis court checker hit a problem and may not be "
                   f"working: {str(e)[:200]}")
            state["last_error_alert"] = time.time()
    finally:
        save_state(state)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
