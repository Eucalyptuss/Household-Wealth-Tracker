"""Read-only Alpaca overnight batch data and indicative midpoint validation."""
import math
import os

import requests


def positive(value):
    try:
        number = float(value)
        return number if math.isfinite(number) and number > 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def midpoint(quote):
    """Reject missing, crossed, zero-size or unusually wide (>2%) quotes."""
    bid, ask = positive(quote.get("bp")), positive(quote.get("ap"))
    if bid is None or ask is None or ask < bid:
        return None
    if any(key in quote and positive(quote[key]) is None for key in ("bs", "as")):
        return None
    mid = bid / 2 + ask / 2
    spread = (ask - bid) / mid
    if not math.isfinite(spread) or spread > 0.02:
        return None
    return {"price": mid, "bid": bid, "ask": ask, "spread_pct": spread}


def alpaca_latest_batch(tickers, settings=None):
    """Two latest-data requests per <=100 symbols, never an order endpoint."""
    settings = settings or {}
    names = sorted({str(t).strip().upper() for t in tickers if str(t).strip()})
    result = {name: {"quote": {}, "trade": {}, "note": ""} for name in names}
    key = settings.get("APCA_API_KEY_ID") or os.getenv("APCA_API_KEY_ID")
    secret = settings.get("APCA_API_SECRET_KEY") or os.getenv("APCA_API_SECRET_KEY")
    feed = settings.get("HWT_ALPACA_OVERNIGHT_FEED") or os.getenv("HWT_ALPACA_OVERNIGHT_FEED", "overnight")
    if not key or not secret or feed not in ("overnight", "boats"):
        note = "Overnight provider not configured" if not key or not secret else "Invalid overnight feed configuration"
        for value in result.values():
            value["note"] = note
        return result
    aliases = {"BRK-B": "BRK.B", "BRK-A": "BRK.A"}
    for start in range(0, len(names), 100):
        group = names[start:start + 100]
        symbols = {name: aliases.get(name, name) for name in group}
        for kind in ("quote", "trade"):
            errors = ""
            payload = {}
            try:
                response = requests.get(
                    f"https://data.alpaca.markets/v2/stocks/{kind}s/latest",
                    params={"symbols": ",".join(sorted(set(symbols.values()))), "feed": feed, "currency": "USD"},
                    headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret},
                    timeout=8, allow_redirects=False,
                )
                if response.status_code == 200:
                    payload = response.json().get(kind + "s") or {}
                    if not isinstance(payload, dict):
                        payload = {}
                        errors = f"Invalid Alpaca {kind} response"
                else:
                    errors = f"Alpaca {kind} HTTP {response.status_code}"
            except Exception:
                errors = f"Alpaca {kind} request failed"
            for name in group:
                value = result[name]
                value["feed"] = feed
                row = payload.get(symbols[name]) or {}
                if isinstance(row, dict) and row:
                    # Keep only price/time/size fields, never headers or credentials.
                    fields = ("bp", "ap", "bs", "as", "t") if kind == "quote" else ("p", "t")
                    value[kind] = {k: row[k] for k in fields if k in row}
                else:
                    message = errors or f"No Alpaca {kind} for symbol"
                    value["note"] = "; ".join(filter(None, (value["note"], message)))
    return result
