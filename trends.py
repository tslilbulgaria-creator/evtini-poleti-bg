"""What to push right now: season, calendar events, live trends and what actually sold.

boost(p, now) returns a multiplier for a product's score (1.0 = neutral).
  - season: products that fit the current season get more weight, off-season ones less.
    In the last 3 weeks of a season the next season's products start to rise, so the
    switch (winter -> spring etc.) happens by itself.
  - events: Valentine's Day, 8 March, Easter, back to school, Black Friday, Christmas.
  - trends: Google Trends daily searches for Bulgaria (cached 6h).
  - sales: shops and product words that earned commission on Profitshare (cached daily).
"""
import hashlib
import hmac
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from email.utils import formatdate
from pathlib import Path

STATE = Path(__file__).resolve().parent / "state"
TRENDS_FILE = STATE / "trends.json"
SALES_FILE = STATE / "sales.json"
PS_API_USER = os.environ.get("PS_API_USER", "").strip()
PS_API_KEY = os.environ.get("PS_API_KEY", "").strip()

# Bulgarian word stems, lowercase. A product matches if its name/category contains a stem.
SEASON_WORDS = {
    "winter": ["апрески", "ботуш", "боти ", "зимн", "пухен", "пухено", "шуба", "палто", "шал ", "шалове",
               "ръкавиц", "шапк", "термо", "полар", "ски ", "сноуборд", "отоплен", "радиатор", "печк",
               "духалк", "калорифер", "конвектор", "одеял", "овлажнител", "пантоф", "чехли", "вълнен",
               "пуловер", "жилетк", "суичър", "шейн", "вата", "подплат", "снегоход", "зимни гуми"],
    "spring": ["маратонк", "кецове", "кец ", "мокасин", "балеринк", "ветровк", "преходн", "тренчкот",
               "дънк", "рокл", "градин", "маркуч", "косачк", "тример", "семена", "саксии", "велосипед",
               "тротинетк", "колело", "прахосмукач", "почистван", "слънчеви очила", "раниц", "фитнес",
               "спортн", "пролетн", "сукман", "риза", "поло"],
    "summer": ["сандал", "джапанк", "бански", "плаж", "шорти", "климатик", "вентилатор", "хладилн",
               "палатк", "къмпинг", "басейн", "слънцезащит", "барбекю", "грил", "летн", "потник",
               "тениск", "шапка с козирка", "хавлия"],
    "autumn": ["ученическ", "раниц", "тетрад", "чадър", "дъждобран", "гумени ботуш", "боти ", "яке",
               "суичър", "лаптоп", "есенн", "отоплен", "радиатор", "пуловер"],
}
OPPOSITE = {"winter": "summer", "summer": "winter", "spring": "autumn", "autumn": "spring"}

GIFT_WORDS = ["парфюм", "тоалетна вода", "козметик", "крем", "бижу", "гривн", "колие", "обеци", "пръстен",
              "часовник", "чанта", "портфейл", "подарък", "подаръчен", "комплект", "шоколад", "бельо"]
KIDS_WORDS = ["играчк", "лего", "lego", "кукл", "пъзел", "детск", "конструктор"]
TECH_WORDS = ["телевизор", "смартфон", "телефон", "слушалк", "лаптоп", "таблет", "конзола", "смарт часовник",
              "прахосмукач", "кафемашин", "фритюрник"]
SCHOOL_WORDS = ["ученическ", "раниц", "тетрад", "несесер", "химикал", "лаптоп", "таблет", "калкулатор"]

# Shops set by hand (commission rate or proven sales). obui.bg made the first sale (Dec 2026).
SHOP_BOOST = {"obui.bg": 0.35}


def orthodox_easter(year):
    a, b, c = year % 4, year % 7, year % 19
    d = (19 * c + 15) % 30
    e = (2 * a + 4 * b - d + 34) % 7
    month, day = divmod(d + e + 114, 31)
    return date(year, month, day + 1) + timedelta(days=13)


