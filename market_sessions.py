"""US equity/ETF session quotes; no orders, no credentials in stored results."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import math
import os

import pandas as pd
import requests

ET = ZoneInfo("America/New_York")
SESSIONS = ("PRE", "REGULAR", "AFTER", "OVERNIGHT")


def positive(value):
    try:
        p = float(value)
        return p if math.isfinite(p) and p > 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def quote_time(value):
    try:
        if isinstance(value, (int, float)):
            value = datetime.fromtimestamp(value, timezone.utc)
        stamp = pd.Timestamp(value)
        if pd.isna(stamp) or stamp.tzinfo is None:
            return None
        return stamp.to_pydatetime().astimezone(ET)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def session_at(when, regular_end=960):
    """Nominal ET window, not confirmation of a trading venue being open."""
    when = when.astimezone(ET)
    minute = when.hour * 60 + when.minute
    weekday = when.weekday()
    if weekday < 5 and 240 <= minute < 570:
        return "PRE"
    if weekday < 5 and 570 <= minute < regular_end:
        return "REGULAR"
    if weekday < 5 and regular_end <= minute < 1200:
        return "AFTER"
    if (weekday in (6, 0, 1, 2, 3) and minute >= 1200) or (weekday < 5 and minute < 240):
        return "OVERNIGHT"
    return "CLOSED"


def window_key(when, session):
    day = when.astimezone(ET).date()
    if session == "OVERNIGHT" and when.astimezone(ET).hour < 4:
        day -= timedelta(days=1)
    return day


def alpaca_overnight(ticker, settings=None):
    """Read-only latest trade; free overnight feed is indicative/delayed."""
    settings = settings or {}
    key = settings.get("APCA_API_KEY_ID") or os.getenv("APCA_API_KEY_ID")
    secret = settings.get("APCA_API_SECRET_KEY") or os.getenv("APCA_API_SECRET_KEY")
    feed = settings.get("HWT_ALPACA_OVERNIGHT_FEED") or os.getenv("HWT_ALPACA_OVERNIGHT_FEED", "overnight")
    if not key or not secret:
        return None, "Overnight provider not configured"
    if feed not in ("boats", "overnight"):
        return None, "Invalid overnight feed configuration"
    try:
        response = requests.get(
            "https://data.alpaca.markets/v2/stocks/trades/latest",
            params={"symbols": ticker, "feed": feed, "currency": "USD"},
            headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret},
            timeout=8, allow_redirects=False,
        )
        if response.status_code != 200:
            return None, f"Alpaca overnight unavailable (HTTP {response.status_code})"
        trade = response.json().get("trades", {}).get(ticker) or {}
        return {"price": trade.get("p"), "time": trade.get("t"),
                "source": "Alpaca BOATS" if feed == "boats" else "Alpaca overnight (15m delayed/indicative)",
                "max_age": 20 if feed == "boats" else 35}, ""
    except Exception:
        return None, "Alpaca overnight request failed"


def fetch_session_quote(ticker, ticker_obj, now=None, settings=None):
    """Latest observed quote plus provenance, with no fabricated extended price.

    Yahoo timestamps and ET windows must agree; old/closed/fallback quotes can
    value holdings, but cannot trigger or rearm alerts. All changes use a
    regular-session reference, never an adjusted historical close.
    """
    fixed_now = now is not None
    now = (now or datetime.now(ET)).astimezone(ET)
    snapshots = {}
    try:
        info = ticker_obj.info or {}
    except Exception:
        info = {}
    if not fixed_now:
        now = datetime.now(ET)
    currency = str(info.get("currency") or "").upper()
    quote_type = str(info.get("quoteType") or "").upper()
    exchange_tz = str(info.get("exchangeTimezoneName") or "")
    us_equity = quote_type in ("EQUITY", "ETF") and exchange_tz in ("America/New_York", "US/Eastern") and currency == "USD"
    # Yahoo's quoteSummary endpoint may be blocked while chart data works.
    # Recover currency/instrument/exchange metadata from the chart endpoint.
    hist = None
    metadata = {}
    if not us_equity and not (currency and quote_type and exchange_tz):
        try:
            hist = ticker_obj.history(period="5d", interval="1m", prepost=True, auto_adjust=False)
            metadata = ticker_obj.get_history_metadata() or {}
        except Exception:
            pass
        currency = currency or str(metadata.get("currency") or "").upper()
        quote_type = quote_type or str(metadata.get("instrumentType") or "").upper()
        exchange_tz = exchange_tz or str(metadata.get("exchangeTimezoneName") or "")
        us_equity = quote_type in ("EQUITY", "ETF") and exchange_tz in ("America/New_York", "US/Eastern") and currency == "USD"
        if not fixed_now:
            now = datetime.now(ET)
    # Provider calendar overrides nominal close on half-days when available.
    regular_ends = {}

    def load_calendar(md):
        def add_end(value):
            t = quote_time(value)
            if t and t.weekday() < 5 and 570 < t.hour * 60 + t.minute <= 960:
                regular_ends[t.date()] = t.hour * 60 + t.minute
        periods = md.get("tradingPeriods")
        if isinstance(periods, pd.DataFrame) and "end" in periods:
            for value in periods["end"]:
                add_end(value)
        add_end((md.get("currentTradingPeriod") or {}).get("regular", {}).get("end"))

    load_calendar(metadata)
    regular_closes = {}
    rt = quote_time(info.get("regularMarketTime") or metadata.get("regularMarketTime"))
    pt = quote_time(info.get("postMarketTime"))
    # Explicit Yahoo POST with a same-day early close is accepted; do not infer
    # early closure from an old regular quote alone.
    if (us_equity and info.get("marketState") == "POST" and rt and pt
            and rt.date() == pt.date() == now.date() and rt <= pt <= now
            and 780 <= pt.hour * 60 + pt.minute < 960):
        regular_ends.setdefault(now.date(), 780)
    expected = session_at(now, regular_ends.get(now.date(), 960)) if us_equity else "REGULAR"

    def admit(session, price, stamp, source, max_age=25):
        p, t = positive(price), quote_time(stamp)
        if p is None or t is None or t > (now if fixed_now else datetime.now(ET)):
            return
        if session != "REGULAR" and not us_equity:
            return
        # Regular closing trade can be timestamped exactly at the close.
        close_minute = regular_ends.get(t.date(), 960)
        actual = session_at(t, close_minute)
        if session == "REGULAR" and source == "Yahoo Finance" and t.weekday() < 5 and t.hour * 60 + t.minute == close_minute:
            actual = "REGULAR"
        if us_equity and actual != session:
            return
        if session == "REGULAR":
            old_close = regular_closes.get(t.date())
            if old_close is None or t > old_close["time"]:
                regular_closes[t.date()] = {"price": p, "time": t}
        prior = snapshots.get(session)
        if prior is None or t > prior["time"]:
            snapshots[session] = {"price": p, "time": t, "source": source, "max_age": max_age}

    def admit_fields():
        # A price and its timestamp must come from the same provider payload.
        for fields in (info, metadata):
            for session, prefix in (("REGULAR", "regularMarket"), ("PRE", "preMarket"),
                                    ("AFTER", "postMarket"), ("OVERNIGHT", "overnightMarket")):
                admit(session, fields.get(prefix + "Price"), fields.get(prefix + "Time"), "Yahoo Finance")

    admit_fields()

    def fresh(session):
        q = snapshots.get(session)
        return bool(q and window_key(q["time"], session) == window_key(now, session)
                    and timedelta(0) <= now - q["time"] <= timedelta(minutes=q["max_age"]))

    # Intraday history is a fallback, not a claim that Yahoo supplies night data.
    if us_equity and (not fresh(expected) or not all(s in snapshots for s in ("PRE", "REGULAR", "AFTER"))):
        try:
            if hist is None:
                hist = ticker_obj.history(period="5d", interval="1m", prepost=True, auto_adjust=False)
            try:
                metadata = ticker_obj.get_history_metadata() or metadata
                load_calendar(metadata)
            except Exception:
                pass
            if not fixed_now:
                now = datetime.now(ET)
            if hist is not None and "Close" in hist:
                for stamp, p in hist["Close"].dropna().items():
                    t = quote_time(stamp)
                    if t is None or t > now:
                        continue
                    session = session_at(t, regular_ends.get(t.date(), 960))
                    if session in ("PRE", "REGULAR", "AFTER"):
                        admit(session, p, t, "Yahoo 1m bar (start time)")
        except Exception:
            pass
    # Refresh calendar-dependent quote classification after chart metadata arrives.
    admit_fields()
    expected = session_at(now, regular_ends.get(now.date(), 960)) if us_equity else "REGULAR"
    note = ""
    if us_equity and expected == "OVERNIGHT" and not fresh("OVERNIGHT"):
        trade, note = alpaca_overnight(ticker, settings)
        if not fixed_now:
            now = datetime.now(ET)
        if trade:
            admit("OVERNIGHT", trade["price"], trade["time"], trade["source"], trade["max_age"])
    expected = session_at(now, regular_ends.get(now.date(), 960)) if us_equity else "REGULAR"
    selected = expected if fresh(expected) else max(snapshots, key=lambda s: snapshots[s]["time"], default="")
    q = snapshots.get(selected, {})
    price = q.get("price")
    # An untimestamped fallback must never acquire an invented exchange time.
    if price is None:
        try:
            fast = ticker_obj.fast_info
            currency = currency or str(fast.get("currency") or "").upper()
            price = positive(info.get("regularMarketPrice")) or positive(fast.get("last_price"))
        except Exception:
            price = positive(info.get("regularMarketPrice"))
        if price is None:
            try:
                daily = ticker_obj.history(period="5d", auto_adjust=False)
                price = positive(daily["Close"].dropna().iloc[-1])
            except Exception:
                pass
        if price is not None:
            selected, q = "REGULAR", {"price": price, "source": "Yahoo regular fallback"}
    eligible = bool(us_equity and selected == expected and fresh(expected) and currency == "USD")
    if eligible:
        note = ""
    else:
        note = note or ("No fresh quote for nominal session; last observation only" if price is not None else "No price returned")
    previous = positive(info.get("regularMarketPreviousClose"))
    rt = rt or quote_time(metadata.get("regularMarketTime"))

    def reference(session, observation):
        t = observation.get("time")
        if not t:
            return None
        if session == "AFTER":
            close = regular_closes.get(t.date(), {})
            return close.get("price") if close.get("time") and close["time"] <= t else None
        if session == "OVERNIGHT":
            days = [d for d, v in regular_closes.items() if v["time"] <= t]
            return regular_closes[max(days)]["price"] if days else None
        if session in ("REGULAR", "PRE"):
            if rt and rt.date() == t.date() and previous is not None:
                return previous
            days = [d for d in regular_closes if d < t.date()]
            return regular_closes[max(days)]["price"] if days else None
        return None

    ref = reference(selected, q)
    delta = price - ref if price is not None and ref is not None else None
    display_time = lambda t: t.strftime("%Y-%m-%d %H:%M:%S %Z") if t else ""
    session_rows = {}
    for s, v in snapshots.items():
        base = reference(s, v)
        session_rows[s] = {"price": v["price"], "time": display_time(v["time"]), "source": v["source"],
                           "change_pct": v["price"] / base - 1 if base else None}
    return {"ticker": ticker, "price": price, "currency": currency or "UNKNOWN",
            "as_of": display_time(now), "quote_time": display_time(q.get("time")),
            "session": selected or "UNAVAILABLE", "expected_session": expected,
            "source": q.get("source", ""), "alert_eligible": eligible,
            "status": "Session quote (may be delayed)" if eligible else "Last observation / unavailable",
            "session_note": note, "reference_price": ref, "change": delta,
            "change_pct": delta / ref if delta is not None else None,
            "sessions": session_rows,
            "error": None if price is not None else "No current or fallback price returned"}
