"""One-off: publish the 'who we are' post with its image on both Facebook pages."""
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = "https://raw.githubusercontent.com/tslilbulgaria-creator/evtini-poleti-bg/main/media/"
PAGES = [
    ("flights", os.environ.get("FB_PAGE_ID", ""), os.environ.get("FB_PAGE_TOKEN", "")),
    ("deals", os.environ.get("FB_DEALS_PAGE_ID") or "1554966147694456", os.environ.get("FB_DEALS_PAGE_TOKEN", "")),
]
for name, pid, tok in PAGES:
    text = (ROOT / "media" / f"intro_{name}.txt").read_text(encoding="utf-8").strip()
    data = urllib.parse.urlencode({"url": RAW + f"intro_{name}.jpg", "message": text,
                                   "published": "true", "access_token": tok}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(f"https://graph.facebook.com/v21.0/{pid}/photos", data=data),
                                    timeout=60) as r:
            print(name, "OK", json.loads(r.read().decode()))
    except urllib.error.HTTPError as e:
        print(name, "FAILED", e.code, e.read().decode(errors="replace")[:300])
