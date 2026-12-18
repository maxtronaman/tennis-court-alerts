"""Shared settings and calendar parsing for the court checker."""
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

TZ = ZoneInfo("America/Vancouver")
BASE = "https://thetenniscentre.ca"
LOCATIONS = {
    # location slug: (display name, [court categories])
    "langley": ("Langley", ["hard-courts"]),
    "surrey": ("Surrey", ["hard-courts", "2nd-bubble-har-courts"]),
}
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def log(*a):
    print(datetime.now(TZ).strftime("%H:%M:%S"), *a, flush=True)


# ---------------------------------------------------------------- parsing --

def parse_minutes(text):
    """'1930', '19:30', '7:30 pm', '7:30pm' -> minutes after midnight."""
    s = str(text).strip().lower().replace(".", "")
    m = re.match(r"^(\d{1,2}):?(\d{2})(?::\d{2})?\s*(am|pm)?$", s)
    if not m:
        raise ValueError(f"unrecognised time {text!r}")
    h, mi, ap = int(m.group(1)), int(m.group(2)), m.group(3)
    if ap == "pm" and h != 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    return h * 60 + mi


def parse_date(text):
    s = str(text).strip()
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"unrecognised date {text!r}")


def fmt_minutes(mins):
    h, m = divmod(mins, 60)
    ap = "am" if h < 12 or h == 24 else "pm"
    h12 = h % 12 or 12
    return f"{h12}:{m:02d} {ap}"


def parse_calendar(html):
    """Return list of open slots: dicts with court, court_label, minutes."""
    soup = BeautifulSoup(html, "html.parser")
    slots = []
    for b in soup.select(".book_button"):
        t = b.get("data-time") or b.get("data-time_str")
        court = b.get("data-court")
        if not t or not court:
            continue
        try:
            mins = parse_minutes(t)
        except ValueError:
            mins = parse_minutes(b.get("data-time_str", ""))
        slots.append({
            "court": str(court),
            "court_label": (b.get("data-court_str") or f"Court {court}").strip(),
            "minutes": mins,
            "date_attr": b.get("data-date"),
        })
    return slots


def looks_like_calendar(html):
    """Sanity check so a site change or logout doesn't go unnoticed."""
    if html is None:
        return False
    h = html.strip()
    if h in ("", "0", "-1"):
        return False
    low = h.lower()
    return ("book_button" in low or "booked" in low or "court" in low)
