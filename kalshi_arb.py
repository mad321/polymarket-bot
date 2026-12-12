"""
Kalshi vs Polymarket price gaps (alerts only)
=============================================
Kalshi lists the same football matches as Polymarket, with the same three
markets: home win, draw ("Tie") and away win. When one site's Yes is cheaper
than the other site's No is generous, buying Yes on one site and No on the
other pays $1 whatever the score, for less than $1:

    buy Yes on Kalshi at its ask   + buy No on Polymarket at 1 - its Yes bid
    buy Yes on Polymarket at its ask + buy No on Kalshi at 1 - its Yes bid

An alert goes out only when such a pair costs less than $1 after both sites'
taker fees (Kalshi: multiplier x 0.07 x p x (1 - p) per contract; Polymarket:
the market's fee rate x p x (1 - p) per share), by at least ARB_MIN_EDGE per
pair, with at least Polymarket's minimum order available at both best prices.

Each alert also lists where the two markets' resolution rules differ, read
from the rules themselves: a pair that looks risk-free is not when, for
example, a cancelled match resolves "No" on Polymarket but at a "fair price"
on Kalshi, or when one market counts extra time and the other does not.

Only games before kickoff are compared (Polymarket clears its books at
kickoff). Prices are screened with each site's listed best prices, then the
Polymarket side is re-read from its order book before an alert.

The bot never places, changes or cancels an order on either site here. Kalshi
is read through its public market data: no sign-in, no account, no keys.

Settings:
  KALSHI_ARB=0     turn it off
  ARB_MIN_EDGE     minimum profit per $1 pair after fees (default 0.01 = 1 cent)
  ARB_LEAGUES      league codes to compare (default: every league below)
"""

import os
import re
import json
import time
import logging
import threading
from datetime import datetime, timedelta, timezone

import requests

import alerts
import odds

logger = logging.getLogger(__name__)

KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"

