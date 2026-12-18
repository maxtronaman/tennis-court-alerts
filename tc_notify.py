"""Sending alerts (Telegram, ntfy, WhatsApp via CallMeBot) and formatting them."""
import os
import re
import time
from urllib.parse import quote

import requests

from tc_common import BASE, LOCATIONS, fmt_minutes, log


# ------------------------------------------------------------- notifying --

def recipients():
    out = []
    for part in os.environ.get("WHATSAPP_RECIPIENTS", "").split(","):
        part = part.strip()
        if not part:
            continue
        phone, _, key = part.rpartition(":")
        if phone and key:
            out.append((phone.strip(), key.strip()))
    return out


def notify(text):
    sent = 0
    for phone, key in recipients():
        try:
            url = ("https://api.callmebot.com/whatsapp.php?phone="
                   f"{quote(phone)}&apikey={quote(key)}&text={quote(text)}")
            r = requests.get(url, timeout=40)
            ok = r.ok and "error" not in r.text.lower()[:300]
            log(f"WhatsApp to ...{phone[-4:]}: {'sent' if ok else 'FAILED'}")
            sent += ok
        except Exception as e:  # keep going for other recipients
            log(f"WhatsApp to ...{phone[-4:]} failed: {e}")
        time.sleep(3)  # CallMeBot asks for gentle use
    tg_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chats = [c.strip() for c in os.environ.get("TELEGRAM_CHAT_ID", "").split(",")
                if c.strip()]
    for chat in tg_chats:
        try:
            r = requests.post(f"https://api.telegram.org/bot{tg_token}/sendMessage",
                              data={"chat_id": chat, "text": text,
                                    "disable_web_page_preview": "true"},
                              timeout=20)
            ok = r.ok and r.json().get("ok")
            log(f"Telegram to chat ...{chat[-4:]}: {'sent' if ok else 'FAILED ' + r.text[:150]}")
            sent += bool(ok)
        except Exception as e:
            log(f"Telegram failed: {e}")
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if topic:
        try:
            requests.post(f"https://ntfy.sh/{topic}", data=text.encode(),
                          headers={"Title": "Tennis court open",
                                   "Priority": "high"}, timeout=20)
            sent += 1
        except Exception as e:
            log(f"ntfy failed: {e}")
    if not sent:
        log("WARNING: no notification channel succeeded")
    return sent


def group_ranges(slots):
    """[(court_label, minutes)] -> {court_label: [(start, end)]} (30-min slots)."""
    by_court = {}
    for label, mins in slots:
        by_court.setdefault(label, []).append(mins)
    out = {}
    for label, times in by_court.items():
        times.sort()
        ranges = []
        for t in times:
            if ranges and t == ranges[-1][1]:
                ranges[-1][1] = t + 30
            else:
                ranges.append([t, t + 30])
        out[label] = ranges
    return out


def court_sort_key(label):
    m = re.search(r"\d+", label)
    return (int(m.group()) if m else 999, label)


def build_message(new_by_key):
    """new_by_key: {(loc, date): [(court_label, minutes)]} -> message text."""
    lines = ["🎾 Court just opened up!"]
    for (loc, date) in sorted(new_by_key, key=lambda k: (k[1], k[0])):
        name = LOCATIONS[loc][0]
        lines.append("")
        lines.append(f"📍 {name} - {date.strftime('%a %b %-d')}")
        groups = group_ranges(new_by_key[(loc, date)])
        for label in sorted(groups, key=court_sort_key):
            spans = ", ".join(f"{fmt_minutes(a)}-{fmt_minutes(b)}"
                              for a, b in groups[label])
            lines.append(f"• {label.title()}: {spans}")
        lines.append(f"Book: {BASE}/{loc}/book-court/")
    return "\n".join(lines)
