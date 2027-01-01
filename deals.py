"""Product-deals bot (Bulgarian): reads a Profitshare product feed of discounted products,
picks the biggest real discounts and posts them to a separate Telegram channel.
Once a day it also posts a short teaser with a link to that channel in the flights channel.

Secrets (env): PS_FEED_URL, TG_BOT_TOKEN, TG_DEALS_CHANNEL, TG_CHANNEL (flights channel).
Run:  python deals.py           normal run
      python deals.py --debug   print the feed's columns and a few parsed rows, post nothing
"""
import csv
import html
import io
import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import trends

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state"
POSTED_FILE = STATE / "deals_posted.json"
DAY_FILE = STATE / "deals_day.json"
TZ = ZoneInfo("Europe/Sofia")

FEED_URLS = [u for k in ("PS_FEED_URL", "PS_FEED_URL_2", "PS_FEED_URL_3", "PS_FEED_URL_4", "PS_FEED_URL_5")
             for u in os.environ.get(k, "").split() if u.startswith("http")]
# deals_bot_4 (hygea / rumi / nubi) - product data only, safe to keep in code
FEED_URLS.append("https://profitshare.bg/affiliate-feed/export/?hash=cd3e48b4bce1f295bd8ed1eb90eb0d85")
FEED_URLS = list(dict.fromkeys(FEED_URLS))  # drop duplicates
TG_BOT_TOKEN = os.environ.get("TG_BOT_TOKEN", "")
DEALS_CHANNEL = os.environ.get("TG_DEALS_CHANNEL") or "@evtini_oferti_bg"
FLIGHTS_CHANNEL = os.environ.get("TG_CHANNEL", "")
DRY_RUN = bool(os.environ.get("DRY_RUN"))
FB_PAGE_ID = os.environ.get("FB_DEALS_PAGE_ID") or "1554966147694456"
FB_PAGE_TOKEN = os.environ.get("FB_DEALS_PAGE_TOKEN", "")
# Telegram groups to share deals into: any group the bot is added to is picked up automatically,
# plus ids/@usernames listed in TG_SHARE_CHATS (space separated).
SHARE_FILE = STATE / "share_chats.json"
SHARE_ENV = [c for c in os.environ.get("TG_SHARE_CHATS", "").split() if c]
SHARE_PER_DAY = 4         # per group, best deals only, so groups do not see it as spam
SHARE_MIN_DISCOUNT = 0.45

MIN_DISCOUNT = 0.40       # only real discounts: at least 40% off
MIN_PRICE = 10.0          # original price at least 10 EUR
MIN_SAVING = 8.0          # save at least 8 EUR
MAX_PER_RUN = 2           # runs every ~35 min inside one long job (see deals.yml)
MAX_PER_DAY = 12
HOUR_START, HOUR_END = 8, 22
TEASER_HOUR = 18          # daily teaser in the flights channel after this hour
REPOST_AFTER_DAYS = 30

# Column detection: feed headers may be English or Bulgarian, so match by keywords.
COLS = {
    "adv": ["advertiser", "рекламодател", "adv_name"],
    "category": ["category", "категория"],
    "brand": ["manufacturer", "производител", "brand"],
    "code": ["product code", "product_code", "код"],
    "name": ["product name", "product_name", "наименование", "name"],
    "link": ["link", "линк", "url"],
    "image": ["image", "снимка", "picture", "photo"],
    "price": ["price with vat", "цена с ддс", "price_vat"],
    "promo": ["discount", "намаление", "promo", "sale"],
    "currency": ["currency", "валута"],
    "free_ship": ["free shipping", "безплатна доставка", "free_shipping"],
}


def log(*a):
    print(datetime.now(TZ).strftime("%H:%M:%S"), *a, flush=True)



def log_post(kind, text, price, short=None):
    """Append to state/post_log.json (kept 60 days) - used by the weekly report."""
    path = STATE / "post_log.json"
    try:
        items = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    except Exception:
        items = []
    now = datetime.now(TZ)
    items.append({"t": now.isoformat(timespec="minutes"), "kind": kind, "text": text, "price": price, "short": short})
    cutoff = (now - timedelta(days=60)).isoformat()
    items = [i for i in items if i["t"] >= cutoff]
    path.write_text(json.dumps(items, ensure_ascii=False, indent=0), encoding="utf-8")