# Polymarket league code (match_strategy.LEAGUES) -> (Polymarket series id, Kalshi series, name)
LEAGUES = {
    "epl": (10188, ("KXEPLGAME",), "الدوري الإنجليزي"),
    "lal": (10193, ("KXLALIGAGAME",), "الدوري الإسباني"),
    "bun": (10194, ("KXBUNDESLIGAGAME",), "الدوري الألماني"),
    "sea": (10203, ("KXSERIEAGAME",), "الدوري الإيطالي"),
    "fl1": (10195, ("KXLIGUE1GAME",), "الدوري الفرنسي"),
    "ucl": (10204, ("KXUCLGAME",), "دوري أبطال أوروبا"),
    "uel": (10209, ("KXUELGAME",), "الدوري الأوروبي"),
    "unl": (11446, ("KXUEFANLGAME",), "دوري الأمم الأوروبية"),
    "spl": (10361, ("KXSAUDIPLGAME",), "الدوري السعودي"),
    "acle": (11644, ("KXAFCCLGAME",), "دوري أبطال آسيا للنخبة"),
    "tur": (10292, ("KXSUPERLIGGAME",), "الدوري التركي"),
    "ere": (10286, ("KXEREDIVISIEGAME",), "الدوري الهولندي"),
    "por": (10330, ("KXLIGAPORTUGALGAME",), "الدوري البرتغالي"),
    "fif": (10238, ("KXINTLFRIENDLYGAME", "KXFIFAGAME"), "المباريات الدولية"),
}
KALSHI_TAKER = 0.07
SCAN_EVERY = 300          # seconds between rounds
HORIZON = timedelta(days=2)
CALL_GAP = 1.5            # seconds between Kalshi calls (its public limit is low)
COOLDOWN = 3 * 3600       # the same gap alerts again after this long
MONTHS = {m: i for i, m in enumerate(("JAN", "FEB", "MAR", "APR", "MAY", "JUN",
                                      "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), 1)}

STATE = {"enabled": False, "running": False, "last_scan_at": None, "leagues_read": 0,
         "kalshi_games": 0, "matched": 0, "unmatched": 0, "gaps_found": 0, "alerts_sent": 0,
         "best_net": None, "last_error": None}
_sent = {}  # gap key -> time of its last alert
_multipliers = {}  # Kalshi series -> fee multiplier (read once)
_resume = {"at": 0}  # the league a round starts from (after Kalshi's rate limit cut one short)


class RateLimited(Exception):
    pass


def enabled():
    return (os.environ.get("KALSHI_ARB") or "").strip() != "0"


def min_edge():
    try:
        return float(os.environ.get("ARB_MIN_EDGE") or 0.01)
    except ValueError:
        return 0.01


def leagues():
    raw = os.environ.get("ARB_LEAGUES") or ",".join(LEAGUES)
    return [c for c in (x.strip().lower() for x in raw.split(",")) if c in LEAGUES]


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None

# ─── FEES ────────────────────────────────────────────────────────────────────

def kalshi_fee(price, multiplier=1.0):
    """Kalshi's taker fee per contract (its fee schedule: M x 0.07 x C x P x (1 - P))."""
    return multiplier * KALSHI_TAKER * price * (1 - price)


def poly_fee(price, rate):
    """Polymarket's taker fee per share, as the rest of the bot prices it."""
    return rate * price * (1 - price)

# ─── KALSHI ──────────────────────────────────────────────────────────────────

def kalshi_get(path, **params):
    r = requests.get(f"{KALSHI}{path}", params=params or None, timeout=20)
    if r.status_code == 429:
        raise RateLimited("Kalshi 429")
    r.raise_for_status()
    return r.json()


def event_date(ticker):
    """'KXEPLGAME-26DEC13ARSBOU' -> date(2026, 12, 13), or None."""
    m = re.search(r"-(\d{2})([A-Z]{3})(\d{2})", ticker or "")
    if not m or m.group(2) not in MONTHS:
        return None
    try:
        return datetime(2000 + int(m.group(1)), MONTHS[m.group(2)], int(m.group(3))).date()
    except ValueError:
        return None


def parse_kalshi_event(event, multiplier=1.0):
    """A Kalshi game with its team and tie markets, or None."""
    day = event_date(event.get("event_ticker"))
    teams, tie = [], None
    for m in event.get("markets") or []:
        if m.get("status") not in (None, "active"):
            continue
        row = {"ticker": m.get("ticker"), "name": m.get("yes_sub_title") or "",
               "yes_bid": _num(m.get("yes_bid_dollars")), "yes_ask": _num(m.get("yes_ask_dollars")),
               "bid_size": _num(m.get("yes_bid_size_fp")) or 0.0, "ask_size": _num(m.get("yes_ask_size_fp")) or 0.0,
               "rules": f"{m.get('rules_primary') or ''}\n{m.get('rules_secondary') or ''}"}
        if row["name"].strip().lower() in ("tie", "draw") or str(row["ticker"]).endswith("-TIE"):
            tie = row
        else:
            teams.append(row)
    if day is None or len(teams) != 2:
        return None
    return {"event": event.get("event_ticker"), "title": event.get("title") or "", "date": day,
            "teams": teams, "tie": tie, "fee_multiplier": multiplier}


def fetch_kalshi(series):
    """Open games of one Kalshi series, with their markets."""
    games, cursor = [], None
    if series not in _multipliers:
        info = kalshi_get(f"/series/{series}").get("series") or {}
        _multipliers[series] = _num(info.get("fee_multiplier")) or 1.0
    multiplier = _multipliers[series]
    for _ in range(3):
        time.sleep(CALL_GAP)
        params = {"series_ticker": series, "status": "open", "with_nested_markets": "true", "limit": 200}
        if cursor:
            params["cursor"] = cursor
        page = kalshi_get("/events", **params)
        for e in page.get("events") or []:
            game = parse_kalshi_event(e, multiplier)
            if game:
                games.append(game)
        cursor = page.get("cursor")
        if not cursor:
            break
    return games

# ─── POLYMARKET ──────────────────────────────────────────────────────────────

def parse_poly_event(event, league):
    """A Polymarket game with its three moneyline markets, or None."""
    moneyline = [m for m in event.get("markets") or [] if m.get("sportsMarketType") == "moneyline"]
    if len(moneyline) != 3:
        return None
    title = event.get("title") or ""
    home_name = title.split(" vs. ")[0].strip()
    out = {}
    for m in moneyline:
        try:
            outcomes = [o.lower() for o in json.loads(m["outcomes"])]
            tokens = json.loads(m["clobTokenIds"])
            yes = str(tokens[outcomes.index("yes")])
        except (KeyError, ValueError, TypeError, IndexError):
            return None
        name = str(m.get("groupItemTitle") or "")
        key = "draw" if name.startswith("Draw") else ("home" if name == home_name else "away")
        rate = _num((m.get("feeSchedule") or {}).get("rate")) if m.get("feesEnabled") else 0.0
        out[key] = {"team": name, "token_id": yes, "bid": _num(m.get("bestBid")), "ask": _num(m.get("bestAsk")),
                    "fee_rate": rate or 0.0, "min_size": _num(m.get("orderMinSize")) or 0.0,
                    "rules": m.get("description") or "", "question": m.get("question") or ""}
    if set(out) != {"home", "away", "draw"}:
        return None
    try:
        start = datetime.fromisoformat(str(event.get("startTime") or event["endDate"]).replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return None
    return {"slug": event.get("slug"), "title": title, "league": league, "start": start, "markets": out}


def fetch_poly(league, now):
    series_id = LEAGUES[league][0]
    r = requests.get(f"{GAMMA}/events", params={
        "series_id": series_id, "closed": "false", "limit": 100,
        "end_date_min": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "end_date_max": (now + HORIZON).strftime("%Y-%m-%dT%H:%M:%SZ")}, timeout=20)
    r.raise_for_status()
    games = [parse_poly_event(e, league) for e in r.json()]
    return [g for g in games if g and g["start"] > now]


def fetch_book(token_id):
    r = requests.get(f"{CLOB}/book", params={"token_id": token_id}, timeout=20)
    r.raise_for_status()
    return r.json()


def best_levels(book):
    """(best bid, its size, best ask, its size) of an order book."""
    bids = [(float(b["price"]), float(b["size"])) for b in book.get("bids") or []]
    asks = [(float(a["price"]), float(a["size"])) for a in book.get("asks") or []]
    bid = max(bids) if bids else (None, 0.0)
    ask = min(asks) if asks else (None, 0.0)
    return bid[0], bid[1], ask[0], ask[1]

# ─── MATCHING ────────────────────────────────────────────────────────────────

# Kalshi shortens names ("Lyon", "Kocaeli", "Bilbao"); these extra spellings
# stay here so the bookmaker matching of the running trial (odds.py) is untouched.
EXTRA_ALIASES = {"lyonnais": "lyon", "brestois": "brest", "bilbao": "athletic", "santander": "racing"}
EXTRA_STOP = {"la", "le", "a", "di", "del", "do", "da", "olympique", "sk", "jk", "izmir"}


def team_words(name):
    words = set()
    for w in odds._words(name):
        if w.endswith("spor") and len(w) > 6:
            w = w[:-4]  # Kocaelispor ~ Kocaeli
        w = EXTRA_ALIASES.get(w, w)
        if w not in EXTRA_STOP:
            words.add(w)
    return words


def _fit(a, b):
    """How well two team names agree: 3 same words, 2 one's words all in the
    other's, 1 a shared word of 4+ letters, 0 none."""
    wa, wb = team_words(a), team_words(b)
    if not wa or not wb:
        return 0
    if wa == wb:
        return 3
    if wa <= wb or wb <= wa:
        return 2
    return 1 if any(len(w) >= 4 for w in wa & wb) else 0


def assign(kalshi_teams, poly):
    """{kalshi ticker: 'home'|'away'} when each Kalshi team names exactly one
    Polymarket team, best fit first; None when it is not clear-cut."""
    out = {}
    for t in kalshi_teams:
        fits = {side: _fit(t["name"], poly["markets"][side]["team"]) for side in ("home", "away")}
        best = max(fits.values())
        sides = [s for s, f in fits.items() if f == best]
        if best == 0 or len(sides) != 1:
            return None
        out[t["ticker"]] = sides[0]
    return out if len(set(out.values())) == 2 else None


def match(kalshi_game, poly_games):
    """The one Polymarket game the Kalshi game is, with the team assignment, or (None, None)."""
    found = []
    for g in poly_games:
        if abs((g["start"].date() - kalshi_game["date"]).days) > 1:
            continue
        sides = assign(kalshi_game["teams"], g)
        if sides:
            found.append((g, sides))
    return found[0] if len(found) == 1 else (None, None)

# ─── RULES ───────────────────────────────────────────────────────────────────

def _regulation_only(text):
    t = text.lower()
    if "90 minutes" not in t:
        return False
    if re.search(r"(does not|doesn't|not|excluding|excludes) (include )?extra[- ]time", t):
        return True
    return "first 90 minutes" in t or "90 minutes of regular play" in t


def _poly_cancel(text):
    m = re.search(r"cancel+ed[^.]*?resolve to \"(yes|no)\"", text, re.I)
    return m.group(1).capitalize() if m else None


def _eastern():
    try:
        import pytz
        return pytz.timezone("America/New_York")
    except Exception:
        return timezone(timedelta(hours=-5))


def rule_flags(kalshi_rules, poly_rules, kalshi_date, poly_start):
    """Where the two markets resolve differently, in plain words (Arabic)."""
    flags = []
    if not kalshi_rules.strip() or not poly_rules.strip():
        return ["لم أستطع قراءة قواعد أحد السوقين — اقرأها بنفسك قبل أي صفقة."]
    k_reg, p_reg = _regulation_only(kalshi_rules), _regulation_only(poly_rules)
    if k_reg != p_reg:
        which = "كالشي" if not k_reg else "بوليماركت"
        flags.append(f"مدة الحسم: سوق {which} لا ينص على أنه يُحسم بعد 90 دقيقة فقط — قد يحتسب الأشواط الإضافية أو ركلات الترجيح.")
    elif not k_reg:
        flags.append("مدة الحسم: لا ينص أيٌّ من السوقين صراحة على 90 دقيقة فقط — تحقق من الأشواط الإضافية والركلات.")
    p_cancel = _poly_cancel(poly_rules)
    k_fair = "fair price" in kalshi_rules.lower()
    if k_fair and p_cancel:
        answer = "«نعم»" if p_cancel == "Yes" else "«لا»"
        flags.append(f"الإلغاء أو التأجيل: بوليماركت تحسم {answer}، وكالشي تحسم بـ«سعر عادل» تقدّره هي — "
                     "في هذه الحالة لا يتعادل الطرفان وقد تخسر.")
    elif k_fair != bool(p_cancel):
        flags.append("الإلغاء أو التأجيل: لم أجد القاعدة نفسها في السوقين — اقرأها بنفسك.")
    if kalshi_date not in (poly_start.astimezone(timezone.utc).date(), poly_start.astimezone(_eastern()).date()):
        flags.append(f"التاريخ: كالشي يذكر {kalshi_date:%Y-%m-%d} وبوليماركت {poly_start:%Y-%m-%d} — تأكد أنها المباراة نفسها.")
    return flags

# ─── GAPS ────────────────────────────────────────────────────────────────────

def gaps(kalshi_game, poly, sides, edge=None):
    """The pairs (Yes on one site + No on the other) that pay $1 for less than
    $1 after fees, by at least `edge` per pair, on the listed best prices;
    and the best net of all pairs (negative when none pays)."""
    edge = min_edge() if edge is None else edge
    mult = kalshi_game["fee_multiplier"]
    rows = [(t, sides[t["ticker"]]) for t in kalshi_game["teams"]]
    if kalshi_game["tie"]:
        rows.append((kalshi_game["tie"], "draw"))
    found = []
    for k, outcome in rows:
        p = poly["markets"][outcome]
        # Yes on Kalshi + No on Polymarket
        if k["yes_ask"] and p["bid"]:
            ka, no_p = k["yes_ask"], 1 - p["bid"]
            net = 1 - ka - no_p - kalshi_fee(ka, mult) - poly_fee(no_p, p["fee_rate"])
            found.append({"outcome": outcome, "yes_on": "kalshi", "kalshi_price": ka, "poly_price": no_p,
                          "net": net, "kalshi_size": k["ask_size"], "kalshi": k, "poly": p})
        # Yes on Polymarket + No on Kalshi
        if p["ask"] and k["yes_bid"]:
            pa, no_k = p["ask"], 1 - k["yes_bid"]
            net = 1 - pa - no_k - poly_fee(pa, p["fee_rate"]) - kalshi_fee(no_k, mult)
            found.append({"outcome": outcome, "yes_on": "poly", "kalshi_price": no_k, "poly_price": pa,
                          "net": net, "kalshi_size": k["bid_size"], "kalshi": k, "poly": p})
    return [g for g in found if g["net"] >= edge - 1e-9], max((g["net"] for g in found), default=None)


def confirm(gap, kalshi_game, book, edge=None):
    """Re-prices the Polymarket side from its order book; the gap with the
    size available at both best prices, or None if it is gone or too small."""
    edge = min_edge() if edge is None else edge
    bid, bid_size, ask, ask_size = best_levels(book)
    p, mult = gap["poly"], kalshi_game["fee_multiplier"]
    if gap["yes_on"] == "kalshi":
        if bid is None:
            return None
        poly_price, poly_size = 1 - bid, bid_size
    else:
        if ask is None:
            return None
        poly_price, poly_size = ask, ask_size
    k = gap["kalshi_price"]
    net = 1 - k - poly_price - kalshi_fee(k, mult) - poly_fee(poly_price, p["fee_rate"])
    size = min(poly_size, gap["kalshi_size"])
    if net < edge - 1e-9 or size < max(p["min_size"], 1):
        return None
    return {**gap, "poly_price": poly_price, "net": net, "size": size}

# ─── ALERT ───────────────────────────────────────────────────────────────────

def _cents(p):
    return f"{p * 100:.1f}".rstrip("0").rstrip(".") + "¢"


def message(gap, kalshi_game, poly, flags, tz=timezone.utc):
    outcome = gap["outcome"]
    what = "التعادل" if outcome == "draw" else f"فوز {poly['markets'][outcome]['team']}"
    if gap["yes_on"] == "kalshi":
        legs = (f"• اشترِ «نعم» في كالشي بسعر {_cents(gap['kalshi_price'])}\n"
                f"• واشترِ «لا» في بوليماركت بسعر {_cents(gap['poly_price'])}")
    else:
        legs = (f"• اشترِ «نعم» في بوليماركت بسعر {_cents(gap['poly_price'])}\n"
                f"• واشترِ «لا» في كالشي بسعر {_cents(gap['kalshi_price'])}")
    paid = gap["kalshi_price"] + gap["poly_price"]
    lines = [
        "🔀 فرق سعر بين كالشي وبوليماركت",
        f"⚽ {poly['title']} — {LEAGUES[poly['league']][2]}",
        f"يبدأ {poly['start'].astimezone(tz):%Y-%m-%d %H:%M}",
        f"السوق: {what}",
        legs,
        f"الزوج يدفع 100¢ أيًّا كانت النتيجة، ويكلّف {_cents(paid)} + رسوم الموقعين.",
        f"الربح الصافي بعد الرسوم: {_cents(gap['net'])} لكل زوج (≈ ${gap['net'] * 100:.2f} لكل 100 زوج).",
        f"المتاح بهذين السعرين: {gap['size']:,.0f} زوج تقريبًا.",
    ]
    if flags:
        lines.append("⚠️ اختلاف في قواعد الحسم (قد لا يكون الربح مضمونًا):")
        lines += [f"• {f}" for f in flags]
    lines.append("تنبيه فقط: البوت لا يشتري ولا يبيع في أي من الموقعين. الأسعار تتحرك بسرعة — تحقق قبل أي صفقة.")
    return "\n".join(lines)

# ─── LOOP ────────────────────────────────────────────────────────────────────

def scan(now=None, send=None, tz=timezone.utc):
    """One round over every league. Returns the alerts sent (messages)."""
    now = now or datetime.now(timezone.utc)
    send = send or alerts.send_alert
    edge = min_edge()
    for key, at in list(_sent.items()):  # forget gaps alerted long ago
        if time.time() - at > COOLDOWN:
            _sent.pop(key, None)
    sent, stats = [], {"leagues_read": 0, "kalshi_games": 0, "matched": 0, "unmatched": 0,
                       "gaps_found": 0, "best_net": None, "last_error": None}
    order = leagues()
    start_at = _resume["at"] % len(order) if order else 0
    order = order[start_at:] + order[:start_at]
    _resume["at"] = 0
    for i, league in enumerate(order):
        try:
            kalshi_games = []
            for series in LEAGUES[league][1]:
                kalshi_games += fetch_kalshi(series)
            poly_games = fetch_poly(league, now) if kalshi_games else []
        except RateLimited as e:
            stats["last_error"] = f"{league}: {e}"
            _resume["at"] = leagues().index(league)  # next round starts here
            break  # rather than hammer the limit
        except Exception as e:
            stats["last_error"] = f"{league}: {type(e).__name__}: {e}"[:200]
            logger.warning(f"[ARB] {stats['last_error']}")
            continue
        stats["leagues_read"] += 1
        for kg in kalshi_games:
            if abs((kg["date"] - now.date()).days) > 2:
                continue
            stats["kalshi_games"] += 1
            poly, sides = match(kg, poly_games)
            if not poly:
                stats["unmatched"] += 1
                continue
            stats["matched"] += 1
            found, best = gaps(kg, poly, sides, edge)
            if best is not None and (stats["best_net"] is None or best > stats["best_net"]):
                stats["best_net"] = round(best, 4)
            for gap in found:
                key = f"{kg['event']}:{gap['outcome']}:{gap['yes_on']}"
                if time.time() - _sent.get(key, 0) < COOLDOWN:
                    continue
                try:
                    confirmed = confirm(gap, kg, fetch_book(gap["poly"]["token_id"]), edge)
                except Exception as e:
                    stats["last_error"] = f"book: {type(e).__name__}: {e}"[:200]
                    continue
                if not confirmed:
                    continue
                stats["gaps_found"] += 1
                flags = rule_flags(gap["kalshi"]["rules"], gap["poly"]["rules"], kg["date"], poly["start"])
                text = message(confirmed, kg, poly, flags, tz)
                if send(text):
                    _sent[key] = time.time()
                    sent.append(text)
    STATE.update(stats, enabled=enabled(), last_scan_at=now.isoformat(timespec="seconds"))
    STATE["alerts_sent"] += len(sent)
    return sent


def _tz():
    try:
        import pytz
        return pytz.timezone(os.environ.get("ALERT_TZ", "Asia/Riyadh"))
    except Exception:
        return timezone.utc


def run_forever():
    STATE["running"] = True
    tz = _tz()
    while True:
        try:
            scan(tz=tz)
        except Exception as e:
            STATE["last_error"] = f"{type(e).__name__}: {e}"[:200]
            logger.error(f"[ARB] {STATE['last_error']}")
        time.sleep(SCAN_EVERY)


def start():
    """Starts the comparison on a background thread when enabled."""
    STATE["enabled"] = enabled()
    if not enabled() or STATE["running"]:
        return
    threading.Thread(target=run_forever, daemon=True, name="kalshi-arb").start()


def status():
    return {**STATE, "enabled": enabled(), "min_edge": min_edge(), "leagues": leagues()}
