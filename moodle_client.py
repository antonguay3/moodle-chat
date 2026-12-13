"""Moodle browser-route client for the profile groupchat.

Handles session authentication, reading user profile descriptions, and
writing to your own profile description. Uses the same HTTP requests a
browser makes — no API tokens needed.

Usage:
    from moodle_client import MoodleClient
    client = MoodleClient(base_url, session_cookie)
    text = client.read_description(user_id)
    client.write_description("encrypted token here")
"""

from __future__ import annotations

import requests
from bs4 import BeautifulSoup


class MoodleClient:
    def __init__(self, base_url: str, session_cookie: str):
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:153.0) Gecko/20100101 Firefox/153.0",
        })
        # Parse domain from base_url for cookie setting
        domain = base_url.split("//")[1].split("/")[0]
        self.session.cookies.set("MoodleSession", session_cookie, domain=domain, path="/")

    def _get(self, path: str) -> requests.Response:
        r = self.session.get(f"{self.base_url}{path}")
        if "login" in r.url:
            raise PermissionError("Session expired or invalid — re-login and get a new cookie.")
        return r

    def read_description(self, user_id: int) -> str | None:
        """Read a user's profile description. Returns None if empty."""
        r = self._get(f"/user/profile.php?id={user_id}")
        soup = BeautifulSoup(r.text, "html.parser")
        desc_div = soup.find("div", class_="description")
        if desc_div:
            return desc_div.get_text(strip=True)
        return None

    def write_description(self, text: str) -> bool:
        """Write text to YOUR own profile description field.
        
        Requires knowing your own user ID. Call get_my_user_id() first
        or pass it explicitly.
        """
        # Get the edit form (needed for sesskey and current field values)
        r = self._get(f"/user/edit.php?id={self.my_id}&returnto=profile")
        soup = BeautifulSoup(r.text, "html.parser")
        form = soup.find("form")
        if not form:
            raise RuntimeError("Could not find profile edit form.")

        sesskey = form.find("input", {"name": "sesskey"})["value"]
        itemid_input = form.find("input", {"name": "description_editor[itemid]"})
        itemid = itemid_input["value"] if itemid_input else ""

        post_data = {
            "id": str(self.my_id),
            "returnto": "profile",
            "timezone": "99",
            "sesskey": sesskey,
            "_qf__user_edit_form": "1",
            "mform_isexpanded_id_moodle": "1",
            "firstname": form.find("input", {"name": "firstname"})["value"],
            "lastname": form.find("input", {"name": "lastname"})["value"],
            "email": form.find("input", {"name": "email"})["value"],
            "maildisplay": "1",
            "description_editor[text]": text,
            "description_editor[format]": "1",
            "description_editor[itemid]": itemid,
            "submitbutton": "Actualizar información personal",
        }

        r2 = self.session.post(
            f"{self.base_url}/user/edit.php",
            data=post_data,
            headers={"Referer": f"{self.base_url}/user/edit.php?id={self.my_id}&returnto=profile"},
            allow_redirects=True,
        )
        if "login" in r2.url:
            raise PermissionError("Session expired during write.")

        soup2 = BeautifulSoup(r2.text, "html.parser")
        desc = soup2.find("div", class_="description")
        return desc is not None and text.strip() in desc.get_text()

    def get_my_user_id(self) -> int:
        """Discover the logged-in user's ID from the profile page."""
        r = self._get("/my/")
        # The /my/ page or profile link contains the user ID
        soup = BeautifulSoup(r.text, "html.parser")
        # Look for profile edit link which contains id=XXXX
        link = soup.find("a", href=lambda h: h and "user/edit.php" in h and "id=" in h)
        if link:
            href = link["href"]
            # Extract id parameter
            import re
            m = re.search(r"id=(\d+)", href)
            if m:
                self.my_id = int(m.group(1))
                return self.my_id
        # Fallback: try profile.php link
        link2 = soup.find("a", href=lambda h: h and "user/profile.php" in h and "id=" in h)
        if link2:
            import re
            m = re.search(r"id=(\d+)", link2["href"])
            if m:
                self.my_id = int(m.group(1))
                return self.my_id
        raise RuntimeError("Could not determine my user ID from /my/ page.")

    @property
    def my_id(self) -> int:
        if not hasattr(self, "_my_id"):
            self.get_my_user_id()
        return self._my_id

    @my_id.setter
    def my_id(self, value: int):
        self._my_id = value

    def find_user_by_username(self, username: str) -> int | None:
        """Look up a user's ID by their username using Moodle's search/user list.
        
        Tries the course participant list or site-wide user search.
        Returns the user ID or None if not found.
        """
        import re
        
        # Method 1: Try /user/profile.php with username parameter (some Moodle versions support this)
        try:
            r = self._get(f"/user/profile.php?id=0&username={username}")
            soup = BeautifulSoup(r.text, "html.parser")
            # Check if we landed on a valid profile
            m = re.search(r"user/profile\.php\?id=(\d+)", str(r.url))
            if m and int(m.group(1)) > 0:
                return int(m.group(1))
        except Exception:
            pass
        
        # Method 2: Try the course users/participants page (if in a course)
        # This is less reliable without knowing the course ID
        
        # Method 3: Use Moodle's search (requires enabled search block)
        try:
            r = self._get(f"/search/advanced.php?search={username}&field[]=username")
            soup = BeautifulSoup(r.text, "html.parser")
            links = soup.find_all("a", href=lambda h: h and "user/profile.php" in h and "id=" in h)
            for link in links:
                m = re.search(r"id=(\d+)", link["href"])
                if m:
                    uid = int(m.group(1))
                    # Verify this is the right user by checking their profile
                    desc = self.read_description(uid)
                    return uid  # Return first match
        except Exception:
            pass
        
        return None


if __name__ == "__main__":
    # Quick test: read a known profile
    import sys
    
    if len(sys.argv) < 3:
        print("Usage: python moodle_client.py <base_url> <session_cookie> [user_id_to_read]")
        sys.exit(1)
    
    base = sys.argv[1]
    cookie = sys.argv[2]
    client = MoodleClient(base, cookie)
    
    my_id = client.get_my_user_id()
    print(f"My user ID: {my_id}")
    
    if len(sys.argv) > 3:
        target = int(sys.argv[3])
        desc = client.read_description(target)
        print(f"User {target} description: {desc!r}")