def load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save(path, obj):
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def fetch_feed(url):
    req = urllib.request.Request(url, headers={"User-Agent": "evtini-deals-bot/1.0"})
    with urllib.request.urlopen(req, timeout=120) as r:
        raw = r.read()
    for enc in ("utf-8-sig", "cp1251", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def map_columns(header):
    low = [h.strip().lower() for h in header]
    found = {}
    # price columns first: "price with discount, with VAT" must not be taken as the normal price
    for i, h in enumerate(low):
        is_price = "price" in h or "цена" in h
        is_promo = any(k in h for k in COLS["promo"])
        no_vat = "without" in h or "без" in h
        if is_price and is_promo and not no_vat and "promo" not in found:
            found["promo"] = i
        elif is_price and not is_promo and not no_vat and "price" not in found:
            found["price"] = i
    for key in ("adv", "category", "brand", "code", "name", "link", "image", "currency", "free_ship"):
        for i, h in enumerate(low):
            if i in found.values():
                continue
            if key == "link" and ("image" in h or "снимка" in h):
                continue
            if key == "name" and ("advertiser" in h or "рекламодател" in h or "description" in h or "описание" in h):
                continue
            if any(k in h for k in COLS[key]):
                found[key] = i
                break
    return found


def num(s):
    s = (s or "").strip().replace("\xa0", "").replace(" ", "")
    if not s:
        return None
    if "," in s and "." in s:
        s = s.replace(",", "") if s.rfind(".") > s.rfind(",") else s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def parse_feed(text):
    first = text.split("\n", 1)[0]
    delim = max(",;|\t", key=first.count)
    rows = list(csv.reader(io.StringIO(text), delimiter=delim, quotechar='"', doublequote=True))
    if not rows:
        return [], [], {}
    header, body = rows[0], rows[1:]
    cols = map_columns(header)
    products = []
    for r in body:
        if len(r) != len(header):
            continue  # malformed row
        def g(k):
            i = cols.get(k)
            return r[i].strip() if i is not None and i < len(r) else ""
        price, promo = num(g("price")), num(g("promo"))
        link, image = g("link"), g("image")
        link = "https:" + link if link.startswith("//") else link
        image = "https:" + image if image.startswith("//") else image
        if not price or not promo or promo >= price:
            continue
        products.append({
            "adv": g("adv").rstrip("/"), "category": g("category"), "brand": g("brand"), "code": g("code"),
            "name": g("name"), "link": link, "image": image, "currency": g("currency") or "EUR",
            "free_ship": g("free_ship").lower() in ("1", "yes", "да", "true"),
            "price": round(price, 2), "promo": round(promo, 2),
            "discount": round(1 - promo / price, 3),
        })
    return header, products, cols


def key_of(p):
    return f"{p['adv']}|{p['code'] or p['name']}"


def pick(products, posted, now):
    good = []
    for p in products:
        if not p["name"] or not p["link"].startswith("http"):
            continue
        if p["discount"] < MIN_DISCOUNT or p["price"] < MIN_PRICE or p["price"] - p["promo"] < MIN_SAVING:
            continue
        prev = posted.get(key_of(p))
        if prev and now - datetime.fromisoformat(prev["at"]) < timedelta(days=REPOST_AFTER_DAYS) \
                and p["promo"] >= prev["promo"] * 0.95:
            continue
        p["score"] = p["discount"] * math.log(1 + p["price"] - p["promo"]) * trends.boost(p)
        good.append(p)
    good.sort(key=lambda p: p["score"], reverse=True)
    return good


def money(v, cur):
    sym = "€" if cur.upper() in ("EUR", "€") else (" лв." if cur.upper() in ("BGN", "ЛВ", "ЛВ.") else f" {cur}")
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return f"{s} €" if sym == "€" else f"{s}{sym}"


def no_autolink(text):
    """Stop Telegram from turning 'something.bg' inside text into a direct (non-affiliate) link."""
    import re
    return re.sub(r"(\w)\.([A-Za-z]{2,})", "\\1\u2024\\2", text)


def caption(p):
    e = html.escape
    shop = p["adv"] or "онлайн магазин"
    lines = [
        f"🔥 <b>−{round(p['discount'] * 100)}%</b> · {e(no_autolink(p['name'][:180]))}",
        "",
        f"💶 <b>{money(p['promo'], p['currency'])}</b>  <s>{money(p['price'], p['currency'])}</s>",
        f"💰 Спестяваш {money(p['price'] - p['promo'], p['currency'])}",
        # shop name as plain text, never a link (a bare "shop.bg" would be auto-linked by Telegram and lose the cookie)
        f"🏬 {e(no_autolink(shop))}" + (" · 🚚 безплатна доставка" if p["free_ship"] else ""),
        "",
        f'👉 <a href="{e(p.get("short") or p["link"], quote=True)}">Виж офертата</a>',
        "",
        "⚠️ Цените и наличностите се променят бързо.",
    ]
    return "\n".join(lines)


def tg(method, data):
    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/{method}"
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body)
    with urllib.request.urlopen(req, timeout=60) as r:
        res = json.loads(r.read().decode())
    if not res.get("ok"):
        raise RuntimeError(f"Telegram error: {res}")
    return res


