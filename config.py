"""Settings for the deal scanner. Edit these numbers to tune what counts as a deal."""
import os

# Airports scanned (IATA codes)
ORIGINS = ["SOF", "PDV", "VAR", "BOJ"]

# How many months ahead to scan (current month included)
MONTHS_AHEAD = 6
# Popular routes scanned in depth every run (city codes)
ROUTES = {
    "SOF": ["LON", "MIL", "ROM", "BCN", "MAD", "PAR", "BER", "VIE", "BUD", "PRG", "AMS", "BRU", "ATH", "IST",
            "TLV", "DXB", "MLA", "NAP", "VCE", "BLQ", "CPH", "STO", "DUB", "EIN", "LIS", "VLC", "AGP", "PMI",
            "MUC", "FRA", "DUS", "HAM", "NCE", "WAW", "KRK", "BRI", "PSA", "CTA", "TRN", "OTP"],
    "VAR": ["LON", "BER", "VIE", "MIL", "TLV", "WAW", "BUD", "DUS", "FRA", "DTM", "MUC", "BRU", "PAR",
            "ROM", "BCN", "PRG", "IST", "CGN", "HAM", "STR", "KRK"],
    "BOJ": ["LON", "BER", "VIE", "MIL", "TLV", "WAW", "BUD", "DUS", "DTM", "MUC", "FRA", "BRU", "PRG",
            "ROM", "IST", "CGN", "HAM", "STR", "KRK"],
    "PDV": ["LON", "EIN", "BRU", "MIL", "DUS", "DTM", "ROM", "BCN", "PAR", "BER", "VIE", "TLV", "BUD",
            "WAW", "MAD", "FRA", "MUC"],
}

# Currency shown in posts
CURRENCY = "eur"

# Travelpayouts market (whose user searches fill the cache). Falls back to default if empty.
MARKET = "bg"

# --- Deal rules ---
# A price is a deal if it is at least this much below the route's typical price...
MIN_DROP = 0.40          # 40% below typical
# ...and saves at least this many euros
MIN_SAVING_EUR = 15
# Anything at or below this price is always a deal
ALWAYS_DEAL_EUR = 19      # one-way
ALWAYS_DEAL_RT_EUR = 39   # round trip (there and back)
# Round trips: only trips of this length (days) are considered
MIN_TRIP_DAYS = 2
MAX_TRIP_DAYS = 4      # short breaks: 2-4 days
ONE_WAY_ENABLED = False  # round trips only
# Need at least this many price points to judge "typical"
MIN_SAMPLES = 4

# --- Regional airports (Plovdiv, Varna, Burgas) ---
# Fewer flights there, so the rules are softer and their deals get priority over Sofia.
REGIONAL_ORIGINS = ["PDV", "VAR", "BOJ"]
REGIONAL_MIN_DROP = 0.25        # 25% below typical is enough
REGIONAL_ALWAYS_DEAL_RT_EUR = 59
REGIONAL_MIN_SAMPLES = 3
REGIONAL_BONUS = 0.35           # added to a regional deal's score
SOFIA_MAX_SHARE = 0.5           # once half of today's posts are from Sofia, regional deals go first
# Ignore departures sooner than this (too late to book)
MIN_DAYS_AHEAD = 3

# --- Posting rules ---
MAX_POSTS_PER_DAY = 20
MAX_POSTS_PER_RUN = 2
POST_HOUR_START = 8      # Sofia time
POST_HOUR_END = 22
# Don't repost the same route for this many days unless the price drops again
REPOST_AFTER_DAYS = 4
REPOST_EXTRA_DROP = 0.10

# --- Scheduled engagement content (tips, questions, digest, destination of the week) ---
ENABLE_CONTENT = False

# --- Live verification (SerpApi / Google Flights), optional ---
MAX_VERIFY_PER_RUN = 3
MAX_VERIFY_PER_DAY = 8   # ~240/month fits SerpApi free plan (250)
VERIFY_TOLERANCE = 1.20  # live price may be up to 20% above cached and still count

# --- Secrets (set in GitHub -> Settings -> Secrets) ---
TP_TOKEN = os.environ.get("TP_TOKEN", "")
TP_MARKER = os.environ.get("TP_MARKER", "")
TG_BOT_TOKEN = os.environ.get("TG_BOT_TOKEN", "")
TG_CHANNEL = os.environ.get("TG_CHANNEL", "@evtini_poleti_bg")
SERPAPI_KEY = os.environ.get("SERPAPI_KEY", "")
FB_PAGE_ID = os.environ.get("FB_PAGE_ID", "")
FB_PAGE_TOKEN = os.environ.get("FB_PAGE_TOKEN", "")

DRY_RUN = os.environ.get("DRY_RUN", "") == "1"

# Keep the channel alive: if a run finds no new deal and the last post is older than
# FILLER_GAP_MIN minutes, post the best cheap round trip not posted in FILLER_REPOST_DAYS.
FILLER_GAP_MIN = 50
FILLER_REPOST_DAYS = 2
FILLER_MAX_PRICE = 150
