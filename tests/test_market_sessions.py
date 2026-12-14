"""Offline regression of timestamped session selection and overnight feed handling."""
from datetime import datetime
from pathlib import Path
import sys
from unittest.mock import patch
import unittest

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import market_sessions as m


def at(day, clock):
    return datetime.fromisoformat(f"2026-12-{day:02d}T{clock}:00").replace(tzinfo=m.ET)


class FakeTicker:
    def __init__(self, fields=None, bars=(), metadata=None):
        self.info = {"quoteType": "EQUITY", "currency": "USD", "exchangeTimezoneName": "America/New_York", **(fields or {})}
        self.bars = pd.DataFrame({"Close": [p for t, p in bars]}, index=pd.DatetimeIndex([t for t, p in bars]))
        self.metadata = metadata or {}
        self.fast_info = {"last_price": 100, "currency": "USD"}

    def history(self, **kwargs):
        if kwargs.get("interval") == "1m":
            assert kwargs["prepost"] is True and kwargs["auto_adjust"] is False
            return self.bars
        return pd.DataFrame({"Close": [100]})

    def get_history_metadata(self):
        return self.metadata


def fields(session, price, time):
    return {session + "Price": price, session + "Time": time.timestamp()}


class SessionTests(unittest.TestCase):
    def test_clock_boundaries(self):
        for day, clock, expected in [(13,"19:59","CLOSED"),(13,"20:00","OVERNIGHT"),(14,"03:59","OVERNIGHT"),(14,"04:00","PRE"),(14,"09:30","REGULAR"),(14,"16:00","AFTER"),(18,"20:00","CLOSED"),(19,"12:00","CLOSED")]:
            with self.subTest(clock=clock):
                self.assertEqual(m.session_at(at(day,clock)), expected)

    def test_pre_and_regular(self):
        base = fields("regularMarket",100,at(11,"16:00"))
        q = m.fetch_session_quote("TEST",FakeTicker({**base,**fields("preMarket",104,at(14,"08:59"))}),at(14,"09:00"))
        self.assertEqual((q["session"],q["price"],q["alert_eligible"]),("PRE",104,True))
        self.assertAlmostEqual(q["change_pct"],0.04)
        q = m.fetch_session_quote("TEST",FakeTicker({**fields("regularMarket",103,at(14,"10:00")),"regularMarketPreviousClose":100}),at(14,"10:01"))
        self.assertEqual(q["session"],"REGULAR")
        self.assertAlmostEqual(q["change_pct"],0.03)

    def test_after_and_prior_session_change(self):
        f={**fields("regularMarket",100,at(14,"16:00")),**fields("postMarket",96,at(14,"17:01")),**fields("preMarket",105,at(14,"09:00")),"regularMarketPreviousClose":98}
        q=m.fetch_session_quote("TEST",FakeTicker(f),at(14,"17:02"))
        self.assertEqual((q["session"],q["price"]),("AFTER",96))
        self.assertAlmostEqual(q["change_pct"],-0.04)
        self.assertAlmostEqual(q["sessions"]["PRE"]["change_pct"],105/98-1)

    def test_night_provider_and_midnight(self):
        f=fields("regularMarket",100,at(14,"16:00"))
        with patch.object(m,"alpaca_overnight",return_value=({"price":106,"time":at(14,"23:55"),"source":"mock BOATS","max_age":20},"")):
            q=m.fetch_session_quote("TEST",FakeTicker(f),at(15,"00:03"))
        self.assertEqual((q["session"],q["price"],q["alert_eligible"]),("OVERNIGHT",106,True))
        self.assertAlmostEqual(q["change_pct"],0.06)
        with patch.object(m,"alpaca_overnight",return_value=(None,"Not configured")):
            q=m.fetch_session_quote("TEST",FakeTicker(f),at(14,"22:00"))
        self.assertEqual(q["expected_session"],"OVERNIGHT")
        self.assertEqual(q["session"],"REGULAR")
        self.assertFalse(q["alert_eligible"])
        self.assertNotIn("OVERNIGHT",q["sessions"])

    def test_explicit_yahoo_night_and_stale(self):
        f={**fields("regularMarket",100,at(14,"16:00")),**fields("overnightMarket",102,at(14,"22:00"))}
        with patch.object(m,"alpaca_overnight") as api:
            q=m.fetch_session_quote("TEST",FakeTicker(f),at(14,"22:02"))
            api.assert_not_called()
        self.assertEqual(q["session"],"OVERNIGHT")
        with patch.object(m,"alpaca_overnight",return_value=(None,"No recent quote")):
            q=m.fetch_session_quote("TEST",FakeTicker(f),at(15,"01:00"))
        self.assertFalse(q["alert_eligible"])

    def test_untimestamped_future_and_weekend(self):
        q=m.fetch_session_quote("TEST",FakeTicker({"preMarketPrice":999,**fields("regularMarket",100,at(11,"16:00"))}),at(14,"08:00"))
        self.assertEqual(q["price"],100)
        self.assertFalse(q["alert_eligible"])
        q=m.fetch_session_quote("TEST",FakeTicker({**fields("preMarket",999,at(14,"08:15")),**fields("regularMarket",100,at(11,"16:00"))}),at(14,"08:00"))
        self.assertEqual(q["price"],100)
        q=m.fetch_session_quote("TEST",FakeTicker(fields("regularMarket",100,at(11,"16:00"))),at(12,"13:00"))
        self.assertEqual(q["expected_session"],"CLOSED")
        self.assertFalse(q["alert_eligible"])

    def test_history_metadata_recovery_and_half_day(self):
        meta={"instrumentType":"ETF","currency":"USD","exchangeTimezoneName":"America/New_York","currentTradingPeriod":{"regular":{"end":at(14,"13:00")}}}
        t=FakeTicker(bars=[(at(11,"15:59"),100),(at(14,"12:59"),102),(at(14,"13:01"),104)],metadata=meta)
        t.info={}
        q=m.fetch_session_quote("TEST",t,at(14,"13:02"))
        self.assertEqual((q["session"],q["price"],q["alert_eligible"]),("AFTER",104,True))
        self.assertAlmostEqual(q["change_pct"],104/102-1)
        self.assertIn("bar",q["source"])

    def test_non_us_and_invalid_prices(self):
        q=m.fetch_session_quote("TEST",FakeTicker({"currency":"CAD",**fields("preMarket",999,at(14,"08:00"))}),at(14,"08:01"))
        self.assertFalse(q["alert_eligible"])
        self.assertNotIn("PRE",q["sessions"])
        self.assertIsNone(m.positive(float("nan")))
        self.assertIsNone(m.quote_time("2026-12-14 08:00"))

    def test_alpaca_auth_and_delay(self):
        settings={"APCA_API_KEY_ID":"mock-key","APCA_API_SECRET_KEY":"mock-secret","HWT_ALPACA_OVERNIGHT_FEED":"overnight"}
        with patch.object(m.requests,"get") as get:
            get.return_value.status_code=200
            get.return_value.json.return_value={"trades":{"TEST":{"p":106,"t":"2026-12-15T03:30:00Z"}}}
            trade,error=m.alpaca_overnight("TEST",settings)
            self.assertEqual(error,"")
            self.assertEqual(trade["max_age"],35)
            self.assertIn("delayed",trade["source"])
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            self.assertEqual(get.call_args.kwargs["params"]["feed"],"overnight")
            self.assertNotIn("mock-secret",str(trade))
            get.return_value.status_code=403
            trade,error=m.alpaca_overnight("TEST",settings)
            self.assertIsNone(trade)
            self.assertIn("403",error)


if __name__ == "__main__":
    unittest.main()
