"""US equity/ETF session quotes; no orders, no credentials in stored results."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import math

import pandas as pd
from overnight_feed import alpaca_latest_batch, midpoint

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


def fetch_session_quote(ticker, ticker_obj, now=None, settings=None, overnight_data=None):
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

    def admit(session, price, stamp, source, max_age=25, kind="TRADE_OR_BAR", **extra):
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
            snapshots[session] = {"price": p, "time": t, "source": source, "max_age": max_age, "kind": kind, **extra}

    def admit_fields():
        # A price and its timestamp must come from the same provider payload.
        for fields in (info, metadata):
            for session, prefix in (("REGULAR", "regularMarket"), ("PRE", "preMarket"),
                                    ("AFTER", "postMarket"), ("OVERNIGHT", "overnightMarket")):
                admit(session, fields.get(prefix + "Price"), fields.get(prefix + "Time"), "Yahoo Finance",
                      5 if session == "OVERNIGHT" else 25)
            # Yahoo has been observed to reuse postMarket* for night prices.
            # State alone never proves a night quote; admit checks the timestamp.
            if str(fields.get("marketState", "")).upper() in ("PREPRE", "POSTPOST"):
                for prefix in ("postMarket", "extendedMarket"):
                    admit("OVERNIGHT", fields.get(prefix + "Price"), fields.get(prefix + "Time"),
                          "Yahoo Finance (night alias)", 5)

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
                    elif session == "OVERNIGHT" and "Volume" in hist and positive(hist.loc[stamp, "Volume"]) is not None:
                        admit(session, p, t, "Yahoo 1m overnight bar (start time)", 5)
        except Exception:
            pass
    # Refresh calendar-dependent quote classification after chart metadata arrives.
    admit_fields()
    expected = session_at(now, regular_ends.get(now.date(), 960)) if us_equity else "REGULAR"
    note = ""
    night_details = {}
    if us_equity and expected == "OVERNIGHT" and not fresh("OVERNIGHT"):
        # The dashboard supplies one batch for all symbols; direct callers can
        # still use the same endpoint for a single symbol.
        data = overnight_data if overnight_data is not None else alpaca_latest_batch([ticker], settings).get(ticker, {})
        if not fixed_now:
            now = datetime.now(ET)
        feed = data.get("feed", "overnight")
        note = data.get("note", "")
        raw_quote, raw_trade = data.get("quote", {}), data.get("trade", {})
        def recent_night(stamp, minutes):
            t = quote_time(stamp)
            return bool(t and session_at(t) == "OVERNIGHT" and window_key(t, "OVERNIGHT") == window_key(now, "OVERNIGHT")
                        and timedelta(0) <= now - t <= timedelta(minutes=minutes))
        mid = midpoint(raw_quote)
        valid_mid = bool(mid and recent_night(raw_quote.get("t"), 5))
        trade_price = positive(raw_trade.get("p"))
        valid_trade = bool(trade_price and recent_night(raw_trade.get("t"), 5 if feed == "boats" else 35))
        if valid_mid:
            night_details.update(mid, bid_ask_time=quote_time(raw_quote.get("t")))
        if valid_trade:
            night_details.update(last_trade_price=trade_price, last_trade_time=quote_time(raw_trade.get("t")),
                                 last_trade_kind="BOATS_TRADE" if feed == "boats" else "DELAYED_INDICATIVE_TRADE")
        # Prefer a recent actual BOATS trade; free indicative midpoint is an
        # estimated mark only and outranks the 15-minute delayed indicative trade.
        if feed == "boats" and valid_trade:
            admit("OVERNIGHT", trade_price, raw_trade["t"], "Alpaca BOATS", 5, "BOATS_TRADE")
        elif valid_mid:
            admit("OVERNIGHT", mid["price"], raw_quote["t"], "Alpaca " + feed + " bid/ask midpoint", 5, "INDICATIVE_MIDPOINT")
        elif valid_trade:
            admit("OVERNIGHT", trade_price, raw_trade["t"], "Alpaca overnight (15m delayed/indicative)", 35, "DELAYED_INDICATIVE_TRADE")
        else:
            note = "; ".join(filter(None, (note, "No valid recent Yahoo night price or Alpaca quote/trade")))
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
    current_session = bool(us_equity and selected == expected and fresh(expected) and currency == "USD")
    kind = q.get("kind", "FALLBACK" if price is not None else "UNAVAILABLE")
    estimated = kind in ("INDICATIVE_MIDPOINT", "DELAYED_INDICATIVE_TRADE")
    eligible = current_session and not estimated
    if current_session:
        note = "Indicative midpoint; valuation estimate only; alerts blocked" if kind == "INDICATIVE_MIDPOINT" else (
            "15-minute delayed indicative trade; alerts blocked" if kind == "DELAYED_INDICATIVE_TRADE" else "")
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
                           "change_pct": v["price"] / base - 1 if base else None, "kind": v.get("kind", "TRADE_OR_BAR")}
    for field in ("bid_ask_time", "last_trade_time"):
        if field in night_details:
            night_details[field] = display_time(night_details[field])
    age = (now - q["time"]).total_seconds() if q.get("time") else None
    return {"ticker": ticker, "price": price, "currency": currency or "UNKNOWN",
            "as_of": display_time(now), "quote_time": display_time(q.get("time")),
            "session": selected or "UNAVAILABLE", "expected_session": expected,
            "source": q.get("source", ""), "alert_eligible": eligible,
            "status": ("Indicative midpoint (estimate)" if kind == "INDICATIVE_MIDPOINT" else "Delayed indicative trade" if kind == "DELAYED_INDICATIVE_TRADE" else "Session quote (may be delayed)") if current_session else "Last observation / unavailable",
            "fresh_session": current_session, "price_kind": kind, "quote_age_seconds": age, "night_details": night_details,
            "session_note": note, "reference_price": ref, "change": delta,
            "change_pct": delta / ref if delta is not None else None,
            "sessions": session_rows,
            "error": None if price is not None else "No current or fallback price returned"}
