"""Offline regression of timestamped session selection and overnight feed handling."""
from datetime import datetime
from pathlib import Path
import sys
from unittest.mock import patch
import unittest

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import market_sessions as m
import overnight_feed as o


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
        data={"feed":"boats","trade":{"p":106,"t":at(14,"23:59")}}
        q=m.fetch_session_quote("TEST",FakeTicker(f),at(15,"00:03"),overnight_data=data)
        self.assertEqual((q["session"],q["price"],q["alert_eligible"]),("OVERNIGHT",106,True))
        self.assertAlmostEqual(q["change_pct"],0.06)
        q=m.fetch_session_quote("TEST",FakeTicker(f),at(14,"22:00"),overnight_data={"note":"Not configured"})
        self.assertEqual(q["expected_session"],"OVERNIGHT")
        self.assertEqual(q["session"],"REGULAR")
        self.assertFalse(q["alert_eligible"])
        self.assertNotIn("OVERNIGHT",q["sessions"])

    def test_explicit_yahoo_night_and_stale(self):
        f={**fields("regularMarket",100,at(14,"16:00")),**fields("overnightMarket",102,at(14,"22:00"))}
        with patch.object(m,"alpaca_latest_batch") as api:
            q=m.fetch_session_quote("TEST",FakeTicker(f),at(14,"22:02"))
            api.assert_not_called()
        self.assertEqual(q["session"],"OVERNIGHT")
        q=m.fetch_session_quote("TEST",FakeTicker(f),at(15,"01:00"),overnight_data={"note":"No recent quote"})
        self.assertFalse(q["alert_eligible"])

    def test_yahoo_alias_and_friday_regression(self):
        f={**fields("regularMarket",100,at(11,"16:00")),"marketState":"PREPRE",**fields("postMarket",102,at(11,"19:59"))}
        q=m.fetch_session_quote("TEST",FakeTicker(f),at(13,"22:00"),overnight_data={})
        self.assertEqual(q["session"],"AFTER")
        self.assertFalse(q["fresh_session"])
        for state,prefix in [("PREPRE","postMarket"),("POSTPOST","extendedMarket")]:
            f.update({"marketState":state,**fields(prefix,104,at(13,"21:59"))})
            q=m.fetch_session_quote("TEST",FakeTicker(f),at(13,"22:00"),overnight_data={})
            self.assertEqual((q["session"],q["price"],q["alert_eligible"]),("OVERNIGHT",104,True))
            self.assertAlmostEqual(q["change_pct"],0.04)

    def test_midpoint_and_delayed_trade_are_not_alerts(self):
        f=fields("regularMarket",100,at(11,"16:00"))
        d={"feed":"overnight","quote":{"bp":104,"ap":106,"bs":1,"as":1,"t":at(13,"21:59")},"trade":{"p":103,"t":at(13,"21:45")}}
        q=m.fetch_session_quote("TEST",FakeTicker(f),at(13,"22:00"),overnight_data=d)
        self.assertEqual((q["price"],q["price_kind"],q["fresh_session"],q["alert_eligible"]),(105,"INDICATIVE_MIDPOINT",True,False))
        self.assertAlmostEqual(q["change_pct"],0.05)
        self.assertEqual(q["night_details"]["last_trade_price"],103)
        self.assertEqual(q["quote_age_seconds"],60)
        d["quote"]["t"]=at(13,"21:50")
        q=m.fetch_session_quote("TEST",FakeTicker(f),at(13,"22:00"),overnight_data=d)
        self.assertEqual((q["price"],q["price_kind"],q["alert_eligible"]),(103,"DELAYED_INDICATIVE_TRADE",False))
        d["trade"]["t"]=at(11,"19:59")
        q=m.fetch_session_quote("TEST",FakeTicker(f),at(13,"22:00"),overnight_data=d)
        self.assertFalse(q["fresh_session"])
        self.assertEqual(q["price"],100)

    def test_midpoint_validation(self):
        for row in ({"bp":101,"ap":100},{"bp":0,"ap":100},{"bp":100,"ap":110},{"bp":100,"ap":101,"bs":0},{"bp":float("nan"),"ap":100}):
            self.assertIsNone(o.midpoint(row))
        self.assertEqual(o.midpoint({"bp":100,"ap":101})["price"],100.5)

    def test_yahoo_night_bar_requires_volume(self):
        t=FakeTicker(fields("regularMarket",100,at(11,"16:00")),bars=[(at(13,"21:59"),104)])
        t.bars["Volume"]=0
        self.assertFalse(m.fetch_session_quote("TEST",t,at(13,"22:00"),overnight_data={})["fresh_session"])
        t.bars["Volume"]=2
        self.assertEqual(m.fetch_session_quote("TEST",t,at(13,"22:00"),overnight_data={})["price"],104)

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

    def test_alpaca_auth_and_batch(self):
        settings={"APCA_API_KEY_ID":"mock-key","APCA_API_SECRET_KEY":"mock-secret","HWT_ALPACA_OVERNIGHT_FEED":"overnight"}
        with patch.object(o.requests,"get") as get:
            get.return_value.status_code=200
            get.return_value.json.return_value={"quotes":{"TEST":{"bp":105,"ap":106,"t":"2026-12-15T03:30:00Z"}},"trades":{"TEST":{"p":106,"t":"2026-12-15T03:30:00Z"}}}
            data=o.alpaca_latest_batch(["TEST","BRK-B"],settings)
            self.assertEqual(get.call_count,2)
            self.assertEqual(data["TEST"]["quote"]["bp"],105)
            self.assertEqual(data["TEST"]["trade"]["p"],106)
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            self.assertEqual(get.call_args.kwargs["params"]["feed"],"overnight")
            self.assertEqual(get.call_args.kwargs["params"]["symbols"],"BRK.B,TEST")
            self.assertNotIn("mock-secret",str(data))
            get.return_value.status_code=403
            data=o.alpaca_latest_batch(["TEST"],settings)
            self.assertEqual(data["TEST"]["trade"],{})
            self.assertIn("403",data["TEST"]["note"])
        with patch.dict(o.os.environ,{},clear=True),patch.object(o.requests,"get") as get:
            data=o.alpaca_latest_batch(["TEST"],{})
            get.assert_not_called()
            self.assertIn("not configured",data["TEST"]["note"])


if __name__ == "__main__":
    unittest.main()