def events(today):
    """Active calendar events today: list of (name, words, weight)."""
    y = today.year
    out = []
    def on(start, end, name, words, w=1.0):
        if start <= today <= end:
            out.append((name, words, w))
    on(date(y, 1, 25), date(y, 2, 14), "valentine", GIFT_WORDS)
    on(date(y, 2, 20), date(y, 3, 8), "8march", GIFT_WORDS + ["цвет", "мартениц"])
    easter = orthodox_easter(y)
    on(easter - timedelta(days=21), easter, "easter", ["великден", "яйца", "декорац", "пролетн"] + KIDS_WORDS, 0.6)
    on(date(y, 8, 10), date(y, 9, 15), "school", SCHOOL_WORDS)
    on(date(y, 11, 1), date(y, 11, 30), "blackfriday", TECH_WORDS, 0.8)
    on(date(y, 12, 1), date(y, 12, 24), "christmas", GIFT_WORDS + KIDS_WORDS + ["коледн"])
    return out


def seasons(today):
    """{season: weight}: 1.0 for the current season, rising weight for the next one in its last 3 weeks."""
    m = today.month
    cur = {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
           6: "summer", 7: "summer", 8: "summer"}.get(m, "autumn")
    nxt, start_month = {"winter": ("spring", 3), "spring": ("summer", 6),
                        "summer": ("autumn", 9), "autumn": ("winter", 12)}[cur]
    nxt_start = date(today.year + (1 if start_month < m else 0), start_month, 1)
    days_left = (nxt_start - today).days
    w = {cur: 1.0}
    # the previous season fades out over the first 3 weeks (cold early March, warm early September)
    prev, cur_start_month = {"winter": ("autumn", 12), "spring": ("winter", 3),
                             "summer": ("spring", 6), "autumn": ("summer", 9)}[cur]
    cur_start = date(today.year - (1 if cur_start_month > m else 0), cur_start_month, 1)
    since = (today - cur_start).days
    if since < 21:
        w[prev] = round(0.5 * (1 - since / 21), 2)
    if 0 < days_left <= 21:
        w[nxt] = round(1 - days_left / 21, 2) * 0.8
        w[cur] = 1.0 - w[nxt] * 0.4
    return w


def _text(p):
    return " " + f"{p.get('name', '')} {p.get('category', '')}".lower() + " "


_rx = {}


def _hits(text, words):
    """Stems match at the start of a word ("ски " only as a whole word, so "дамски" is not skiing)."""
    key = id(words)
    if key not in _rx:
        parts = []
        for wd in words:
            w = re.escape(wd.strip())
            parts.append(w + r"(?![а-яa-z])" if wd.endswith(" ") else w)
        _rx[key] = re.compile(r"(?<![а-яa-z])(?:" + "|".join(parts) + ")")
    return bool(_rx[key].search(text))


