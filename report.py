"""Weekly summary sent privately to the owner on Telegram.

Covers the last 7 days: posts per channel, channel/page followers (with change vs. last week),
Travelpayouts balance and, when the statistics API answers, clicks and bookings.
Usage: python report.py            -> send report
       python report.py --print    -> print only (no Telegram)
       python report.py --debug    -> print raw Travelpayouts statistics fields
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
STATE = ROOT / "state"
TZ = ZoneInfo("Europe/Sofia")

TP_TOKEN = os.environ.get("TP_TOKEN", "")
TG_BOT_TOKEN = os.environ.get("TG_BOT_TOKEN", "")
REPORT_CHAT_ID = os.environ.get("REPORT_CHAT_ID", "")
FLIGHTS_CHANNEL = os.environ.get("TG_CHANNEL", "@evtini_poleti_bg")
DEALS_CHANNEL = os.environ.get("TG_DEALS_CHANNEL") or "@evtini_oferti_bg"
FB_PAGES = [
    ("Евтини Полети БГ", os.environ.get("FB_PAGE_ID", ""), os.environ.get("FB_PAGE_TOKEN", "")),
    ("Евтини Оферти БГ", os.environ.get("FB_DEALS_PAGE_ID") or "1554966147694456",
     os.environ.get("FB_DEALS_PAGE_TOKEN", "")),
]


def http(url, data=None, headers=None, timeout=30):
    body = None
    if data is not None:
        body = json.dumps(data).encode() if isinstance(data, dict) and headers and \
            headers.get("Content-Type") == "application/json" else urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def load(name, default):
    p = STATE / name
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def tg_members(chat):
    try:
        r = http(f"https://api.telegram.org/bot{TG_BOT_TOKEN}/getChatMemberCount?chat_id={urllib.parse.quote(chat)}")
        return r.get("result")
    except Exception:
        return None


def fb_followers(page_id, token):
    if not (page_id and token):
        return None
    try:
        r = http(f"https://graph.facebook.com/v21.0/{page_id}?fields=followers_count,fan_count&access_token={token}")
        return r.get("followers_count") or r.get("fan_count")
    except Exception:
        return None


def tp_balance():
    try:
        r = http("https://api.travelpayouts.com/finance/v2/get_user_balance", headers={"X-Access-Token": TP_TOKEN})
        return float(r["balance"]["eur"])
    except Exception:
        return None


def tp_stats(start, end, raw=False):
    """Count clicks (redirects) / bookings / profit from raw rows. None if the API refuses."""
    try:
        q = {
            "fields": ["type", "state", "paid_profit_eur", "processing_profit_eur"],
            "filters": [{"field": "date", "op": "ge", "value": start},
                        {"field": "date", "op": "le", "value": end},
                        {"field": "type", "op": "in", "value": ["redirect", "action"]}],
            "limit": 5000,
        }
        r = http("https://api.travelpayouts.com/statistics/v1/execute_query", data=q,
                 headers={"X-Access-Token": TP_TOKEN, "Content-Type": "application/json"})
        if raw:
            print(str(r)[:1500])
        rows = r.get("results") or r.get("data") or r.get("rows") or []
        tot = Counter()
        for row in rows:
            if row.get("type") == "redirect":
                tot["clicks"] += 1
            elif row.get("type") == "action" and row.get("state") != "cancelled":
                tot["bookings"] += 1
                for k in ("paid_profit_eur", "processing_profit_eur"):
                    try:
                        tot["profit"] += float(row.get(k) or 0)
                    except (TypeError, ValueError):
                        pass
        return tot
    except Exception as e:
        print("tp stats failed:", e)
        return None


def delta(now, before):
    if now is None:
        return "—"
    if before is None:
        return f"{now}"
    d = now - before
    return f"{now} ({'+' if d >= 0 else ''}{d})"


def build():
    now = datetime.now(TZ)
    since = now - timedelta(days=7)
    log = [i for i in load("post_log.json", []) if datetime.fromisoformat(i["t"]) >= since]
    flights = [i for i in log if i["kind"] == "flight"]
    deals = [i for i in log if i["kind"] == "deal"]
    prev = load("report_last.json", {})

    cur = {
        "tg_flights": tg_members(FLIGHTS_CHANNEL),
        "tg_deals": tg_members(DEALS_CHANNEL),
        "fb": {name: fb_followers(pid, tok) for name, pid, tok in FB_PAGES},
        "tp_balance": tp_balance(),
    }

    lines = [f"📊 סיכום שבועי · {since:%d.%m}–{now:%d.%m}", ""]
    lines.append("✈️ ערוץ הטיסות")
    lines.append(f"• פוסטים השבוע: {len(flights)}")
    if flights:
        cheapest = min(flights, key=lambda i: i["price"] or 9999)
        top = Counter(i["text"].split("⇄")[-1].strip() for i in flights).most_common(3)
        lines.append(f"• הכי זול: {cheapest['text']} – {cheapest['price']}€")
        lines.append("• יעדים בולטים: " + ", ".join(t for t, _ in top))
    lines.append(f"• מנויים בטלגרם: {delta(cur['tg_flights'], prev.get('tg_flights'))}")
    lines.append("")
    lines.append("🛍 ערוץ המוצרים")
    lines.append(f"• פוסטים השבוע: {len(deals)}")
    if deals:
        shops = Counter(i["text"] for i in deals).most_common(4)
        lines.append("• חנויות: " + ", ".join(f"{s} ({n})" for s, n in shops))
    lines.append(f"• מנויים בטלגרם: {delta(cur['tg_deals'], prev.get('tg_deals'))}")
    lines.append("")
    lines.append("👍 פייסבוק (עוקבים)")
    for name, _, _ in FB_PAGES:
        lines.append(f"• {name}: {delta(cur['fb'].get(name), prev.get('fb', {}).get(name))}")
    lines.append("")
    lines.append("💰 Travelpayouts")
    bal = cur["tp_balance"]
    if bal is not None:
        pb = prev.get("tp_balance")
        ch = f" ({'+' if bal - pb >= 0 else ''}{bal - pb:.2f}€ השבוע)" if pb is not None else ""
        lines.append(f"• יתרה: {bal:.2f}€{ch}")
    stats = tp_stats(since.date().isoformat(), now.date().isoformat())
    if stats is not None:
        lines.append(f"• הקלקות על טיסות: {stats['clicks']}")
        lines.append(f"• הזמנות: {stats['bookings']}")
        lines.append(f"• עמלות השבוע: {stats['profit']:.2f}€")
    lines.append("")
    lines.append("עמלות Profitshare: profitshare.bg ← Reports")
    return "\n".join(lines), cur


def find_owner_chat():
    """Private chat of whoever pressed Start on the bot; remembered in state/report_chat.json."""
    saved = load("report_chat.json", {}).get("id")
    url = (f"https://api.telegram.org/bot{TG_BOT_TOKEN}/getUpdates?allowed_updates="
           + urllib.parse.quote(json.dumps(["message", "my_chat_member", "channel_post"])))
    try:
        for u in http(url).get("result", []):
            chat = (u.get("message") or {}).get("chat") or {}
            if chat.get("type") == "private":
                saved = chat["id"]
    except Exception as e:
        print("getUpdates failed:", e)
    if saved:
        (STATE / "report_chat.json").write_text(json.dumps({"id": saved}), encoding="utf-8")
    return saved


def main():
    if "--chat" in sys.argv:
        print("owner chat:", find_owner_chat())
        return
    if "--debug" in sys.argv:
        now = datetime.now(TZ)
        print(tp_stats((now - timedelta(days=7)).date().isoformat(), now.date().isoformat(), raw=True))
        print(build()[0])
        return
    text, cur = build()
    print(text)
    if "--print" in sys.argv:
        return
    chat_id = REPORT_CHAT_ID or find_owner_chat()
    if not chat_id:
        sys.exit("No private chat yet - press Start on the bot")
    http(f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
         data={"chat_id": chat_id, "text": text, "disable_web_page_preview": "true"})
    (STATE / "report_last.json").write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