# Short links (is.gd / tinyurl) are switched off: is.gd fails to open on some phones and networks
# (DNS / ad-blockers) and Facebook distrusts link shorteners. Posts use the affiliate link itself.
USE_SHORTENER = bool(os.environ.get("USE_SHORTENER"))


def shorten(url, stats=False):
    if not USE_SHORTENER:
        return url
    q = urllib.parse.quote(url, safe="")
    isgd = f"https://is.gd/create.php?format=simple&url={q}" + ("&logstats=1" if stats else "")
    for api in (isgd, f"https://tinyurl.com/api-create.php?url={q}"):
        try:
            req = urllib.request.Request(api, headers={"User-Agent": "evtini-deals-bot/1.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                short = r.read().decode().strip()
            if short.startswith("https://"):
                return short
        except Exception as e:
            log("shorten failed:", e)
    return url


def fb_text(p):
    shop = p["adv"] or "онлайн магазин"
    lines = [
        f"🔥 −{round(p['discount'] * 100)}% · {no_autolink(p['name'][:180])}",
        "",
        f"💶 {money(p['promo'], p['currency'])} (вместо {money(p['price'], p['currency'])})",
        f"💰 Спестяваш {money(p['price'] - p['promo'], p['currency'])}",
        f"🏬 {no_autolink(shop)}" + (" · 🚚 безплатна доставка" if p["free_ship"] else ""),
        "",
        f"👉 Виж офертата: {p.get('short') or shorten(p['link'])}",
        "",
        "⚠️ Цените и наличностите се променят бързо.",
        "",
        "📲 Всички оферти първи в Telegram: https://t.me/evtini_oferti_bg",
    ]
    return "\n".join(lines)


def publish_facebook(p):
    if not (FB_PAGE_ID and FB_PAGE_TOKEN):
        return
    base = f"https://graph.facebook.com/v21.0/{FB_PAGE_ID}"
    text = fb_text(p)
    try:
        if p["image"].startswith("http"):
            data = {"url": p["image"], "message": text, "published": "true", "access_token": FB_PAGE_TOKEN}
            req = urllib.request.Request(base + "/photos", data=urllib.parse.urlencode(data).encode())
        else:
            data = {"message": text, "access_token": FB_PAGE_TOKEN}
            req = urllib.request.Request(base + "/feed", data=urllib.parse.urlencode(data).encode())
        with urllib.request.urlopen(req, timeout=60) as r:
            r.read()
    except urllib.error.HTTPError as e:
        log("Facebook failed:", e.code, e.read().decode(errors="replace")[:300])
    except Exception as e:
        log("Facebook failed:", e)


def publish(p):
    cap = caption(p)
    if p["image"].startswith("http"):
        try:
            r = tg("sendPhoto", {"chat_id": DEALS_CHANNEL, "photo": p["image"], "caption": cap, "parse_mode": "HTML"})
            return r["result"]["message_id"]
        except Exception as e:  # image URL rejected -> fall back to text
            log("photo failed, sending text:", e)
    r = tg("sendMessage", {"chat_id": DEALS_CHANNEL, "text": cap, "parse_mode": "HTML",
                           "disable_web_page_preview": "false"})
    return r["result"]["message_id"]


def share_chats():
    """Groups to share into: saved list + new groups the bot was added to (from Telegram updates)."""
    saved = load(SHARE_FILE, {})
    try:
        url = (f"https://api.telegram.org/bot{TG_BOT_TOKEN}/getUpdates"
               "?allowed_updates=" + urllib.parse.quote(json.dumps(["message", "channel_post", "my_chat_member"])))
        with urllib.request.urlopen(url, timeout=30) as r:
            res = json.loads(r.read().decode())
        for u in res.get("result", []):
            m = u.get("my_chat_member") or {}
            chat = m.get("chat") or {}
            if chat.get("type") not in ("group", "supergroup"):
                continue
            status = (m.get("new_chat_member") or {}).get("status")
            cid = str(chat["id"])
            if status in ("member", "administrator"):
                saved.setdefault(cid, {"title": chat.get("title"), "day": "", "count": 0})
            elif status in ("left", "kicked", "restricted") and cid in saved:
                saved.pop(cid)
    except Exception as e:
        log("share: updates failed:", e)
    for c in SHARE_ENV:
        saved.setdefault(c, {"title": c, "day": "", "count": 0})
    return saved


def share(msg_id, p, chats, today):
    """Forward a strong deal from the channel into the groups (keeps the channel name on it)."""
    if not msg_id or p["discount"] < SHARE_MIN_DISCOUNT and trends.boost(p) < 1.5:
        return
    for cid, info in list(chats.items()):
        if info.get("day") != today:
            info["day"], info["count"] = today, 0
        if info["count"] >= SHARE_PER_DAY:
            continue
        try:
            tg("forwardMessage", {"chat_id": cid, "from_chat_id": DEALS_CHANNEL, "message_id": msg_id})
            info["count"] += 1
        except Exception as e:
            log("share failed", cid, info.get("title"), e)
            if "kicked" in str(e) or "not found" in str(e) or "not a member" in str(e):
                chats.pop(cid, None)


def channel_link():
    c = DEALS_CHANNEL.strip()
    return f"https://t.me/{c[1:]}" if c.startswith("@") else ""


def teaser(day):
    link = channel_link()
    if not link or not day["posted"]:
        return
    top = sorted(day["posted"], key=lambda d: d["discount"], reverse=True)[:3]
    lines = ["🛍 <b>Днешните топ намаления</b>", ""]
    for d in top:
        lines.append(f"• −{round(d['discount'] * 100)}% {html.escape(no_autolink(d['name'][:70]))} — {money(d['promo'], d['currency'])}")
    lines += ["", f'👉 Всички оферти: <a href="{link}">{link.replace("https://", "")}</a>']
    tg("sendMessage", {"chat_id": FLIGHTS_CHANNEL, "text": "\n".join(lines), "parse_mode": "HTML",
                       "disable_web_page_preview": "true"})


def run(debug=False):
    if not FEED_URLS:
        log("PS_FEED_URL is not set — nothing to do")
        return
    now = datetime.now(TZ)
    products, header, cols = [], [], {}
    for i, url in enumerate(FEED_URLS, 1):
        try:
            text = fetch_feed(url)
            header, prods, cols = parse_feed(text)
            products += prods
            shops = sorted({p["adv"] for p in prods})
            log(f"feed {i}: {len(text)} bytes, {len(prods)} discounted products, shops: {shops}")
        except Exception as e:
            log(f"feed {i} failed:", e)
    if debug:
        log("header:", header)
        for p in sorted(products, key=lambda p: p["discount"], reverse=True)[:5]:
            log("sample:", {k: p[k][:120] if isinstance(p[k], str) else p[k] for k in ("adv", "name", "price", "promo", "discount", "link", "image")})
        return
    posted = load(POSTED_FILE, {})
    day = load(DAY_FILE, {})
    if day.get("day") != now.date().isoformat():
        day = {"day": now.date().isoformat(), "count": 0, "posted": [], "teaser": False}

    if HOUR_START <= now.hour < HOUR_END and DEALS_CHANNEL:
        trends.prepare(now)
        chats = share_chats()
        log(f"sharing into {len(chats)} groups")
        cands = pick(products, posted, now)
        log(f"{len(cands)} candidates after filters")
        used_adv = {d.get("adv") for d in day["posted"][-3:]}
        # rotate shops, but a strongly boosted deal (season / trend / shop that sells) can still win
        cands.sort(key=lambda p: -p["score"] * (0.6 if p["adv"] in used_adv else 1.0))
        for p in cands[:5]:
            log(f"top: {p['adv']} −{round(p['discount']*100)}% {p['name'][:50]} score={p['score']:.2f} {p.get('why')}")
        # Pace posts over the day: by hour h we may have posted at most MAX_PER_DAY * share of the window,
        # so the channel does not use up the daily quota by early evening.
        elapsed = (now.hour - HOUR_START + 0.5) / (HOUR_END - HOUR_START)
        quota_now = min(MAX_PER_DAY, math.ceil(MAX_PER_DAY * elapsed))
        run_limit = max(0, min(MAX_PER_RUN, quota_now - day["count"]))
        log(f"pacing: {day['count']} posted today, quota so far {quota_now}, this run up to {run_limit}")
        sent = 0
        for p in cands:
            if sent >= run_limit or day["count"] >= MAX_PER_DAY:
                break
            recent = [d.get("adv") for d in day["posted"][-2:]]
            if p["adv"] in recent and any(c["adv"] not in recent for c in cands):
                continue  # vary shops: skip a shop that was just posted if another shop has deals
            p["short"] = shorten(p["link"], stats=True)  # one tracked link for Telegram + Facebook
            try:
                if not DRY_RUN:
                    msg_id = publish(p)
                    publish_facebook(p)
                    share(msg_id, p, chats, now.date().isoformat())
            except Exception as e:
                log("publish failed:", e)
                continue
            sent += 1
            log(f"POSTED −{round(p['discount'] * 100)}% {p['name'][:60]} {p['promo']}")
            if DRY_RUN:
                continue
            posted[key_of(p)] = {"at": now.isoformat(), "promo": p["promo"]}
            day["count"] += 1
            day["posted"].append({k: p[k] for k in ("adv", "name", "promo", "discount", "currency")})
            log_post("deal", p["adv"], p["promo"], p["short"] if "is.gd/" in p["short"] else None)
        if not DRY_RUN:
            save(SHARE_FILE, chats)

    if not day["teaser"] and now.hour >= TEASER_HOUR and FLIGHTS_CHANNEL and not DRY_RUN:
        try:
            teaser(day)
            day["teaser"] = True
        except Exception as e:
            log("teaser failed:", e)

    cutoff = now - timedelta(days=60)
    posted = {k: v for k, v in posted.items() if datetime.fromisoformat(v["at"]) > cutoff}
    if not DRY_RUN:
        save(POSTED_FILE, posted)
        save(DAY_FILE, day)


def list_chats():
    """Print channels the bot was added to (from recent updates)."""
    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/getUpdates?allowed_updates=%5B%22my_chat_member%22%2C%22channel_post%22%5D"
    with urllib.request.urlopen(url, timeout=30) as r:
        res = json.loads(r.read().decode())
    seen = {}
    for u in res.get("result", []):
        for k in ("my_chat_member", "channel_post"):
            chat = (u.get(k) or {}).get("chat")
            if chat:
                seen[chat["id"]] = (chat.get("title"), chat.get("username"), chat.get("type"))
    for cid, (title, uname, typ) in seen.items():
        log("CHAT", cid, typ, title, "@" + uname if uname else "")
    if not seen:
        log("no chats in recent updates")


if __name__ == "__main__":
    if "--chats" in sys.argv:
        list_chats()
    else:
        run(debug="--debug" in sys.argv)