def _load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _save(path, obj):
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def refresh_trends(now):
    """Google Trends daily searches for Bulgaria, every 6 hours."""
    data = _load(TRENDS_FILE, {})
    if data.get("at") and now - datetime.fromisoformat(data["at"]) < timedelta(hours=6):
        return data.get("terms", [])
    terms = []
    try:
        req = urllib.request.Request("https://trends.google.com/trending/rss?geo=BG",
                                     headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            xml = r.read().decode("utf-8", errors="replace")
        terms = [html_unescape(t).strip().lower() for t in re.findall(r"<title>(.*?)</title>", xml)[1:]]
        terms = [t for t in terms if len(t) >= 4][:40]
    except Exception as e:
        print("trends failed:", e)
        terms = data.get("terms", [])
    _save(TRENDS_FILE, {"at": now.isoformat(), "terms": terms})
    return terms


def html_unescape(s):
    import html
    return html.unescape(s)


def _ps(api, params):
    qs = "/?" + urllib.parse.unquote(urllib.parse.urlencode(params))
    d = formatdate(usegmt=True)
    sig = hmac.new(PS_API_KEY.encode(), f"GET{api}{qs}/{PS_API_USER}{d}".encode(), hashlib.sha1).hexdigest()
    req = urllib.request.Request("https://api.profitshare.bg/" + api + qs, headers={
        "Date": d, "X-PS-Client": PS_API_USER, "X-PS-Accept": "json", "X-PS-Auth": sig})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def refresh_sales(now):
    """Shops and product words with commission in the last 60 days (Profitshare API), once a day."""
    data = _load(SALES_FILE, {})
    if data.get("at") and now - datetime.fromisoformat(data["at"]) < timedelta(hours=20):
        return data
    if not (PS_API_USER and PS_API_KEY):
        return data
    shops, words = {}, {}
    try:
        page = 1
        while page <= 10:
            r = _ps("affiliate-commissions", {"filters[date_from]": (now - timedelta(days=60)).date().isoformat(),
                                              "filters[date_to]": now.date().isoformat(), "page": page})
            res = r.get("result") or {}
            items = res.get("commissions") or []
            for c in items:
                if str(c.get("order_status", "")).lower() in ("cancelled", "canceled", "rejected"):
                    continue
                shop = str(c.get("advertiser_name") or c.get("advertiser") or c.get("advertiser_id") or "").lower()
                shop = re.sub(r"^https?://(www\.)?", "", shop).rstrip("/")
                shops[shop] = shops.get(shop, 0) + 1
                for name in str(c.get("items_name") or c.get("product_name") or "").split("|"):
                    for wd in re.findall(r"[а-яa-z]{5,}", name.lower()):
                        words[wd[:7]] = words.get(wd[:7], 0) + 1
            pages = int(res.get("total_pages") or (res.get("paginator") or {}).get("totalPages") or 1)
            if page >= pages or not items:
                break
            page += 1
        # commissions name the shop by id only: translate ids to shop names via the advertisers list
        try:
            adv = _ps("affiliate-advertisers", {"page": 1})
            print("advertisers sample:", str(adv)[:500])
            res = adv.get("result") or {}
            rows = res if isinstance(res, list) else (res.get("advertisers") or list(res.values()))
            names = {}
            for a in rows if isinstance(rows, list) else []:
                if isinstance(a, dict):
                    aid = str(a.get("id") or a.get("advertiser_id") or "")
                    nm = str(a.get("url") or a.get("website") or a.get("name") or "").lower()
                    names[aid] = re.sub(r"^https?://(www\.)?", "", nm).strip("/")
            shops = {names.get(k, k) or k: v for k, v in shops.items()}
        except Exception as e:
            print("advertiser names failed:", e)
        data = {"at": now.isoformat(), "shops": shops, "words": words}
        _save(SALES_FILE, data)
    except Exception as e:
        print("sales refresh failed:", e)
    return data


_cache = {}


def prepare(now):
    """Load everything once per run."""
    today = now.date()
    _cache["seasons"] = seasons(today)
    _cache["events"] = events(today)
    _cache["trends"] = refresh_trends(now)
    _cache["sales"] = refresh_sales(now)
    print("focus:", _cache["seasons"], [e[0] for e in _cache["events"]],
          "trends:", _cache["trends"][:8], "sold shops:", _cache["sales"].get("shops"))


def boost(p):
    t = _text(p)
    b = 1.0
    why = []
    for s, w in _cache.get("seasons", {}).items():
        if _hits(t, SEASON_WORDS[s]):
            b += 0.9 * w
            why.append(s)
    cur = max(_cache.get("seasons", {"winter": 1}).items(), key=lambda kv: kv[1])[0]
    if not why:
        if _hits(t, SEASON_WORDS[OPPOSITE[cur]]):
            b *= 0.5
            why.append("off-season")
        elif any(_hits(t, SEASON_WORDS[s]) for s in SEASON_WORDS):
            b *= 0.75          # another season (the one that just ended, or the next one too early)
            why.append("not-in-season")
    for name, words, w in _cache.get("events", []):
        if _hits(t, words):
            b += 0.6 * w
            why.append(name)
    for term in _cache.get("trends", []):
        if term in t:
            b += 0.8
            why.append("trend:" + term)
            break
    sales = _cache.get("sales", {})
    shop = (p.get("adv") or "").lower()
    root = shop.split(".")[0]
    n = sum(v for k, v in sales.get("shops", {}).items() if k == shop or (root and root in k))
    b += SHOP_BOOST.get(shop, 0) + min(0.6, 0.15 * n)
    sold_words = sales.get("words", {})
    if sold_words and any(wd[:7] in sold_words for wd in re.findall(r"[а-яa-z]{5,}", t)):
        b += 0.3
        why.append("sold-before")
    p["why"] = why
    return b
