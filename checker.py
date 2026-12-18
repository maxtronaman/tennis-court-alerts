#!/usr/bin/env python3
"""
Tennis Centre court-availability checker (Langley + Surrey).
Alerts when a 10 am - 11 pm court slot newly opens within the 7-day booking
window. Settings come from environment variables; see README.md.
MODE: "check" (default), "test" (send a test alert), "dryrun" (list open slots).
"""

import json
import os
import random
import sys
import time
from datetime import datetime, timedelta

from tc_common import (LOCATIONS, TZ, fmt_minutes, log, looks_like_calendar,
                       parse_calendar, parse_minutes)
from tc_notify import build_message, notify
from tc_site import Site

STATE_FILE = os.environ.get("STATE_FILE", "state.json")


# ------------------------------------------------------------------ state --

def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"days": {}, "last_error_alert": 0}


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)


# ------------------------------------------------------------------- core --

def in_window(mins):
    earliest = parse_minutes(os.environ.get("EARLIEST", "10:00"))
    latest = parse_minutes(os.environ.get("LATEST_START", "22:30"))
    return earliest <= mins <= latest


def check_once(site, state, mode="check"):
    now = datetime.now(TZ)
    today = now.date()
    last_day = today + timedelta(days=7)
    alert_new_day = os.environ.get("ALERT_NEW_DAY", "false").lower() == "true"
    first_run = not state.get("days")
    new_by_key = {}
    current = {}
    problems = []
    calendars_ok = 0

    for loc, (name, cats) in LOCATIONS.items():
        try:
            cfg, dates = site.booking_page(loc)
        except Exception as e:
            problems.append(f"{name}: {e}")
            continue
        if not dates:
            dates = [today + timedelta(days=i) for i in range(8)]
        for cat in cats:
            for d in dates:
                if d < today or d > last_day:
                    continue  # outside the 7-day booking window
                key = f"{loc}|{cat}|{d.isoformat()}"
                try:
                    html = site.calendar(cfg, d, cat)
                except PermissionError:
                    raise
                except Exception as e:
                    problems.append(f"{name} {cat} {d}: {e}")
                    continue
                if not looks_like_calendar(html):
                    if cat == "hard-courts":
                        problems.append(f"{name} {d}: empty/odd calendar")
                    continue
                calendars_ok += 1
                open_now = []
                for s in parse_calendar(html):
                    m = s["minutes"]
                    if not in_window(m):
                        continue
                    if d == today and m <= now.hour * 60 + now.minute:
                        continue  # already started
                    open_now.append([s["court_label"], m])
                current[key] = sorted(open_now, key=lambda x: (x[1], x[0]))

                if mode == "dryrun":
                    continue
                seen_before = key in state["days"]
                prev = {(c, m) for c, m in state["days"].get(key, [])}
                fresh = [(c, m) for c, m in open_now if (c, m) not in prev]
                if fresh and (seen_before or (alert_new_day and not first_run)):
                    new_by_key.setdefault((loc, d), []).extend(fresh)
                time.sleep(random.uniform(0.4, 1.2))  # be gentle with the site

    if mode == "dryrun":
        for key, slots in sorted(current.items()):
            log(f"{key}: {len(slots)} open in window",
                ", ".join(f"{c} {fmt_minutes(m)}" for c, m in slots[:12]))
        if problems:
            log("problems:", problems)
        return

    if calendars_ok == 0:
        raise RuntimeError("no calendars could be read: " + "; ".join(problems[:5]))

    # Keep state only for days we read this time (old days drop off).
    for key in list(state["days"]):
        if key.split("|")[2] < today.isoformat():
            del state["days"][key]
    state["days"].update(current)

    if problems:
        log("some calendars had problems:", problems)
    if new_by_key:
        msg = build_message(new_by_key)
        log("NEW SLOTS:\n" + msg)
        notify(msg)
    else:
        log(f"checked {calendars_ok} calendars, nothing new"
            + (" (first run: remembering current slots)" if first_run else ""))


def main():
    mode = os.environ.get("MODE", "check").strip().lower() or "check"
    if mode == "test":
        n = notify("🎾 Test from your tennis court checker. "
                   "If you got this, alerts will reach you.")
        sys.exit(0 if n else 1)

    user, pw = os.environ.get("TC_USERNAME"), os.environ.get("TC_PASSWORD")
    if not user or not pw:
        sys.exit("TC_USERNAME and TC_PASSWORD must be set")

    state = load_state()
    site = Site(user, pw)
    run_for = int(os.environ.get("RUN_SECONDS", "270"))
    every = int(os.environ.get("CHECK_EVERY", "90"))
    start = time.time()
    failed = False

    try:
        site.login()
        while True:
            try:
                check_once(site, state, mode)
            except PermissionError:
                log("session expired, signing in again")
                site.login()
                check_once(site, state, mode)
            if mode == "dryrun":
                break
            save_state(state)
            if time.time() - start + every > run_for:
                break
            time.sleep(every + random.uniform(-10, 10))
    except Exception as e:
        failed = True
        log(f"ERROR: {e}")
        # Tell people the checker is broken, at most once every 12 hours.
        if mode == "check" and time.time() - state.get("last_error_alert", 0) > 12 * 3600:
            notify(f"⚠️ Tennis court checker hit a problem and may not be "
                   f"working: {str(e)[:200]}")
            state["last_error_alert"] = time.time()
    finally:
        if mode == "check":
            save_state(state)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
