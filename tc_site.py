"""Signing in to thetenniscentre.ca and reading the court calendars."""
import json
import re
import time

import requests
from bs4 import BeautifulSoup

from tc_common import BASE, UA, log, parse_date


# ------------------------------------------------------------------- site --

class Site:
    def __init__(self, username, password):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA
        self.username, self.password = username, password

    def login(self):
        url = f"{BASE}/langley/my-account/"
        r = self.s.get(url, timeout=30)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        form = None
        for f in soup.find_all("form"):
            if f.find("input", {"name": "password"}):
                form = f
                break
        if form is None:
            if "customer-logout" in r.text:
                return  # already signed in
            raise RuntimeError("login form not found on my-account page")
        data = {i.get("name"): i.get("value", "")
                for i in form.find_all("input") if i.get("name")}
        data.update({"username": self.username, "password": self.password,
                     "rememberme": "forever", "login": "Log in"})
        action = form.get("action") or url
        r = self.s.post(action, data=data, timeout=30,
                        headers={"Referer": url})
        r.raise_for_status()
        if "customer-logout" not in r.text and "woocommerce-error" in r.text:
            raise RuntimeError("login refused: check TC_USERNAME/TC_PASSWORD")
        if "customer-logout" not in r.text:
            # Some themes don't print a logout link; confirm on account page.
            chk = self.s.get(url, timeout=30).text
            if 'name="password"' in chk and "customer-logout" not in chk:
                raise RuntimeError("login did not stick")
        log("signed in")

    def booking_page(self, loc, retry=True):
        r = self.s.get(f"{BASE}/{loc}/book-court/", timeout=30)
        r.raise_for_status()
        m = re.search(r"CourtBooking\s*=\s*(\{.*?\})\s*;", r.text, re.S)
        if not m and retry:
            # Usually the site's sign-in expired (after ~2 hours): sign in again.
            log(f"{loc}: booking page looks signed out, signing in again")
            self.login()
            return self.booking_page(loc, retry=False)
        if not m:
            raise RuntimeError(f"{loc}: booking settings not found on page")
        cfg = json.loads(m.group(1))
        soup = BeautifulSoup(r.text, "html.parser")
        dates = []
        for a in soup.select(".toggle_date[data-date]"):
            try:
                dates.append(parse_date(a["data-date"]))
            except ValueError:
                pass
        return cfg, sorted(set(dates))

    def calendar(self, cfg, date, cat):
        url = cfg.get("adminUrl") or f"{BASE}/langley/wp-admin/admin-ajax.php"
        r = self.s.get(url, timeout=30, params={
            "action": "tc_get_calendar",
            "date": date.strftime("%Y%m%d"),
            "the_cat": cat,
            "nonce": cfg.get("nonce", ""),
            "_": int(time.time() * 1000),
        })
        if r.status_code == 401:
            raise PermissionError("calendar says login required")
        r.raise_for_status()
        return r.text
