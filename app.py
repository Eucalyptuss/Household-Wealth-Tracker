from __future__ import annotations

import html
import hashlib
import re
import io
import math
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Deque, Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st
import yfinance as yf
from market_sessions import fetch_session_quote, session_at
from overnight_feed import alpaca_latest_batch
try:
    from streamlit_autorefresh import st_autorefresh
except Exception:
    st_autorefresh = None
from zoneinfo import ZoneInfo

# ============================================================
# App configuration
# ============================================================

APP_TITLE = "Household Wealth Tracker"
CREATOR_NAME = "Eucalyptuss"
APP_VERSION = "1.0.34"
BASE_DIR = Path(__file__).resolve().parent
ET = ZoneInfo("America/New_York")
TODAY = datetime.now(ET).date()

ACCOUNTS_CSV_NAME = "accounts.csv"
PORTFOLIO_CSV_NAME = "portfolio.csv"
DIVIDENDS_CSV_NAME = "dividends.csv"
SAMPLE_ACCOUNTS_CSV_NAME = "sample_accounts.csv"
SAMPLE_PORTFOLIO_CSV_NAME = "sample_portfolio.csv"
SAMPLE_DIVIDENDS_CSV_NAME = "sample_dividends.csv"

ACCOUNT_REQUIRED_COLUMNS = ["account_id", "owner", "account_name"]
ACCOUNT_OPTIONAL_DEFAULTS = {
    "broker": "Unknown",
    "account_type": "Unknown",
    "tax_bucket": "Unclassified",
    "currency": "USD",
    "is_active": True,
    "note": "",
}
ACCOUNT_COLUMNS = ACCOUNT_REQUIRED_COLUMNS + list(ACCOUNT_OPTIONAL_DEFAULTS.keys())

TRANSACTION_TYPES = ["BUY", "SELL"]
TX_REQUIRED_COLUMNS = ["transaction_date", "transaction_type", "ticker", "shares", "price", "account_id"]
TX_OPTIONAL_DEFAULTS = {"fee": 0.0, "note": ""}
TX_COLUMNS = TX_REQUIRED_COLUMNS + ["fee", "note"]
LEGACY_TX_REQUIRED_COLUMNS = ["ticker", "purchase_date", "shares", "buy_price"]

DIV_REQUIRED_COLUMNS = ["payment_date", "ticker", "net_amount", "account_id"]
DIV_OPTIONAL_DEFAULTS = {"note": ""}
DIV_COLUMNS = DIV_REQUIRED_COLUMNS + ["note"]

CASH_EVENTS_CSV_NAME = "cash_events.csv"
SAMPLE_CASH_EVENTS_CSV_NAME = "sample_cash_events.csv"
CASH_EVENT_TYPES = ["INITIAL_BALANCE", "CONTRIBUTION", "WITHDRAWAL", "INTEREST", "ADJUSTMENT"]
CASH_REQUIRED_COLUMNS = ["date", "account_id", "event_type", "amount"]
CASH_OPTIONAL_DEFAULTS = {"cash_label": "Cash", "annual_yield": 0.0, "note": ""}
CASH_COLUMNS = CASH_REQUIRED_COLUMNS + list(CASH_OPTIONAL_DEFAULTS.keys())

PRICE_ALERTS_CSV_NAME = "price_alerts.csv"
SAMPLE_PRICE_ALERTS_CSV_NAME = "sample_price_alerts.csv"
PRICE_ALERT_REQUIRED_COLUMNS = ["ticker", "target_price", "direction"]
PRICE_ALERT_OPTIONAL_DEFAULTS = {"alert_id": "", "enabled": True, "note": ""}
PRICE_ALERT_COLUMNS = ["alert_id"] + PRICE_ALERT_REQUIRED_COLUMNS + ["enabled", "note"]
ALERT_DIRECTIONS = {"ABOVE", "BELOW"}
ALERT_TICKER_PATTERN = re.compile(r"^[A-Z0-9^][A-Z0-9.\-^=_]{0,24}$")

PERIOD_MAP = {
    "1M": "1mo",
    "3M": "3mo",
    "6M": "6mo",
    "YTD": "ytd",
    "1Y": "1y",
    "3Y": "3y",
    "MAX": "max",
}
BENCHMARK_OPTIONS = ["None", "SPY", "QQQ", "DIA", "VTI", "SCHD"]
DIVIDEND_MODES = ["Last 12M", "Recent Dividend × Frequency", "Scenario"]

SAMPLE_ACCOUNTS_CSV = """account_id,owner,account_name,broker,account_type,tax_bucket,currency,is_active,note
ME_FID_ROTH,Me,Fidelity Roth IRA,Fidelity,Roth IRA,Retirement,USD,TRUE,my retirement account
ME_RH_TAXABLE,Me,Robinhood Taxable,Robinhood,Taxable Brokerage,Taxable,USD,TRUE,my taxable brokerage
SP_FID_IRA,Spouse,Fidelity IRA,Fidelity,Traditional IRA,Retirement,USD,TRUE,spouse retirement account
SP_FID_TAXABLE,Spouse,Fidelity Taxable,Fidelity,Taxable Brokerage,Taxable,USD,TRUE,spouse taxable brokerage
"""

SAMPLE_PORTFOLIO_CSV = """transaction_date,transaction_type,ticker,shares,price,fee,account_id,note
2025-03-12,BUY,SCHD,20,77.35,0,ME_FID_ROTH,dividend core
2026-01-10,SELL,SCHD,5,82.00,0,ME_FID_ROTH,partial sell example
2025-04-10,BUY,JEPI,15,56.20,0,SP_FID_IRA,income
2025-05-02,BUY,VOO,5,474.10,0,ME_RH_TAXABLE,index core
2025-06-03,BUY,QQQ,3,455.00,0,SP_FID_TAXABLE,closed position example
2026-02-15,SELL,QQQ,3,475.00,0,SP_FID_TAXABLE,full sell example
"""

SAMPLE_DIVIDENDS_CSV = """payment_date,ticker,net_amount,account_id,note
2025-06-30,SCHD,12.34,ME_FID_ROTH,actual dividend example
2025-07-08,JEPI,6.82,SP_FID_IRA,monthly dividend example
2025-09-30,SCHD,11.98,ME_FID_ROTH,actual dividend example
2025-12-31,SCHD,13.10,ME_FID_ROTH,actual dividend example
2026-01-08,JEPI,7.05,SP_FID_IRA,monthly dividend example
2026-02-20,QQQ,1.92,SP_FID_TAXABLE,received before full sell
"""

SAMPLE_CASH_EVENTS_CSV = """date,account_id,event_type,amount,cash_label,annual_yield,note
2026-10-07,ME_FID_ROTH,INITIAL_BALANCE,1000.00,SPAXX,0.0349,Starting SPAXX cash balance
2026-10-07,ME_RH_TAXABLE,INITIAL_BALANCE,500.00,Cash,0.0000,Starting brokerage cash balance
2026-10-07,SP_FID_IRA,INITIAL_BALANCE,750.00,SPAXX,0.0349,Starting SPAXX cash balance
2026-10-07,SP_FID_TAXABLE,INITIAL_BALANCE,250.00,Cash,0.0000,Starting brokerage cash balance
"""

# The shipped alert CSV intentionally contains no live triggers.
SAMPLE_PRICE_ALERTS_CSV = """alert_id,ticker,target_price,direction,enabled,note
example_high,AAPL,250,ABOVE,FALSE,Example only; enable to monitor
example_low,MSFT,350,BELOW,FALSE,Example only; enable to monitor
"""

st.set_page_config(
    page_title=APP_TITLE,
    page_icon="💼",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ============================================================
# Styling
# ============================================================


def inject_css() -> None:
    st.markdown(
        """
        <style>
        /* Theme-aware custom UI. Avoid fixed black/white text. */
        :root {
            color-scheme: light dark;
            --hwt-primary: var(--primary-color, #2563eb);
            --hwt-text: var(--text-color, light-dark(#111827, #f9fafb));
            --hwt-bg: var(--background-color, light-dark(#ffffff, #0e1117));
            --hwt-soft-bg: var(--secondary-background-color, light-dark(#f8fafc, #1f2937));
            --hwt-muted: light-dark(#475569, #cbd5e1);
            --hwt-card-bg: light-dark(#ffffff, #111827);
            --hwt-border: light-dark(rgba(15, 23, 42, 0.16), rgba(226, 232, 240, 0.24));
            --hwt-positive: light-dark(#166534, #86efac);
            --hwt-negative: light-dark(#b91c1c, #fca5a5);
            --hwt-dividend: light-dark(#1d4ed8, #93c5fd);
            --hwt-estimated: light-dark(#92400e, #fcd34d);
            --hwt-warning-bg: light-dark(#fffbeb, #451a03);
            --hwt-dividend-bg: light-dark(#eff6ff, #172554);
        }
        html, body, .stApp, [data-testid="stAppViewContainer"], .main {
            color: var(--hwt-text) !important;
            background-color: var(--hwt-bg);
        }
        .main .block-container { padding-top: 1.2rem; padding-bottom: 2rem; }
        @media (max-width: 900px) {
            div[data-testid="stHorizontalBlock"] {
                flex-wrap: wrap !important;
                gap: 0.75rem !important;
            }
            div[data-testid="stHorizontalBlock"] > div[data-testid="column"] {
                flex: 1 1 260px !important;
                min-width: min(100%, 260px) !important;
                max-width: 100% !important;
            }
        }
        @media (max-width: 560px) {
            div[data-testid="stHorizontalBlock"] > div[data-testid="column"] {
                flex-basis: 100% !important;
                min-width: 100% !important;
                width: 100% !important;
            }
        }
        .dashboard-title { color: var(--hwt-text) !important; font-size: 2.05rem; font-weight: 850; line-height: 1.15; letter-spacing: -0.02em; margin-bottom: 0.2rem; }
        .dashboard-subtitle { color: var(--hwt-muted) !important; font-size: 0.96rem; margin-bottom: 1rem; }
        .meta-box { color: var(--hwt-text) !important; border: 1px solid var(--hwt-border); border-radius: 16px; padding: 0.8rem 1rem; background: var(--hwt-soft-bg); margin-bottom: 1rem; font-size: 0.92rem; }
        .meta-box * { color: var(--hwt-text) !important; }
        .version-banner { display: flex; align-items: center; justify-content: space-between; gap: 0.75rem; border: 1px solid light-dark(rgba(29,78,216,0.28), rgba(147,197,253,0.30)); border-radius: 16px; padding: 0.75rem 1rem; background: linear-gradient(135deg, var(--hwt-dividend-bg), var(--hwt-soft-bg)); margin: 0.15rem 0 0.9rem 0; box-shadow: 0 6px 18px rgba(15,23,42,0.06); }
        .version-banner-title { font-weight: 850; color: var(--hwt-text) !important; letter-spacing: -0.01em; }
        .version-banner-meta { color: var(--hwt-muted) !important; font-size: 0.9rem; font-weight: 700; white-space: nowrap; }
        .kpi-card { color: var(--hwt-text) !important; border: 1px solid var(--hwt-border); border-radius: 18px; padding: 1rem 1rem; background: var(--hwt-card-bg); box-shadow: 0 8px 22px rgba(15,23,42,0.08); height: 162px; min-height: 162px; box-sizing: border-box; display: flex; flex-direction: column; justify-content: space-between; margin-bottom: 0.25rem; }
        .kpi-card * { color: inherit; }
        .kpi-row-gap { height: 1.25rem; min-height: 1.25rem; }
        .kpi-label { color: var(--hwt-muted) !important; font-size: 0.80rem; font-weight: 850; text-transform: uppercase; letter-spacing: 0.04em; margin-bottom: 0.45rem; line-height: 1.2; min-height: 1.95rem; }
        .kpi-value { color: var(--hwt-text) !important; font-size: 1.34rem; line-height: 1.18; font-weight: 850; white-space: normal; overflow-wrap: anywhere; }
        .kpi-help { color: var(--hwt-muted) !important; font-size: 0.76rem; margin-top: 0.35rem; line-height: 1.2; min-height: 1.0rem; }
        .positive { color: var(--hwt-positive) !important; }
        .negative { color: var(--hwt-negative) !important; }
        .neutral { color: var(--hwt-text) !important; }
        .blue { color: var(--hwt-dividend) !important; }
        .amber { color: var(--hwt-estimated) !important; }
        .warning-box { color: var(--hwt-text) !important; border-left: 4px solid var(--hwt-estimated); background: var(--hwt-warning-bg); padding: 0.75rem 1rem; border-radius: 12px; margin: 0.6rem 0 1rem 0; }
        .warning-box * { color: var(--hwt-text) !important; }
        .small-note { color: var(--hwt-muted) !important; font-size: 0.86rem; }
        div[data-testid="stMetric"] { color: var(--hwt-text) !important; border: 1px solid var(--hwt-border); border-radius: 16px; padding: 0.75rem 0.9rem; background: var(--hwt-soft-bg); }
        div[data-testid="stMetric"] * { color: var(--hwt-text) !important; }
        div[data-testid="stMetricDelta"] svg { fill: currentColor !important; }
        div[data-testid="stMarkdownContainer"], div[data-testid="stCaptionContainer"], .stMarkdown, .stMarkdown p, .stMarkdown li, .stMarkdown span, .stMarkdown div { color: var(--hwt-text) !important; }
        .stMarkdown h1, .stMarkdown h2, .stMarkdown h3, .stMarkdown h4, .stMarkdown h5, .stMarkdown h6 { color: var(--hwt-text) !important; }
        label, .stSelectbox label, .stMultiSelect label, .stSlider label, .stFileUploader label, .stRadio label, .stCheckbox label { color: var(--hwt-text) !important; }
        div[data-testid="stAlert"] * { color: var(--hwt-text) !important; }
        div[data-testid="stExpander"] * { color: var(--hwt-text); }
        [data-testid="stSidebar"] * { color: var(--hwt-text); }
        [data-testid="stSidebar"] .stCaptionContainer, [data-testid="stSidebar"] small { color: var(--hwt-muted) !important; }
        .hwt-muted-text { color: var(--hwt-muted) !important; }
        .hwt-table-note { color: var(--hwt-muted) !important; font-size: 0.86rem; }
        .hwt-table-wrap {
            width: 100%;
            overflow: auto;
            border: 1px solid var(--hwt-border);
            border-radius: 12px;
            background: var(--hwt-bg);
        }
        table.hwt-table {
            width: 100%;
            border-collapse: collapse;
            font-size: 0.88rem;
            color: var(--hwt-text);
        }
        table.hwt-table th {
            position: sticky;
            top: 0;
            z-index: 2;
            background: var(--hwt-soft-bg);
            color: var(--hwt-text);
            font-weight: 850;
            text-align: left;
            white-space: nowrap;
            padding: 0.55rem 0.65rem;
            border-bottom: 1px solid var(--hwt-border);
        }
        table.hwt-table td {
            color: var(--hwt-text);
            padding: 0.50rem 0.65rem;
            border-bottom: 1px solid var(--hwt-border);
            white-space: nowrap;
            vertical-align: middle;
        }
        table.hwt-table tr:nth-child(even) td { background: color-mix(in srgb, var(--hwt-soft-bg) 55%, transparent); }
        table.hwt-table .hwt-pos { color: #16A34A !important; font-weight: 850; }
        table.hwt-table .hwt-neg { color: #DC2626 !important; font-weight: 850; }
        table.hwt-table .hwt-blue { color: #2563EB !important; font-weight: 850; }
        table.hwt-table .hwt-strong { font-weight: 850; }
        .kpi-value.positive { color: #16A34A !important; }
        .kpi-value.negative { color: #DC2626 !important; }
        .kpi-value.blue { color: #2563EB !important; }
        /* Donut chart labels: shrink with the chart container but keep a readable floor. */
        div[data-testid="stPlotlyChart"] { container-type: inline-size; }
        div[data-testid="stPlotlyChart"] .pielayer text {
            font-size: clamp(8px, 0.95vw, 12px) !important;
            font-size: clamp(8px, 2.2cqw, 12px) !important;
            font-weight: 750 !important;
            text-anchor: middle !important;
        }
        /* Status watchlist: compact, scrollable, and readable on mobile/dark mode. */
        .hwt-alert-wrap { max-height: 575px; margin: 0.45rem 0 0.7rem; }
        .hwt-alert-table { min-width: 1150px; font-size: 0.81rem; font-variant-numeric: tabular-nums; }
        .hwt-alert-table th { padding: 0.60rem 0.55rem; }
        .hwt-alert-table td { padding: 0.52rem 0.55rem; }
        .hwt-alert-table th:first-child { position: sticky; left: 0; z-index: 3; }
        .hwt-alert-table td:first-child { position: sticky; left: 0; z-index: 1; background: var(--hwt-bg) !important; }
        .hwt-alert-table tr:nth-child(even) td:first-child { background: var(--hwt-soft-bg) !important; }
        .hwt-alert-ticker { color: var(--hwt-text) !important; font-weight: 850; }
        .hwt-alert-num { text-align: right; }
        .hwt-alert-bold { font-weight: 850; }
        .hwt-alert-muted { color: var(--hwt-muted) !important; font-size: 0.78rem; }
        .hwt-alert-badge { display: inline-block; padding: 0.19rem 0.46rem; border-radius: 999px; font-size: 0.73rem; line-height: 1.35; font-weight: 800; white-space: nowrap; border: 1px solid var(--hwt-border); }
        .hwt-alert-table .hwt-alert-badge.hwt-alert-hit { color: var(--hwt-positive) !important; background: color-mix(in srgb, var(--hwt-positive) 13%, transparent); }
        .hwt-alert-table .hwt-alert-badge.hwt-alert-near { color: var(--hwt-estimated) !important; background: color-mix(in srgb, var(--hwt-estimated) 12%, transparent); }
        .hwt-alert-table .hwt-alert-badge.hwt-alert-error { color: var(--hwt-negative) !important; background: color-mix(in srgb, var(--hwt-negative) 10%, transparent); }
        .hwt-alert-table .hwt-alert-badge.hwt-alert-waiting, .hwt-alert-table .hwt-alert-badge.hwt-alert-quiet { color: var(--hwt-muted) !important; }
        .hwt-alert-hit-text { color: var(--hwt-positive) !important; font-weight: 850; }
        .hwt-alert-near-text { color: var(--hwt-estimated) !important; font-weight: 850; }
        .hwt-alert-condition { font-weight: 700; }
        @media (max-width: 560px) { .hwt-alert-table { font-size: 0.78rem; } }
        </style>
        """,
        unsafe_allow_html=True,
    )

# ============================================================
# Generic helpers
# ============================================================


def fmt_currency(value: Any, decimals: int = 2) -> str:
    if value is None or pd.isna(value):
        return "N/A"
    try:
        return f"${float(value):,.{decimals}f}"
    except Exception:
        return "N/A"


def fmt_number(value: Any, decimals: int = 2) -> str:
    if value is None or pd.isna(value):
        return "N/A"
    try:
        return f"{float(value):,.{decimals}f}"
    except Exception:
        return "N/A"


def fmt_pct(value: Any, decimals: int = 2, signed: bool = True) -> str:
    if value is None or pd.isna(value):
        return "N/A"
    try:
        sign = "+" if signed and float(value) > 0 else ""
        return f"{sign}{float(value) * 100:.{decimals}f}%"
    except Exception:
        return "N/A"


def fmt_currency_with_pct(value: Any, pct_value: Any, decimals: int = 2, signed: bool = True) -> str:
    base = fmt_currency(value, decimals=decimals)
    if pct_value is None or pd.isna(pct_value):
        return base
    return f"{base} ({fmt_pct(pct_value, 2, signed)})"


def fmt_date(value: Any) -> str:
    if value is None or pd.isna(value):
        return "Unknown"
    try:
        return pd.to_datetime(value).strftime("%Y-%m-%d")
    except Exception:
        return "Unknown"


def now_et_str() -> str:
    return datetime.now(ET).strftime("%Y-%m-%d %H:%M ET")


def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or pd.isna(value):
            return default
        return float(value)
    except Exception:
        return default


def _is_blank_like(value: Any) -> bool:
    if value is None:
        return True
    try:
        if pd.isna(value):
            return True
    except Exception:
        pass
    text = str(value).strip()
    return text == "" or text.lower() in {"nan", "none", "nat", "<na>"}


def drop_fully_empty_rows(df: pd.DataFrame) -> pd.DataFrame:
    if df is None:
        return pd.DataFrame()
    if df.empty:
        return df.copy()
    out = df.copy()
    non_empty_mask = out.apply(lambda row: any(not _is_blank_like(v) for v in row), axis=1)
    return out.loc[non_empty_mask].reset_index(drop=True)


def to_csv_bytes(df: pd.DataFrame) -> bytes:
    return drop_fully_empty_rows(df).to_csv(index=False).encode("utf-8-sig")


def clean_id(value: Any, default: str = "DEFAULT") -> str:
    text = str(value).strip().upper() if not _is_blank_like(value) else default
    text = "_".join(text.replace("/", " ").replace("-", " ").split())
    return text or default


def standardize_columns(df: pd.DataFrame) -> pd.DataFrame:
    out = drop_fully_empty_rows(df).copy()
    out.columns = [str(c).strip().lower() for c in out.columns]
    return out


def add_quality_issue(issues: List[Dict[str, Any]], severity: str, row: Any, column: str, raw_value: Any, issue: str) -> None:
    issues.append({
        "Severity": severity,
        "Row": row,
        "Column": column,
        "Raw Value": "" if raw_value is None else str(raw_value),
        "Issue": issue,
    })

# ============================================================
# File loading
# ============================================================


def find_csv(filename: str) -> Optional[Path]:
    candidates = [BASE_DIR / filename, Path.cwd() / filename]
    for path in candidates:
        if path.exists() and path.is_file():
            return path
    return None


def csv_signature(path: Path) -> str:
    try:
        stat = path.stat()
        return f"{path.resolve()}::{stat.st_mtime_ns}::{stat.st_size}"
    except Exception:
        return "missing"


def read_csv_path(path: Path) -> pd.DataFrame:
    return drop_fully_empty_rows(pd.read_csv(path))


def embedded_sample_df(kind: str) -> pd.DataFrame:
    if kind == "accounts":
        return drop_fully_empty_rows(pd.read_csv(io.StringIO(SAMPLE_ACCOUNTS_CSV)))
    if kind == "portfolio":
        return drop_fully_empty_rows(pd.read_csv(io.StringIO(SAMPLE_PORTFOLIO_CSV)))
    if kind == "dividends":
        return drop_fully_empty_rows(pd.read_csv(io.StringIO(SAMPLE_DIVIDENDS_CSV)))
    if kind == "cash_events":
        return drop_fully_empty_rows(pd.read_csv(io.StringIO(SAMPLE_CASH_EVENTS_CSV)))
    if kind == "price_alerts":
        return drop_fully_empty_rows(pd.read_csv(io.StringIO(SAMPLE_PRICE_ALERTS_CSV)))
    raise ValueError(kind)


def load_default_csv(filename: str, sample_filename: str, kind: str) -> Tuple[pd.DataFrame, str, str, str]:
    path = find_csv(filename)
    if path is not None:
        try:
            return read_csv_path(path), f"{filename} ({path})", f"{kind}_file", csv_signature(path)
        except Exception as exc:
            st.warning(f"{filename} could not be read. Falling back to sample data. Error: {exc}")
    sample_path = find_csv(sample_filename)
    if sample_path is not None:
        try:
            return read_csv_path(sample_path), f"{sample_filename} ({sample_path})", f"sample_{kind}_file", csv_signature(sample_path)
        except Exception as exc:
            st.warning(f"{sample_filename} could not be read. Falling back to embedded sample data. Error: {exc}")
    return embedded_sample_df(kind), f"embedded {sample_filename}", f"embedded_sample_{kind}", f"embedded::{kind}"


def load_file_into_session(kind: str) -> None:
    if kind == "accounts":
        df, source, source_type, sig = load_default_csv(ACCOUNTS_CSV_NAME, SAMPLE_ACCOUNTS_CSV_NAME, "accounts")
        st.session_state.accounts_df = df
        st.session_state.accounts_source = source
        st.session_state.accounts_source_type = source_type
        st.session_state.accounts_signature = sig
    elif kind == "portfolio":
        df, source, source_type, sig = load_default_csv(PORTFOLIO_CSV_NAME, SAMPLE_PORTFOLIO_CSV_NAME, "portfolio")
        st.session_state.portfolio_df = df
        st.session_state.portfolio_source = source
        st.session_state.portfolio_source_type = source_type
        st.session_state.portfolio_signature = sig
    elif kind == "dividends":
        df, source, source_type, sig = load_default_csv(DIVIDENDS_CSV_NAME, SAMPLE_DIVIDENDS_CSV_NAME, "dividends")
        st.session_state.dividends_df = df
        st.session_state.dividends_source = source
        st.session_state.dividends_source_type = source_type
        st.session_state.dividends_signature = sig
    elif kind == "cash_events":
        df, source, source_type, sig = load_default_csv(CASH_EVENTS_CSV_NAME, SAMPLE_CASH_EVENTS_CSV_NAME, "cash_events")
        st.session_state.cash_events_df = df
        st.session_state.cash_events_source = source
        st.session_state.cash_events_source_type = source_type
        st.session_state.cash_events_signature = sig
    elif kind == "price_alerts":
        df, source, source_type, sig = load_default_csv(PRICE_ALERTS_CSV_NAME, SAMPLE_PRICE_ALERTS_CSV_NAME, "price_alerts")
        st.session_state.price_alerts_df = df
        st.session_state.price_alerts_source = source
        st.session_state.price_alerts_source_type = source_type
        st.session_state.price_alerts_signature = sig


def initialize_session_state() -> None:
    for kind in ["accounts", "portfolio", "dividends", "cash_events", "price_alerts"]:
        key = {
            "accounts": "accounts_df",
            "portfolio": "portfolio_df",
            "dividends": "dividends_df",
            "cash_events": "cash_events_df",
            "price_alerts": "price_alerts_df",
        }[kind]
        if key not in st.session_state:
            load_file_into_session(kind)

# ============================================================
# Normalization and validation
# ============================================================


def normalize_accounts(df: pd.DataFrame) -> pd.DataFrame:
    out = standardize_columns(df)
    for col, default in ACCOUNT_OPTIONAL_DEFAULTS.items():
        if col not in out.columns:
            out[col] = default
    for col in ACCOUNT_REQUIRED_COLUMNS:
        if col not in out.columns:
            out[col] = np.nan
    out = out[ACCOUNT_COLUMNS].copy()
    out["account_id"] = out["account_id"].map(clean_id)
    out["owner"] = out["owner"].astype("string").fillna("Unknown").str.strip().replace("", "Unknown")
    out["account_name"] = out["account_name"].astype("string").fillna("").str.strip()
    out["account_name"] = np.where(out["account_name"].astype(str).str.strip() == "", out["account_id"], out["account_name"])
    for col in ["broker", "account_type", "tax_bucket", "currency", "note"]:
        out[col] = out[col].astype("string").fillna(ACCOUNT_OPTIONAL_DEFAULTS.get(col, "")).str.strip()
    out["currency"] = out["currency"].replace("", "USD").str.upper()
    out["broker"] = out["broker"].replace("", "Unknown")
    out["account_type"] = out["account_type"].replace("", "Unknown")
    out["tax_bucket"] = out["tax_bucket"].replace("", "Unclassified")
    out["is_active"] = out["is_active"].astype(str).str.strip().str.upper().isin(["TRUE", "1", "YES", "Y", "ACTIVE"])
    return drop_fully_empty_rows(out)


def validate_accounts(df: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    issues: List[Dict[str, Any]] = []
    df = drop_fully_empty_rows(df)
    if df is None or df.empty:
        add_quality_issue(issues, "Error", "ACCOUNTS_ALL", "accounts.csv", "", "accounts.csv is empty.")
        empty = pd.DataFrame(columns=["row_id"] + ACCOUNT_COLUMNS)
        return empty, pd.DataFrame(issues), pd.Series(dtype=bool)
    original_cols = [str(c).strip().lower() for c in df.columns]
    for col in ACCOUNT_REQUIRED_COLUMNS:
        if col not in original_cols:
            add_quality_issue(issues, "Error", "ACCOUNTS_ALL", col, "Missing", f"accounts.csv: required column '{col}' is missing.")
    clean = normalize_accounts(df)
    clean.insert(0, "row_id", range(1, len(clean) + 1))
    valid_mask = pd.Series(True, index=clean.index)
    for idx, row in clean.iterrows():
        row_no = row["row_id"]
        if _is_blank_like(row["account_id"]):
            add_quality_issue(issues, "Error", row_no, "account_id", row["account_id"], "accounts.csv: account_id is missing.")
            valid_mask.loc[idx] = False
        if _is_blank_like(row["owner"]):
            add_quality_issue(issues, "Error", row_no, "owner", row["owner"], "accounts.csv: owner is missing.")
            valid_mask.loc[idx] = False
        if _is_blank_like(row["account_name"]):
            add_quality_issue(issues, "Warning", row_no, "account_name", row["account_name"], "accounts.csv: account_name is blank. account_id will be displayed.")
        if str(row["currency"]).upper() != "USD":
            add_quality_issue(issues, "Warning", row_no, "currency", row["currency"], "This version assumes USD-denominated security data.")
    duplicated = clean.duplicated(subset=["account_id"], keep=False)
    if duplicated.any():
        for _, row in clean.loc[duplicated].iterrows():
            add_quality_issue(issues, "Error", row["row_id"], "account_id", row["account_id"], "accounts.csv: duplicate account_id.")
            valid_mask.loc[row.name] = False
    if any(col not in original_cols for col in ACCOUNT_REQUIRED_COLUMNS):
        valid_mask[:] = False
    return clean, pd.DataFrame(issues), valid_mask


def account_lookup(accounts: pd.DataFrame) -> Dict[str, Dict[str, Any]]:
    if accounts is None or accounts.empty:
        return {}
    data = accounts.copy()
    data["account_id"] = data["account_id"].map(clean_id)
    return data.set_index("account_id").to_dict(orient="index")


def enrich_with_accounts(df: pd.DataFrame, accounts: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return df.copy() if df is not None else pd.DataFrame()
    out = df.copy()
    meta_cols = ["account_id", "owner", "account_name", "broker", "account_type", "tax_bucket", "currency", "is_active"]
    meta = accounts[meta_cols].copy() if accounts is not None and not accounts.empty else pd.DataFrame(columns=meta_cols)
    if "account_id" not in out.columns:
        out["account_id"] = "DEFAULT"
    out["account_id"] = out["account_id"].map(clean_id)
    out = out.merge(meta, on="account_id", how="left")
    out["owner"] = out["owner"].fillna("Unmapped")
    out["account_name"] = out["account_name"].fillna(out["account_id"])
    out["broker"] = out["broker"].fillna("Unknown")
    out["account_type"] = out["account_type"].fillna("Unknown")
    out["tax_bucket"] = out["tax_bucket"].fillna("Unclassified")
    out["currency"] = out["currency"].fillna("USD")
    out["is_active"] = out["is_active"].fillna(True)
    return out


def migrate_transaction_schema(df: pd.DataFrame) -> Tuple[pd.DataFrame, bool]:
    out = standardize_columns(df)
    migrated = False
    if "purchase_date" in out.columns and "transaction_date" not in out.columns:
        out = out.rename(columns={"purchase_date": "transaction_date"})
        migrated = True
    if "buy_price" in out.columns and "price" not in out.columns:
        out = out.rename(columns={"buy_price": "price"})
        migrated = True
    if "account" in out.columns and "account_id" not in out.columns:
        out["account_id"] = out["account"].map(clean_id)
        migrated = True
    if "transaction_type" not in out.columns and {"transaction_date", "ticker", "shares", "price"}.issubset(set(out.columns)):
        out["transaction_type"] = "BUY"
        migrated = True
    for col, default in TX_OPTIONAL_DEFAULTS.items():
        if col not in out.columns:
            out[col] = default
    for col in TX_REQUIRED_COLUMNS:
        if col not in out.columns:
            out[col] = np.nan
    return out[TX_COLUMNS].copy(), migrated


def clean_and_validate_transactions(df: pd.DataFrame, known_account_ids: Iterable[str]) -> Tuple[pd.DataFrame, pd.DataFrame, pd.Series, bool]:
    issues: List[Dict[str, Any]] = []
    df = drop_fully_empty_rows(df)
    known_accounts = {clean_id(a) for a in known_account_ids if not _is_blank_like(a)}
    if df is None or df.empty:
        add_quality_issue(issues, "Error", "TRANSACTIONS_ALL", "portfolio.csv", "", "portfolio.csv is empty.")
        empty = pd.DataFrame(columns=["row_id"] + TX_COLUMNS)
        return empty, pd.DataFrame(issues), pd.Series(dtype=bool), False
    original_cols = [str(c).strip().lower() for c in df.columns]
    has_new = all(c in original_cols for c in TX_REQUIRED_COLUMNS)
    has_legacy = all(c in original_cols for c in LEGACY_TX_REQUIRED_COLUMNS)
    if not has_new and not has_legacy:
        for col in TX_REQUIRED_COLUMNS:
            if col not in original_cols:
                add_quality_issue(issues, "Error", "TRANSACTIONS_ALL", col, "Missing", f"portfolio.csv: required column '{col}' is missing.")
    clean, migrated = migrate_transaction_schema(df)
    clean.insert(0, "row_id", range(1, len(clean) + 1))
    if migrated:
        add_quality_issue(issues, "Info", "TRANSACTIONS_ALL", "schema", "legacy/account", "portfolio.csv was migrated to transaction/account_id schema in session.")
    clean["account_id"] = clean["account_id"].map(clean_id)
    clean["ticker"] = clean["ticker"].astype("string").fillna("").str.strip().str.upper()
    clean["transaction_type"] = clean["transaction_type"].astype("string").fillna("").str.strip().str.upper()
    clean["note"] = clean["note"].astype("string").fillna("")
    raw_dates = clean["transaction_date"].copy()
    clean["transaction_date"] = pd.to_datetime(clean["transaction_date"], errors="coerce").dt.date
    for col in ["shares", "price", "fee"]:
        clean[col] = pd.to_numeric(clean[col], errors="coerce")
    valid_mask = pd.Series(True, index=clean.index)
    for idx, row in clean.iterrows():
        row_no = row["row_id"]
        if _is_blank_like(row["account_id"]):
            add_quality_issue(issues, "Error", row_no, "account_id", row["account_id"], "portfolio.csv: account_id is missing.")
            valid_mask.loc[idx] = False
        elif known_accounts and row["account_id"] not in known_accounts:
            add_quality_issue(issues, "Error", row_no, "account_id", row["account_id"], "portfolio.csv: account_id is not registered in accounts.csv. Row is still displayed but should be fixed.")
        if row["ticker"] == "" or pd.isna(row["ticker"]):
            add_quality_issue(issues, "Error", row_no, "ticker", row["ticker"], "portfolio.csv: ticker is missing.")
            valid_mask.loc[idx] = False
        if row["transaction_type"] not in TRANSACTION_TYPES:
            add_quality_issue(issues, "Error", row_no, "transaction_type", row["transaction_type"], "transaction_type must be BUY or SELL.")
            valid_mask.loc[idx] = False
        if pd.isna(row["transaction_date"]):
            add_quality_issue(issues, "Error", row_no, "transaction_date", raw_dates.loc[idx], "transaction_date format is invalid. Expected YYYY-MM-DD.")
            valid_mask.loc[idx] = False
        elif row["transaction_date"] > TODAY:
            add_quality_issue(issues, "Warning", row_no, "transaction_date", row["transaction_date"], "Transaction date is in the future.")
        if pd.isna(row["shares"]):
            add_quality_issue(issues, "Error", row_no, "shares", row["shares"], "shares must be numeric.")
            valid_mask.loc[idx] = False
        elif row["shares"] <= 0:
            add_quality_issue(issues, "Error", row_no, "shares", row["shares"], "shares must be greater than 0. Use transaction_type=SELL for sales.")
            valid_mask.loc[idx] = False
        if pd.isna(row["price"]):
            add_quality_issue(issues, "Error", row_no, "price", row["price"], "price must be numeric.")
            valid_mask.loc[idx] = False
        elif row["price"] <= 0:
            add_quality_issue(issues, "Error", row_no, "price", row["price"], "price must be greater than 0.")
            valid_mask.loc[idx] = False
        if pd.isna(row["fee"]):
            clean.loc[idx, "fee"] = 0.0
        elif row["fee"] < 0:
            add_quality_issue(issues, "Warning", row_no, "fee", row["fee"], "fee is negative. Check if intentional.")
    duplicate_cols = ["transaction_date", "transaction_type", "ticker", "shares", "price", "fee", "account_id", "note"]
    duplicated = clean.duplicated(subset=duplicate_cols, keep=False)
    for _, row in clean.loc[duplicated].iterrows():
        add_quality_issue(issues, "Warning", row["row_id"], "duplicate row", row["ticker"], "Potential duplicate transaction row.")
    available: Dict[Tuple[str, str], float] = defaultdict(float)
    sorted_rows = clean.loc[valid_mask].sort_values(["account_id", "ticker", "transaction_date", "row_id"])
    for idx, row in sorted_rows.iterrows():
        key = (str(row["account_id"]), str(row["ticker"]))
        shares = safe_float(row["shares"])
        if row["transaction_type"] == "BUY":
            available[key] += shares
        elif row["transaction_type"] == "SELL":
            if shares > available[key] + 1e-9:
                add_quality_issue(issues, "Error", row["row_id"], "shares", row["shares"], f"SELL exceeds available shares for {key[1]} in account_id {key[0]}. Available before this row: {available[key]:,.6f}.")
                valid_mask.loc[idx] = False
            else:
                available[key] -= shares
    return clean, pd.DataFrame(issues), valid_mask, migrated


def migrate_dividend_schema(df: pd.DataFrame) -> Tuple[pd.DataFrame, bool]:
    out = standardize_columns(df)
    migrated = False
    if "account" in out.columns and "account_id" not in out.columns:
        out["account_id"] = out["account"].map(clean_id)
        migrated = True
    for col, default in DIV_OPTIONAL_DEFAULTS.items():
        if col not in out.columns:
            out[col] = default
    for col in DIV_REQUIRED_COLUMNS:
        if col not in out.columns:
            out[col] = np.nan
    return out[DIV_COLUMNS].copy(), migrated


def clean_and_validate_dividends(df: pd.DataFrame, known_account_ids: Iterable[str], known_tickers: Iterable[str]) -> Tuple[pd.DataFrame, pd.DataFrame, pd.Series, bool]:
    issues: List[Dict[str, Any]] = []
    df = drop_fully_empty_rows(df)
    known_accounts = {clean_id(a) for a in known_account_ids if not _is_blank_like(a)}
    known_ticker_set = {str(t).upper() for t in known_tickers if not _is_blank_like(t)}
    if df is None or df.empty:
        empty = pd.DataFrame(columns=["row_id"] + DIV_COLUMNS)
        return empty, pd.DataFrame(issues), pd.Series(dtype=bool), False
    original_cols = [str(c).strip().lower() for c in df.columns]
    for col in DIV_REQUIRED_COLUMNS:
        if col not in original_cols and not (col == "account_id" and "account" in original_cols):
            add_quality_issue(issues, "Error", "DIVIDENDS_ALL", col, "Missing", f"dividends.csv: required column '{col}' is missing.")
    clean, migrated = migrate_dividend_schema(df)
    clean.insert(0, "row_id", range(1, len(clean) + 1))
    if migrated:
        add_quality_issue(issues, "Info", "DIVIDENDS_ALL", "schema", "legacy/account", "dividends.csv account column was migrated to account_id in session.")
    clean["account_id"] = clean["account_id"].map(clean_id)
    clean["ticker"] = clean["ticker"].astype("string").fillna("").str.strip().str.upper()
    clean["note"] = clean["note"].astype("string").fillna("")
    raw_dates = clean["payment_date"].copy()
    clean["payment_date"] = pd.to_datetime(clean["payment_date"], errors="coerce").dt.date
    clean["net_amount"] = pd.to_numeric(clean["net_amount"], errors="coerce")
    valid_mask = pd.Series(True, index=clean.index)
    for idx, row in clean.iterrows():
        row_no = row["row_id"]
        if _is_blank_like(row["account_id"]):
            add_quality_issue(issues, "Error", row_no, "dividend.account_id", row["account_id"], "dividends.csv: account_id is missing.")
            valid_mask.loc[idx] = False
        elif known_accounts and row["account_id"] not in known_accounts:
            add_quality_issue(issues, "Error", row_no, "dividend.account_id", row["account_id"], "dividends.csv: account_id is not registered in accounts.csv.")
        if row["ticker"] == "" or pd.isna(row["ticker"]):
            add_quality_issue(issues, "Error", row_no, "dividend.ticker", row["ticker"], "dividends.csv: ticker is missing.")
            valid_mask.loc[idx] = False
        elif known_ticker_set and row["ticker"] not in known_ticker_set:
            add_quality_issue(issues, "Warning", row_no, "dividend.ticker", row["ticker"], "dividends.csv: ticker does not exist in current transaction ledger.")
        if pd.isna(row["payment_date"]):
            add_quality_issue(issues, "Error", row_no, "dividend.payment_date", raw_dates.loc[idx], "payment_date format is invalid. Expected YYYY-MM-DD.")
            valid_mask.loc[idx] = False
        elif row["payment_date"] > TODAY:
            add_quality_issue(issues, "Warning", row_no, "dividend.payment_date", row["payment_date"], "payment_date is in the future.")
        if pd.isna(row["net_amount"]):
            add_quality_issue(issues, "Error", row_no, "dividend.net_amount", row["net_amount"], "net_amount must be numeric.")
            valid_mask.loc[idx] = False
        elif row["net_amount"] < 0:
            add_quality_issue(issues, "Warning", row_no, "dividend.net_amount", row["net_amount"], "net_amount is negative. Check if reversal/correction.")
        elif row["net_amount"] == 0:
            add_quality_issue(issues, "Warning", row_no, "dividend.net_amount", row["net_amount"], "net_amount is zero. Verify intentional.")
    duplicate_cols = ["payment_date", "ticker", "net_amount", "account_id", "note"]
    duplicated = clean.duplicated(subset=duplicate_cols, keep=False)
    for _, row in clean.loc[duplicated].iterrows():
        add_quality_issue(issues, "Warning", row["row_id"], "dividend.duplicate row", row["ticker"], "Potential duplicate dividend payment row.")
    return clean, pd.DataFrame(issues), valid_mask, migrated


def migrate_cash_event_schema(df: pd.DataFrame) -> Tuple[pd.DataFrame, bool]:
    out = standardize_columns(df)
    migrated = False
    if "as_of" in out.columns and "date" not in out.columns:
        out = out.rename(columns={"as_of": "date"})
        migrated = True
    if "account" in out.columns and "account_id" not in out.columns:
        out["account_id"] = out["account"].map(clean_id)
        migrated = True
    if "type" in out.columns and "event_type" not in out.columns:
        out = out.rename(columns={"type": "event_type"})
        migrated = True
    if "yield" in out.columns and "annual_yield" not in out.columns:
        out = out.rename(columns={"yield": "annual_yield"})
        migrated = True
    for col, default in CASH_OPTIONAL_DEFAULTS.items():
        if col not in out.columns:
            out[col] = default
    for col in CASH_REQUIRED_COLUMNS:
        if col not in out.columns:
            out[col] = np.nan
    return out[CASH_COLUMNS].copy(), migrated


def normalize_annual_yield(value: Any) -> float:
    val = safe_float(value, 0.0)
    # Accept either 0.0349 or 3.49 for 3.49%.
    if val > 1.0:
        val = val / 100.0
    return val


def clean_and_validate_cash_events(df: pd.DataFrame, known_account_ids: Iterable[str]) -> Tuple[pd.DataFrame, pd.DataFrame, pd.Series, bool]:
    issues: List[Dict[str, Any]] = []
    df = drop_fully_empty_rows(df)
    known_accounts = {clean_id(a) for a in known_account_ids if not _is_blank_like(a)}
    if df is None or df.empty:
        empty = pd.DataFrame(columns=["row_id"] + CASH_COLUMNS)
        return empty, pd.DataFrame(issues), pd.Series(dtype=bool), False
    original_cols = [str(c).strip().lower() for c in df.columns]
    for col in CASH_REQUIRED_COLUMNS:
        if col not in original_cols and not (col == "account_id" and "account" in original_cols):
            add_quality_issue(issues, "Error", "CASH_EVENTS_ALL", col, "Missing", f"cash_events.csv: required column '{col}' is missing.")
    clean, migrated = migrate_cash_event_schema(df)
    clean.insert(0, "row_id", range(1, len(clean) + 1))
    if migrated:
        add_quality_issue(issues, "Info", "CASH_EVENTS_ALL", "schema", "legacy", "cash_events.csv was migrated to the current cash event schema in session.")
    clean["account_id"] = clean["account_id"].map(clean_id)
    clean["event_type"] = clean["event_type"].astype("string").fillna("").str.strip().str.upper()
    clean["cash_label"] = clean["cash_label"].astype("string").fillna("Cash").str.strip().replace("", "Cash")
    clean["note"] = clean["note"].astype("string").fillna("")
    raw_dates = clean["date"].copy()
    clean["date"] = pd.to_datetime(clean["date"], errors="coerce").dt.date
    clean["amount"] = pd.to_numeric(clean["amount"], errors="coerce")
    clean["annual_yield"] = clean["annual_yield"].map(normalize_annual_yield)
    valid_mask = pd.Series(True, index=clean.index)
    for idx, row in clean.iterrows():
        row_no = row["row_id"]
        if _is_blank_like(row["account_id"]):
            add_quality_issue(issues, "Error", row_no, "cash.account_id", row["account_id"], "cash_events.csv: account_id is missing.")
            valid_mask.loc[idx] = False
        elif known_accounts and row["account_id"] not in known_accounts:
            add_quality_issue(issues, "Error", row_no, "cash.account_id", row["account_id"], "cash_events.csv: account_id is not registered in accounts.csv.")
        if row["event_type"] not in CASH_EVENT_TYPES:
            add_quality_issue(issues, "Error", row_no, "cash.event_type", row["event_type"], f"event_type must be one of {', '.join(CASH_EVENT_TYPES)}.")
            valid_mask.loc[idx] = False
        if pd.isna(row["date"]):
            add_quality_issue(issues, "Error", row_no, "cash.date", raw_dates.loc[idx], "date format is invalid. Expected YYYY-MM-DD.")
            valid_mask.loc[idx] = False
        elif row["date"] > TODAY:
            add_quality_issue(issues, "Warning", row_no, "cash.date", row["date"], "Cash event date is in the future.")
        if pd.isna(row["amount"]):
            add_quality_issue(issues, "Error", row_no, "cash.amount", row["amount"], "amount must be numeric.")
            valid_mask.loc[idx] = False
        elif row["event_type"] in {"INITIAL_BALANCE", "CONTRIBUTION", "WITHDRAWAL", "INTEREST"} and row["amount"] < 0:
            add_quality_issue(issues, "Warning", row_no, "cash.amount", row["amount"], "Use positive amount for INITIAL_BALANCE, CONTRIBUTION, WITHDRAWAL, and INTEREST. WITHDRAWAL is subtracted automatically.")
        if safe_float(row["annual_yield"], 0.0) < 0:
            add_quality_issue(issues, "Warning", row_no, "cash.annual_yield", row["annual_yield"], "annual_yield is negative. Verify intentional.")
    duplicate_cols = ["date", "account_id", "event_type", "amount", "cash_label", "note"]
    duplicated = clean.duplicated(subset=duplicate_cols, keep=False)
    for _, row in clean.loc[duplicated].iterrows():
        add_quality_issue(issues, "Warning", row["row_id"], "cash.duplicate row", row["account_id"], "Potential duplicate cash event row.")
    return clean, pd.DataFrame(issues), valid_mask, migrated

# ============================================================
# Target price alerts: CSV validation and independent price monitoring
# ============================================================


def _parse_alert_enabled(value: Any) -> Optional[bool]:
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if _is_blank_like(value):
        return True
    normalized = str(value).strip().upper()
    if normalized in {"TRUE", "YES", "Y", "1", "ON"}:
        return True
    if normalized in {"FALSE", "NO", "N", "0", "OFF"}:
        return False
    return None


def normalize_price_alerts(raw: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Validate user CSV; invalid rows cannot trigger an alert.

    'direction' accepts ABOVE (>= target) or BELOW (<= target).
    An omitted alert_id is derived deterministically from ticker/direction/target.
    """
    issues: List[Dict[str, Any]] = []
    if raw is None or raw.empty:
        return pd.DataFrame(columns=PRICE_ALERT_COLUMNS + ["rule_key"]), pd.DataFrame(columns=["Severity", "Row", "Column", "Raw Value", "Issue"])

    frame = standardize_columns(raw)
    missing = [col for col in PRICE_ALERT_REQUIRED_COLUMNS if col not in frame.columns]
    if missing:
        for name in missing:
            add_quality_issue(issues, "Error", "ALL", name, "Missing", f"price_alerts.csv requires the '{name}' column.")
        return pd.DataFrame(columns=PRICE_ALERT_COLUMNS + ["rule_key"]), pd.DataFrame(issues)

    for name, default in PRICE_ALERT_OPTIONAL_DEFAULTS.items():
        if name not in frame:
            frame[name] = default
    frame = frame[PRICE_ALERT_COLUMNS].copy()
    valid: List[Dict[str, Any]] = []
    used_ids: set[str] = set()
    for i, row in frame.iterrows():
        row_num = i + 2  # CSV header is row 1.
        ticker = "" if _is_blank_like(row["ticker"]) else str(row["ticker"]).strip().upper()
        direction = "" if _is_blank_like(row["direction"]) else str(row["direction"]).strip().upper()
        target = pd.to_numeric(row["target_price"], errors="coerce")
        enabled = _parse_alert_enabled(row["enabled"])
        explicit_id = "" if _is_blank_like(row["alert_id"]) else str(row["alert_id"]).strip()
        problem = None
        if not ALERT_TICKER_PATTERN.fullmatch(ticker):
            problem = ("ticker", ticker, "Invalid ticker symbol.")
        elif not np.isfinite(target) or float(target) <= 0:
            problem = ("target_price", row["target_price"], "Target price must be a finite positive number.")
        elif direction not in ALERT_DIRECTIONS:
            problem = ("direction", direction, "Direction must be ABOVE or BELOW.")
        elif enabled is None:
            problem = ("enabled", row["enabled"], "Use TRUE or FALSE for enabled.")
        if problem:
            add_quality_issue(issues, "Error", row_num, *problem)
            continue
        # An empty ID uses ticker+direction+target. Duplicate IDs are rejected.
        alert_id = explicit_id or f"{ticker}|{direction}|{float(target):.8f}"
        if alert_id in used_ids:
            add_quality_issue(issues, "Error", row_num, "alert_id", alert_id, "Duplicate alert_id; each active rule must have a unique ID.")
            continue
        used_ids.add(alert_id)
        signature = hashlib.sha256(f"{alert_id}|{ticker}|{direction}|{float(target):.8f}".encode("utf-8")).hexdigest()[:24]
        valid.append({
            "alert_id": alert_id,
            "ticker": ticker,
            "target_price": float(target),
            "direction": direction,
            "enabled": bool(enabled),
            "note": "" if _is_blank_like(row["note"]) else str(row["note"]).strip(),
            "rule_key": signature,
        })
    return pd.DataFrame(valid, columns=PRICE_ALERT_COLUMNS + ["rule_key"]), pd.DataFrame(issues, columns=["Severity", "Row", "Column", "Raw Value", "Issue"])


def evaluate_price_alerts(
    rules: pd.DataFrame,
    quotes: Dict[str, Dict[str, Any]],
    previous_state: Optional[Dict[str, Dict[str, Any]]] = None,
    checked_at: Optional[str] = None,
) -> Tuple[pd.DataFrame, Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
    """Pure edge-trigger evaluator: notify on first reach, rearm after exit.

    Quote failures never rearm and never trigger alerts. The state key includes
    rule parameters, so modifying the threshold starts a new monitoring rule.
    """
    stamp = checked_at or now_et_str()
    prior = previous_state or {}
    next_state: Dict[str, Dict[str, Any]] = {}
    rows: List[Dict[str, Any]] = []
    triggers: List[Dict[str, Any]] = []
    for _, rule in rules.iterrows():
        key = str(rule["rule_key"])
        old = dict(prior.get(key, {}))
        latched = bool(old.get("latched", False))
        ticker = str(rule["ticker"])
        target = float(rule["target_price"])
        direction = str(rule["direction"])
        enabled = bool(rule["enabled"])
        quote = quotes.get(ticker, {}) if enabled else {}
        raw_price = quote.get("price")
        try:
            price = float(raw_price)
        except (TypeError, ValueError):
            price = float("nan")
        currency = str(quote.get("currency", "USD") or "USD").upper()
        good_price = math.isfinite(price) and price > 0 and currency == "USD" and bool(quote.get("alert_eligible", True)) and not quote.get("error")
        status = "Disabled" if not enabled else "Price unavailable"
        if enabled and good_price:
            reached = price >= target if direction == "ABOVE" else price <= target
            if reached and not latched:
                status = "Triggered"
                old["last_triggered_at"] = stamp
                triggers.append({
                    "Ticker": ticker, "Direction": direction,
                    "Target Price": target, "Current Price": price,
                    "Triggered At": stamp, "Alert ID": str(rule["alert_id"]),
                    "Quote Session": str(quote.get("session", "")), "Quote Time (ET)": str(quote.get("quote_time", "")),
                    "Note": str(rule["note"]),
                })
            elif reached:
                status = "Reached (already notified)"
            else:
                status = "Waiting"
            old["latched"] = reached
        elif enabled and currency != "USD":
            status = f"Currency mismatch ({currency})"
        # No reliable quote: retain the previous latch state to avoid false rearming.
        old["last_checked_at"] = stamp if enabled else old.get("last_checked_at", "")
        next_state[key] = old
        rows.append({
            "Alert ID": str(rule["alert_id"]), "Ticker": ticker,
            "Direction": direction, "Target Price": target,
            "Current Price": price if good_price else float("nan"),
            "Status": status, "Last Checked": stamp if enabled else "Not monitored",
            "Note": str(rule["note"]),
            "Rule Key": key,
            # as_of identifies when yfinance lookup ran, not the actual exchange trade time.
            "Price Fetched At": str(quote.get("as_of", "") or "") if enabled else "",
            "Quote Session": str(quote.get("session", "") or ""),
            "Quote Time (ET)": str(quote.get("quote_time", "") or ""),
            "Quote Source": str(quote.get("source", "") or ""),
            "Last Triggered": str(old.get("last_triggered_at", "") or ""),
            "Error": (str(quote.get("error", "")) if enabled else "") or (str(quote.get("session_note") or "No valid USD quote") if enabled and not good_price else ""),
        })
    return pd.DataFrame(rows), next_state, triggers


def collect_alert_quotes(rules: pd.DataFrame, online_data: Dict[str, Dict[str, Any]], overnight_batch=None) -> Dict[str, Dict[str, Any]]:
    """Reuse holdings quotes when possible; alert-only tickers need price lookups only."""
    quotes: Dict[str, Dict[str, Any]] = {}
    if rules is None or rules.empty:
        return quotes
    for ticker in rules.loc[rules["enabled"], "ticker"].unique():
        saved = online_data.get(ticker, {}).get("price")
        quotes[ticker] = saved if isinstance(saved, dict) else (fetch_current_price(ticker, overnight_batch.get(ticker)) if overnight_batch is not None else fetch_current_price(ticker))
    return quotes


# ============================================================
# Online market data
# ============================================================


@dataclass
class PriceResult:
    ticker: str
    price: Optional[float]
    currency: str
    as_of: str
    error: Optional[str] = None


def market_data_settings():
    settings = {}
    try:
        for key in ("APCA_API_KEY_ID", "APCA_API_SECRET_KEY", "HWT_ALPACA_OVERNIGHT_FEED"):
            settings[key] = st.secrets.get(key)
    except Exception:
        pass  # Environment variables are also supported; never expose secrets.
    return settings


@st.cache_data(ttl=60, show_spinner=False)
def fetch_overnight_batch(tickers: tuple):
    return alpaca_latest_batch(tickers, market_data_settings())


@st.cache_data(ttl=60, show_spinner=False)
def fetch_current_price(ticker: str, overnight_data=None) -> Dict[str, Any]:
    try:
        return fetch_session_quote(ticker, yf.Ticker(ticker), settings=market_data_settings(), overnight_data=overnight_data)
    except Exception:
        return {"ticker": ticker, "price": None, "currency": "UNKNOWN", "as_of": now_et_str(),
                "session": "UNAVAILABLE", "alert_eligible": False, "status": "Unavailable",
                "error": "Session quote lookup failed", "session_note": "Session quote lookup failed"}


@st.cache_data(ttl=60 * 60, show_spinner=False)
def fetch_price_history(ticker: str, period: str) -> Dict[str, Any]:
    try:
        yf_period = PERIOD_MAP.get(period, "1y")
        hist = yf.Ticker(ticker).history(period=yf_period, auto_adjust=False)
        if hist is None or hist.empty:
            return {"ticker": ticker, "history": pd.DataFrame(), "error": "No historical price data returned."}
        hist = hist.reset_index()
        date_col = "Date" if "Date" in hist.columns else hist.columns[0]
        hist = hist.rename(columns={date_col: "Date"})
        hist["Date"] = pd.to_datetime(hist["Date"], errors="coerce").dt.tz_localize(None)
        keep = [c for c in ["Date", "Open", "High", "Low", "Close", "Volume", "Dividends", "Stock Splits"] if c in hist.columns]
        hist = hist[keep].dropna(subset=["Date"])
        return {"ticker": ticker, "history": hist, "error": None}
    except Exception as exc:
        return {"ticker": ticker, "history": pd.DataFrame(), "error": f"Historical price lookup failed: {exc}"}


@st.cache_data(ttl=6 * 60 * 60, show_spinner=False)
def fetch_dividend_history(ticker: str) -> Dict[str, Any]:
    try:
        div = yf.Ticker(ticker).dividends
        if div is None or len(div) == 0:
            return {"ticker": ticker, "dividends": pd.DataFrame(columns=["Date", "Dividend"]), "error": None, "info": "No dividend history."}
        div_df = div.reset_index()
        div_df.columns = ["Date", "Dividend"]
        div_df["Date"] = pd.to_datetime(div_df["Date"], errors="coerce").dt.tz_localize(None)
        div_df["Dividend"] = pd.to_numeric(div_df["Dividend"], errors="coerce")
        div_df = div_df.dropna(subset=["Date", "Dividend"])
        return {"ticker": ticker, "dividends": div_df, "error": None, "info": None}
    except Exception as exc:
        return {"ticker": ticker, "dividends": pd.DataFrame(columns=["Date", "Dividend"]), "error": f"Dividend lookup failed: {exc}", "info": None}


def fetch_all_online_data(tickers: List[str], period: str, benchmark: str, overnight_batch=None) -> Tuple[Dict[str, Dict[str, Any]], pd.DataFrame]:
    online: Dict[str, Dict[str, Any]] = {}
    quality: List[Dict[str, Any]] = []
    tickers_to_fetch = sorted({t for t in tickers if str(t).strip()})
    if benchmark and benchmark != "None":
        tickers_to_fetch = sorted(set(tickers_to_fetch + [benchmark]))
    for ticker in tickers_to_fetch:
        price = fetch_current_price(ticker, overnight_batch.get(ticker)) if overnight_batch is not None else fetch_current_price(ticker)
        history = fetch_price_history(ticker, period)
        dividends = fetch_dividend_history(ticker)
        online[ticker] = {"price": price, "history": history, "dividends": dividends}
        if price.get("error"):
            add_quality_issue(quality, "Warning", "ONLINE", ticker, ticker, price["error"])
        if history.get("error"):
            add_quality_issue(quality, "Warning", "ONLINE", ticker, ticker, history["error"])
        if dividends.get("error"):
            add_quality_issue(quality, "Warning", "ONLINE", ticker, ticker, dividends["error"])
        elif dividends.get("info"):
            add_quality_issue(quality, "Info", "ONLINE", ticker, ticker, dividends["info"])
    return online, pd.DataFrame(quality)

# ============================================================
# Dividend forecast analysis
# ============================================================


def infer_dividend_frequency(div_df: pd.DataFrame) -> Dict[str, Any]:
    if div_df is None or div_df.empty or len(div_df) < 2:
        return {"frequency": "Unknown", "frequency_count": 0, "avg_interval_days": np.nan, "confidence_note": "Insufficient dividend history to infer frequency."}
    dates = pd.to_datetime(div_df["Date"]).sort_values().dropna()
    intervals = dates.diff().dt.days.dropna()
    if intervals.empty:
        return {"frequency": "Unknown", "frequency_count": 0, "avg_interval_days": np.nan, "confidence_note": "Insufficient dividend intervals."}
    avg_interval = float(intervals.tail(8).mean())
    if 20 <= avg_interval <= 40:
        frequency, count = "Monthly", 12
    elif 70 <= avg_interval <= 110:
        frequency, count = "Quarterly", 4
    elif 150 <= avg_interval <= 220:
        frequency, count = "Semi-Annual", 2
    elif avg_interval >= 300:
        frequency, count = "Annual", 1
    else:
        frequency, count = "Unknown", 0
    return {"frequency": frequency, "frequency_count": count, "avg_interval_days": avg_interval, "confidence_note": f"Estimated from average historical dividend interval of {avg_interval:.0f} days."}


def analyze_dividend_history(div_df: pd.DataFrame) -> Dict[str, Any]:
    if div_df is None or div_df.empty:
        return {
            "last_12m_dividend_per_share": 0.0,
            "recent_dividend_per_share": 0.0,
            "frequency": "Unknown",
            "frequency_count": 0,
            "next_estimated_ex_date": None,
            "next_estimated_pay_date": None,
            "dividend_status": "No Dividend History",
            "confidence_note": "No historical dividend data found from yfinance.",
        }
    div = div_df.copy()
    div["Date"] = pd.to_datetime(div["Date"], errors="coerce")
    div["Dividend"] = pd.to_numeric(div["Dividend"], errors="coerce")
    div = div.dropna(subset=["Date", "Dividend"]).sort_values("Date")
    if div.empty:
        return analyze_dividend_history(pd.DataFrame())
    cutoff = pd.Timestamp(TODAY - timedelta(days=365))
    last_12m = float(div.loc[div["Date"] >= cutoff, "Dividend"].sum())
    recent = float(div["Dividend"].iloc[-1])
    freq = infer_dividend_frequency(div)
    last_date = div["Date"].iloc[-1]
    next_ex = None
    status = "Unknown"
    note = freq["confidence_note"]
    if freq["frequency_count"] > 0 and not pd.isna(freq["avg_interval_days"]):
        next_ex = last_date + pd.Timedelta(days=int(round(freq["avg_interval_days"])))
        while next_ex.date() <= TODAY:
            next_ex = next_ex + pd.Timedelta(days=int(round(freq["avg_interval_days"])))
        status = "Estimated"
        note += " Next ex-date is estimated from historical interval."
    else:
        note += " Next dividend date is unknown."
    return {
        "last_12m_dividend_per_share": last_12m,
        "recent_dividend_per_share": recent,
        "frequency": freq["frequency"],
        "frequency_count": freq["frequency_count"],
        "avg_interval_days": freq["avg_interval_days"],
        "next_estimated_ex_date": next_ex.date() if next_ex is not None else None,
        "next_estimated_pay_date": None,
        "dividend_status": status,
        "confidence_note": note,
    }


def annual_dividend_per_share(analysis: Dict[str, Any], mode: str) -> float:
    if mode == "Recent Dividend × Frequency":
        return safe_float(analysis.get("recent_dividend_per_share")) * safe_float(analysis.get("frequency_count"))
    return safe_float(analysis.get("last_12m_dividend_per_share"))

# ============================================================
# FIFO portfolio calculation
# ============================================================


def fifo_calculate(transactions: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Return transaction detail, realized lot matches, and open lots using FIFO by account_id+ticker."""
    if transactions is None or transactions.empty:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()
    tx = transactions.copy().sort_values(["account_id", "ticker", "transaction_date", "row_id"]).reset_index(drop=True)
    lots: Dict[Tuple[str, str], Deque[Dict[str, Any]]] = defaultdict(deque)
    details: List[Dict[str, Any]] = []
    realized: List[Dict[str, Any]] = []
    for _, row in tx.iterrows():
        account_id = str(row["account_id"])
        ticker = str(row["ticker"])
        key = (account_id, ticker)
        shares = safe_float(row["shares"])
        price = safe_float(row["price"])
        fee = safe_float(row["fee"])
        gross = shares * price
        if row["transaction_type"] == "BUY":
            cost_basis = gross + fee
            unit_cost = cost_basis / shares if shares else 0.0
            lot = {
                "account_id": account_id,
                "ticker": ticker,
                "buy_row_id": row["row_id"],
                "buy_date": row["transaction_date"],
                "remaining_shares": shares,
                "original_shares": shares,
                "unit_cost": unit_cost,
                "remaining_cost_basis": cost_basis,
                "note": row.get("note", ""),
            }
            lots[key].append(lot)
            details.append({
                "Row": row["row_id"], "Date": row["transaction_date"], "Type": "BUY", "Account ID": account_id, "Ticker": ticker,
                "Shares": shares, "Price": price, "Fee": fee, "Gross Amount": gross, "Net Cash Flow": -cost_basis,
                "Matched Cost Basis": 0.0, "Realized P/L": 0.0, "Realized Return %": np.nan, "Note": row.get("note", ""),
            })
        elif row["transaction_type"] == "SELL":
            remaining_to_sell = shares
            sell_net_total = gross - fee
            matched_cost_total = 0.0
            realized_total = 0.0
            while remaining_to_sell > 1e-9 and lots[key]:
                lot = lots[key][0]
                matched_shares = min(remaining_to_sell, lot["remaining_shares"])
                matched_cost = matched_shares * lot["unit_cost"]
                sell_fee_alloc = fee * (matched_shares / shares) if shares else 0.0
                net_proceeds = matched_shares * price - sell_fee_alloc
                pl = net_proceeds - matched_cost
                realized.append({
                    "Account ID": account_id, "Ticker": ticker, "Sell Row": row["row_id"], "Buy Row": lot["buy_row_id"],
                    "Buy Date": lot["buy_date"], "Sell Date": row["transaction_date"], "Shares Sold": matched_shares,
                    "Buy Unit Cost": lot["unit_cost"], "Sell Price": price, "Cost Basis Sold": matched_cost,
                    "Net Proceeds": net_proceeds, "Realized P/L": pl,
                    "Realized Return %": pl / matched_cost if matched_cost else np.nan,
                    "Sell Note": row.get("note", ""),
                })
                matched_cost_total += matched_cost
                realized_total += pl
                lot["remaining_shares"] -= matched_shares
                lot["remaining_cost_basis"] -= matched_cost
                remaining_to_sell -= matched_shares
                if lot["remaining_shares"] <= 1e-9:
                    lots[key].popleft()
            details.append({
                "Row": row["row_id"], "Date": row["transaction_date"], "Type": "SELL", "Account ID": account_id, "Ticker": ticker,
                "Shares": shares, "Price": price, "Fee": fee, "Gross Amount": gross, "Net Cash Flow": sell_net_total,
                "Matched Cost Basis": matched_cost_total, "Realized P/L": realized_total,
                "Realized Return %": realized_total / matched_cost_total if matched_cost_total else np.nan, "Note": row.get("note", ""),
            })
    open_lots: List[Dict[str, Any]] = []
    for (account_id, ticker), queue in lots.items():
        for lot in queue:
            if lot["remaining_shares"] > 1e-9:
                open_lots.append({
                    "Account ID": account_id, "Ticker": ticker, "Buy Row": lot["buy_row_id"], "Buy Date": lot["buy_date"],
                    "Remaining Shares": lot["remaining_shares"], "Unit Cost": lot["unit_cost"], "Remaining Cost Basis": lot["remaining_cost_basis"], "Note": lot.get("note", ""),
                })
    return pd.DataFrame(details), pd.DataFrame(realized), pd.DataFrame(open_lots)


def actual_dividend_metrics(dividends: pd.DataFrame) -> Dict[str, float]:
    if dividends is None or dividends.empty:
        return {"all_time": 0.0, "ytd": 0.0, "last_12m": 0.0, "recent_3m": 0.0, "monthly_average_all_time": 0.0, "monthly_average_last_12m": 0.0}
    div = dividends.copy()
    div["payment_date"] = pd.to_datetime(div["payment_date"], errors="coerce")
    div["net_amount"] = pd.to_numeric(div["net_amount"], errors="coerce").fillna(0.0)
    div = div.dropna(subset=["payment_date"])
    if div.empty:
        return actual_dividend_metrics(pd.DataFrame())
    today_ts = pd.Timestamp(TODAY)
    ytd_start = pd.Timestamp(date(TODAY.year, 1, 1))
    all_time = safe_float(div["net_amount"].sum())
    ytd = safe_float(div.loc[div["payment_date"] >= ytd_start, "net_amount"].sum())
    last_12m = safe_float(div.loc[div["payment_date"] >= today_ts - pd.Timedelta(days=365), "net_amount"].sum())
    recent_3m = safe_float(div.loc[div["payment_date"] >= today_ts - pd.Timedelta(days=92), "net_amount"].sum())
    month_count = max(1, div["payment_date"].dt.to_period("M").nunique())
    return {"all_time": all_time, "ytd": ytd, "last_12m": last_12m, "recent_3m": recent_3m, "monthly_average_all_time": all_time / month_count, "monthly_average_last_12m": last_12m / 12.0}


def build_portfolio_tables(
    transactions: pd.DataFrame,
    dividends: pd.DataFrame,
    accounts: pd.DataFrame,
    online_data: Dict[str, Dict[str, Any]],
    dividend_mode: str,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, Dict[str, Dict[str, Any]], Dict[str, float]]:
    tx_detail, realized_df, open_lots = fifo_calculate(transactions)
    tx_enriched = enrich_with_accounts(transactions, accounts)
    realized_enriched = enrich_with_accounts(realized_df.rename(columns={"Account ID": "account_id"}), accounts) if not realized_df.empty else realized_df.copy()
    if not realized_enriched.empty:
        realized_enriched = realized_enriched.rename(columns={"account_id": "Account ID"})
    dividend_analysis: Dict[str, Dict[str, Any]] = {}
    for ticker in sorted(tx_enriched["ticker"].dropna().astype(str).unique().tolist()) if not tx_enriched.empty else []:
        div_df = online_data.get(ticker, {}).get("dividends", {}).get("dividends", pd.DataFrame())
        dividend_analysis[ticker] = analyze_dividend_history(div_df)
    active_pairs = set()
    if open_lots is not None and not open_lots.empty:
        active_pairs = set(zip(open_lots["Account ID"].astype(str), open_lots["Ticker"].astype(str)))
    all_pairs = set(zip(tx_enriched["account_id"].astype(str), tx_enriched["ticker"].astype(str))) if not tx_enriched.empty else set()
    records: List[Dict[str, Any]] = []
    realized_pair = realized_df.groupby(["Account ID", "Ticker"], as_index=False)["Realized P/L"].sum() if not realized_df.empty else pd.DataFrame(columns=["Account ID", "Ticker", "Realized P/L"])
    div_pair = pd.DataFrame(columns=["account_id", "ticker", "Actual_Dividends"])
    if dividends is not None and not dividends.empty:
        div_tmp = dividends.copy()
        div_tmp["net_amount"] = pd.to_numeric(div_tmp["net_amount"], errors="coerce").fillna(0.0)
        div_pair = div_tmp.groupby(["account_id", "ticker"], as_index=False)["net_amount"].sum().rename(columns={"net_amount": "Actual_Dividends"})
    for account_id, ticker in sorted(all_pairs):
        pair_lots = open_lots[(open_lots["Account ID"].astype(str) == account_id) & (open_lots["Ticker"].astype(str) == ticker)] if open_lots is not None and not open_lots.empty else pd.DataFrame()
        shares = safe_float(pair_lots["Remaining Shares"].sum()) if not pair_lots.empty else 0.0
        cost_basis = safe_float(pair_lots["Remaining Cost Basis"].sum()) if not pair_lots.empty else 0.0
        avg_buy = cost_basis / shares if shares else np.nan
        price = online_data.get(ticker, {}).get("price", {}).get("price")
        current_price = safe_float(price, np.nan)
        market_value = shares * current_price if not pd.isna(current_price) else 0.0
        unrealized = market_value - cost_basis if shares else 0.0
        realized_val = safe_float(realized_pair.loc[(realized_pair["Account ID"].astype(str) == account_id) & (realized_pair["Ticker"].astype(str) == ticker), "Realized P/L"].sum()) if not realized_pair.empty else 0.0
        actual_div = safe_float(div_pair.loc[(div_pair["account_id"].astype(str) == account_id) & (div_pair["ticker"].astype(str) == ticker), "Actual_Dividends"].sum()) if not div_pair.empty else 0.0
        analysis = dividend_analysis.get(ticker, {})
        per_share = annual_dividend_per_share(analysis, dividend_mode)
        est_annual = per_share * shares
        current_yield = per_share / current_price if current_price and not pd.isna(current_price) else np.nan
        yield_on_cost = est_annual / cost_basis if cost_basis else np.nan
        records.append({
            "Account ID": account_id,
            "Ticker": ticker,
            "Shares": shares,
            "Avg Buy Price": avg_buy,
            "Current Price": current_price,
            "Cost Basis": cost_basis,
            "Market Value": market_value,
            "Unrealized P/L": unrealized,
            "Return %": unrealized / cost_basis if cost_basis else np.nan,
            "Realized P/L": realized_val,
            "Actual Dividends": actual_div,
            "Total Return incl. Dividends": realized_val + unrealized + actual_div,
            "Last 12M Dividend / Share": safe_float(analysis.get("last_12m_dividend_per_share")),
            "Estimated Annual Dividend": est_annual,
            "Yield on Cost": yield_on_cost,
            "Current Yield": current_yield,
            "Dividend Frequency": analysis.get("frequency", "Unknown") if shares else "Excluded - Closed",
            "Next Estimated Ex-Date": analysis.get("next_estimated_ex_date") if shares else None,
            "Next Estimated Pay Date": analysis.get("next_estimated_pay_date") if shares else None,
            "Dividend Status": analysis.get("dividend_status", "Unknown") if shares else "Excluded - Closed",
            "Confidence Note": analysis.get("confidence_note", "") if shares else "Closed position is excluded from future dividend projection.",
            "Holding Status": "Active" if shares > 1e-9 else "Closed",
        })
    holdings = pd.DataFrame(records)
    if not holdings.empty:
        holdings = enrich_with_accounts(holdings.rename(columns={"Account ID": "account_id"}), accounts).rename(columns={"account_id": "Account ID"})
        active_mv = holdings.loc[holdings["Holding Status"] == "Active", "Market Value"].sum()
        holdings["Portfolio Weight %"] = np.where((holdings["Holding Status"] == "Active") & (active_mv > 0), holdings["Market Value"] / active_mv, 0.0)
        sort_cols = ["Holding Status", "Market Value"]
        holdings = holdings.sort_values(sort_cols, ascending=[True, False]).reset_index(drop=True)
    sold_cost_basis = safe_float(realized_df["Cost Basis Sold"].sum()) if not realized_df.empty and "Cost Basis Sold" in realized_df.columns else 0.0
    current_open_cost = safe_float(holdings.loc[holdings["Holding Status"] == "Active", "Cost Basis"].sum()) if not holdings.empty else 0.0
    tracked_cost = current_open_cost + sold_cost_basis
    metrics = actual_dividend_metrics(dividends)
    summary = {
        "current_holdings_cost": current_open_cost,
        "current_value": safe_float(holdings.loc[holdings["Holding Status"] == "Active", "Market Value"].sum()) if not holdings.empty else 0.0,
        "unrealized_pl": safe_float(holdings.loc[holdings["Holding Status"] == "Active", "Unrealized P/L"].sum()) if not holdings.empty else 0.0,
        "realized_pl": safe_float(realized_df["Realized P/L"].sum()) if not realized_df.empty and "Realized P/L" in realized_df.columns else 0.0,
        "actual_dividends_all_time": metrics["all_time"],
        "actual_dividends_ytd": metrics["ytd"],
        "actual_dividends_last_12m": metrics["last_12m"],
        "estimated_annual_dividend": safe_float(holdings.loc[holdings["Holding Status"] == "Active", "Estimated Annual Dividend"].sum()) if not holdings.empty else 0.0,
        "tracked_cost_basis": tracked_cost,
    }
    summary["total_pl"] = summary["realized_pl"] + summary["unrealized_pl"]
    summary["total_return_pct"] = summary["total_pl"] / tracked_cost if tracked_cost else np.nan
    summary["dividend_inclusive_pl"] = summary["total_pl"] + summary["actual_dividends_all_time"]
    # Account-wide return is computed after cash and confirmed net capital are available.
    summary["unrealized_return_pct"] = summary["unrealized_pl"] / current_open_cost if current_open_cost else np.nan
    summary["realized_return_pct"] = summary["realized_pl"] / sold_cost_basis if sold_cost_basis else np.nan
    summary["actual_dividend_ytd_yield"] = summary["actual_dividends_ytd"] / tracked_cost if tracked_cost else np.nan
    summary["actual_dividend_all_time_yield"] = summary["actual_dividends_all_time"] / tracked_cost if tracked_cost else np.nan
    summary["estimated_dividend_yield"] = summary["estimated_annual_dividend"] / summary["current_value"] if summary["current_value"] else np.nan
    return tx_detail, realized_enriched, holdings, dividend_analysis, summary

# ============================================================
# Filtering and summary tables
# ============================================================


def filter_frame_by_controls(df: pd.DataFrame, controls: Dict[str, Any]) -> pd.DataFrame:
    if df is None or df.empty:
        return df.copy() if df is not None else pd.DataFrame()
    out = enrich_with_accounts(df, controls["accounts_clean"])
    if controls.get("owners"):
        out = out[out["owner"].astype(str).isin(controls["owners"])]
    if controls.get("tax_buckets"):
        out = out[out["tax_bucket"].astype(str).isin(controls["tax_buckets"])]
    if controls.get("account_types"):
        out = out[out["account_type"].astype(str).isin(controls["account_types"])]
    if controls.get("account_ids"):
        out = out[out["account_id"].astype(str).isin(controls["account_ids"])]
    if controls.get("tickers") and "ticker" in out.columns:
        out = out[out["ticker"].astype(str).isin(controls["tickers"])]
    cols_to_drop = [c for c in ["owner", "account_name", "broker", "account_type", "tax_bucket", "currency", "is_active"] if c in out.columns]
    return out.drop(columns=cols_to_drop, errors="ignore")


def filtered_dividends(dividends: pd.DataFrame, controls: Dict[str, Any]) -> pd.DataFrame:
    if dividends is None or dividends.empty:
        return pd.DataFrame(columns=DIV_COLUMNS)
    return filter_frame_by_controls(dividends, controls)


def account_summary_table(holdings: pd.DataFrame, accounts: pd.DataFrame, dividends: pd.DataFrame) -> pd.DataFrame:
    if accounts is None or accounts.empty:
        return pd.DataFrame()
    base = accounts[["account_id", "owner", "account_name", "broker", "account_type", "tax_bucket", "is_active"]].copy()
    if holdings is not None and not holdings.empty:
        h = holdings.groupby("Account ID", as_index=False).agg({
            "Cost Basis": "sum", "Market Value": "sum", "Unrealized P/L": "sum", "Realized P/L": "sum",
            "Actual Dividends": "sum", "Total Return incl. Dividends": "sum", "Estimated Annual Dividend": "sum",
        }).rename(columns={"Account ID": "account_id"})
        base = base.merge(h, on="account_id", how="left")
    for col in ["Cost Basis", "Market Value", "Unrealized P/L", "Realized P/L", "Actual Dividends", "Total Return incl. Dividends", "Estimated Annual Dividend"]:
        if col not in base.columns:
            base[col] = 0.0
        base[col] = pd.to_numeric(base[col], errors="coerce").fillna(0.0)
    base["Return incl. Dividends %"] = np.where(base["Cost Basis"] > 0, base["Total Return incl. Dividends"] / base["Cost Basis"], np.nan)
    return base.sort_values("Market Value", ascending=False)


def group_summary(holdings: pd.DataFrame, group_col: str) -> pd.DataFrame:
    if holdings is None or holdings.empty or group_col not in holdings.columns:
        return pd.DataFrame()
    df = holdings.groupby(group_col, as_index=False).agg({
        "Cost Basis": "sum", "Market Value": "sum", "Unrealized P/L": "sum", "Realized P/L": "sum",
        "Actual Dividends": "sum", "Total Return incl. Dividends": "sum", "Estimated Annual Dividend": "sum",
    })
    df["Return incl. Dividends %"] = np.where(df["Cost Basis"] > 0, df["Total Return incl. Dividends"] / df["Cost Basis"], np.nan)
    return df.sort_values("Market Value", ascending=False)



def tax_bucket_performance_table(holdings: pd.DataFrame, cash_table: pd.DataFrame) -> pd.DataFrame:
    """Summarize current open-position performance by bucket for the Overview tab.

    Bucket Performance is intentionally based on active holdings only. It does
    not mix realized gains, realized losses, actual dividends, or cash interest
    into the performance numerator. This keeps the bucket figures aligned with
    the main Portfolio Summary Unrealized P/L calculation:

        Unrealized P/L = Market Value - open-lot Cost Basis
        Unrealized Return % = Unrealized P/L / open-lot Cost Basis

    Cash/sweep balances are merged only as account context.
    """
    active = pd.DataFrame()
    if holdings is not None and not holdings.empty and "tax_bucket" in holdings.columns:
        active = holdings.copy()
        if "Holding Status" in active.columns:
            active = active[active["Holding Status"] == "Active"].copy()

    if active.empty:
        perf = pd.DataFrame(columns=[
            "tax_bucket", "Cost Basis", "Market Value", "Unrealized P/L",
            "Unrealized Return %", "Estimated Annual Dividend",
        ])
    else:
        for col in ["Cost Basis", "Market Value", "Unrealized P/L", "Estimated Annual Dividend"]:
            if col not in active.columns:
                active[col] = 0.0
            active[col] = pd.to_numeric(active[col], errors="coerce").fillna(0.0)
        perf = active.groupby("tax_bucket", as_index=False).agg({
            "Cost Basis": "sum",
            "Market Value": "sum",
            "Unrealized P/L": "sum",
            "Estimated Annual Dividend": "sum",
        })
        perf["Unrealized Return %"] = np.where(
            perf["Cost Basis"] > 0,
            perf["Unrealized P/L"] / perf["Cost Basis"],
            np.nan,
        )

    if cash_table is not None and not cash_table.empty and "tax_bucket" in cash_table.columns:
        cash = cash_table.copy()
        for col in ["Current Cash", "Cash Interest YTD", "Estimated Annual Cash Interest", "Total Account Value"]:
            if col not in cash.columns:
                cash[col] = 0.0
            cash[col] = pd.to_numeric(cash[col], errors="coerce").fillna(0.0)
        cash_group = cash.groupby("tax_bucket", as_index=False).agg({
            "Current Cash": "sum",
            "Cash Interest YTD": "sum",
            "Estimated Annual Cash Interest": "sum",
            "Total Account Value": "sum",
        })
    else:
        cash_group = pd.DataFrame(columns=["tax_bucket", "Current Cash", "Cash Interest YTD", "Estimated Annual Cash Interest", "Total Account Value"])

    all_buckets = sorted(set(perf.get("tax_bucket", pd.Series(dtype=object)).dropna().astype(str).tolist()) | set(cash_group.get("tax_bucket", pd.Series(dtype=object)).dropna().astype(str).tolist()))
    if not all_buckets:
        return pd.DataFrame()

    base = pd.DataFrame({"tax_bucket": all_buckets})
    base = base.merge(perf, on="tax_bucket", how="left")
    base = base.merge(cash_group, on="tax_bucket", how="left")

    for col in [
        "Cost Basis", "Market Value", "Unrealized P/L", "Estimated Annual Dividend",
        "Current Cash", "Cash Interest YTD", "Estimated Annual Cash Interest", "Total Account Value",
    ]:
        if col not in base.columns:
            base[col] = 0.0
        base[col] = pd.to_numeric(base[col], errors="coerce").fillna(0.0)
    if "Unrealized Return %" not in base.columns:
        base["Unrealized Return %"] = np.nan
    base["Unrealized Return %"] = pd.to_numeric(base["Unrealized Return %"], errors="coerce")
    base["Invested + Cash Value"] = base["Market Value"] + base["Current Cash"]

    ordered_cols = [
        "tax_bucket",
        "Cost Basis",
        "Market Value",
        "Current Cash",
        "Invested + Cash Value",
        "Unrealized P/L",
        "Unrealized Return %",
        "Cash Interest YTD",
        "Estimated Annual Cash Interest",
        "Estimated Annual Dividend",
    ]
    return base[[c for c in ordered_cols if c in base.columns]].sort_values("Invested + Cash Value", ascending=False)


def tax_bucket_account_performance_table(holdings: pd.DataFrame, cash_table: pd.DataFrame) -> pd.DataFrame:
    """Return current open-position Bucket Performance broken down by Account ID.

    Like tax_bucket_performance_table(), this account breakdown uses active
    holdings only. Realized P/L, actual dividends, and cash interest are not part
    of the performance numerator. Cash/sweep values remain visible for context.
    """
    key_cols = ["tax_bucket", "Account ID"]
    invest_numeric_cols = ["Cost Basis", "Market Value", "Unrealized P/L", "Estimated Annual Dividend"]

    if holdings is not None and not holdings.empty and "Account ID" in holdings.columns:
        h = holdings.copy()
        if "Holding Status" in h.columns:
            h = h[h["Holding Status"] == "Active"].copy()
        if "tax_bucket" not in h.columns:
            h["tax_bucket"] = "Unclassified"
        if "owner" not in h.columns:
            h["owner"] = "Unmapped"
        if "account_name" not in h.columns:
            h["account_name"] = h["Account ID"]
        for col in invest_numeric_cols:
            if col not in h.columns:
                h[col] = 0.0
            h[col] = pd.to_numeric(h[col], errors="coerce").fillna(0.0)
        if h.empty:
            invest = pd.DataFrame(columns=key_cols + ["owner", "account_name"] + invest_numeric_cols)
        else:
            invest = h.groupby(key_cols, as_index=False).agg({
                "owner": "first",
                "account_name": "first",
                "Cost Basis": "sum",
                "Market Value": "sum",
                "Unrealized P/L": "sum",
                "Estimated Annual Dividend": "sum",
            })
    else:
        invest = pd.DataFrame(columns=key_cols + ["owner", "account_name"] + invest_numeric_cols)

    cash_numeric_cols = ["Current Cash", "Cash Interest YTD", "Estimated Annual Cash Interest"]
    if cash_table is not None and not cash_table.empty and "Account ID" in cash_table.columns:
        c = cash_table.copy()
        if "tax_bucket" not in c.columns:
            c["tax_bucket"] = "Unclassified"
        if "owner" not in c.columns:
            c["owner"] = "Unmapped"
        if "account_name" not in c.columns:
            c["account_name"] = c["Account ID"]
        for col in cash_numeric_cols:
            if col not in c.columns:
                c[col] = 0.0
            c[col] = pd.to_numeric(c[col], errors="coerce").fillna(0.0)
        cash = c.groupby(key_cols, as_index=False).agg({
            "owner": "first",
            "account_name": "first",
            "Current Cash": "sum",
            "Cash Interest YTD": "sum",
            "Estimated Annual Cash Interest": "sum",
        }).rename(columns={"owner": "owner_cash", "account_name": "account_name_cash"})
    else:
        cash = pd.DataFrame(columns=key_cols + ["owner_cash", "account_name_cash"] + cash_numeric_cols)

    base = invest.merge(cash, on=key_cols, how="outer")
    if base.empty:
        return pd.DataFrame()

    for col in invest_numeric_cols + cash_numeric_cols:
        if col not in base.columns:
            base[col] = 0.0
        base[col] = pd.to_numeric(base[col], errors="coerce").fillna(0.0)

    if "owner" not in base.columns:
        base["owner"] = np.nan
    if "account_name" not in base.columns:
        base["account_name"] = np.nan
    base["owner"] = base["owner"].combine_first(base.get("owner_cash", pd.Series(index=base.index, dtype=object))).fillna("Unmapped")
    base["account_name"] = base["account_name"].combine_first(base.get("account_name_cash", pd.Series(index=base.index, dtype=object))).fillna(base["Account ID"])
    base = base.drop(columns=["owner_cash", "account_name_cash"], errors="ignore")

    base["Unrealized Return %"] = np.where(base["Cost Basis"] > 0, base["Unrealized P/L"] / base["Cost Basis"], np.nan)
    base["Invested + Cash Value"] = base["Market Value"] + base["Current Cash"]
    base["Short Account ID"] = base["Account ID"].map(compact_account_id)
    base["Account Display"] = base.apply(
        lambda r: f"{r['Short Account ID']} · {r['account_name']}" if str(r.get("account_name", "")).strip() and str(r.get("account_name")) != str(r.get("Account ID")) else str(r["Short Account ID"]),
        axis=1,
    )

    ordered_cols = [
        "tax_bucket", "Short Account ID", "Account ID", "account_name", "owner",
        "Cost Basis", "Market Value", "Current Cash", "Invested + Cash Value",
        "Unrealized P/L", "Unrealized Return %",
        "Cash Interest YTD", "Estimated Annual Cash Interest", "Estimated Annual Dividend",
    ]
    return (
        base[[c for c in ordered_cols if c in base.columns]]
        .sort_values(["tax_bucket", "Invested + Cash Value", "Market Value"], ascending=[True, False, False])
        .reset_index(drop=True)
    )


def tax_bucket_account_bucket_order(bucket_summary: pd.DataFrame, account_perf: pd.DataFrame) -> List[str]:
    """Order Bucket Performance tabs with Taxable on the left and Retirement on the right."""
    buckets: List[str] = []
    if bucket_summary is not None and not bucket_summary.empty and "tax_bucket" in bucket_summary.columns:
        buckets.extend(bucket_summary["tax_bucket"].dropna().astype(str).tolist())
    if account_perf is not None and not account_perf.empty and "tax_bucket" in account_perf.columns:
        buckets.extend(account_perf["tax_bucket"].dropna().astype(str).tolist())

    unique: List[str] = []
    for bucket in buckets:
        if bucket not in unique:
            unique.append(bucket)

    preferred = ["Taxable", "Retirement"]
    ordered: List[str] = []
    for pref in preferred:
        match = next((b for b in unique if b.lower() == pref.lower()), None)
        if match is not None and match not in ordered:
            ordered.append(match)

    remaining = [b for b in unique if b not in ordered]
    if bucket_summary is not None and not bucket_summary.empty and "tax_bucket" in bucket_summary.columns:
        sort_col = "Invested + Cash Value" if "Invested + Cash Value" in bucket_summary.columns else "Market Value"
        value_order = bucket_summary.sort_values(sort_col, ascending=False)["tax_bucket"].astype(str).tolist()
        for bucket in value_order:
            if bucket in remaining and bucket not in ordered:
                ordered.append(bucket)
        for bucket in remaining:
            if bucket not in ordered:
                ordered.append(bucket)
    else:
        ordered.extend(remaining)
    return ordered


def exposure_by_ticker(holdings: pd.DataFrame) -> pd.DataFrame:
    """Aggregate active household exposure by ticker.

    The exposure table includes concentration, average open cost per share,
    current profit amount, and current profit ratio by ticker.
    Calculations are based on active open holdings only:
        Avg Buy Price = Cost Basis / Shares
        Unrealized P/L = Market Value - Cost Basis
        Return % = Unrealized P/L / Cost Basis
    """
    if holdings is None or holdings.empty:
        return pd.DataFrame()
    active = holdings[holdings["Holding Status"] == "Active"].copy()
    if active.empty:
        return pd.DataFrame()

    numeric_cols = [
        "Shares",
        "Cost Basis",
        "Market Value",
        "Unrealized P/L",
        "Estimated Annual Dividend",
    ]
    for col in numeric_cols:
        if col not in active.columns:
            active[col] = 0.0
        active[col] = pd.to_numeric(active[col], errors="coerce").fillna(0.0)

    exp = (
        active.groupby("Ticker", as_index=False)
        .agg({
            "Shares": "sum",
            "Cost Basis": "sum",
            "Market Value": "sum",
            "Unrealized P/L": "sum",
            "Estimated Annual Dividend": "sum",
        })
        .sort_values("Market Value", ascending=False)
    )
    account_ids = (
        active.groupby("Ticker")["Account ID"]
        .apply(lambda x: ", ".join(sorted(set(map(str, x)))))
        .reset_index(name="Account IDs")
    )
    exp = exp.merge(account_ids, on="Ticker", how="left")
    exp["Avg Buy Price"] = np.where(exp["Shares"] > 0, exp["Cost Basis"] / exp["Shares"], np.nan)
    exp["Return %"] = np.where(exp["Cost Basis"] > 0, exp["Unrealized P/L"] / exp["Cost Basis"], np.nan)
    total_mv = exp["Market Value"].sum()
    exp["Household Weight %"] = np.where(total_mv > 0, exp["Market Value"] / total_mv, 0.0)
    ordered_cols = [
        "Ticker",
        "Shares",
        "Avg Buy Price",
        "Cost Basis",
        "Market Value",
        "Unrealized P/L",
        "Return %",
        "Household Weight %",
        "Estimated Annual Dividend",
        "Account IDs",
    ]
    return exp[[c for c in ordered_cols if c in exp.columns]].sort_values("Market Value", ascending=False)


def filtered_cash_events(cash_events: pd.DataFrame, controls: Dict[str, Any]) -> pd.DataFrame:
    if cash_events is None or cash_events.empty:
        return pd.DataFrame(columns=CASH_COLUMNS)
    # Cash is account-level. Apply owner/tax/account filters but intentionally ignore ticker filters.
    cash_controls = dict(controls)
    cash_controls["tickers"] = []
    return filter_frame_by_controls(cash_events, cash_controls)


def _latest_initial_balance(events: pd.DataFrame) -> pd.DataFrame:
    if events is None or events.empty:
        return pd.DataFrame(columns=["account_id", "date", "amount", "cash_label", "annual_yield"])
    initial = events[events["event_type"].astype(str).str.upper() == "INITIAL_BALANCE"].copy()
    if initial.empty:
        return pd.DataFrame(columns=["account_id", "date", "amount", "cash_label", "annual_yield"])
    initial = initial.sort_values(["account_id", "date", "row_id" if "row_id" in initial.columns else "date"])
    return initial.groupby("account_id", as_index=False).tail(1)[["account_id", "date", "amount", "cash_label", "annual_yield"]]


def _cash_event_impact(event_type: str, amount: Any) -> float:
    amt = safe_float(amount, 0.0)
    event = str(event_type).upper().strip()
    if event == "CONTRIBUTION":
        return abs(amt)
    if event == "WITHDRAWAL":
        return -abs(amt)
    if event in {"INTEREST", "ADJUSTMENT"}:
        return amt
    return 0.0


def build_cash_table(cash_events: pd.DataFrame, transactions: pd.DataFrame, dividends: pd.DataFrame, accounts: pd.DataFrame, holdings: pd.DataFrame) -> pd.DataFrame:
    account_ids = set()
    for df, col in [(accounts, "account_id"), (cash_events, "account_id"), (transactions, "account_id"), (dividends, "account_id")]:
        if df is not None and not df.empty and col in df.columns:
            account_ids.update(df[col].dropna().astype(str).map(clean_id).tolist())
    if not account_ids:
        return pd.DataFrame()

    events = cash_events.copy() if cash_events is not None else pd.DataFrame(columns=["row_id"] + CASH_COLUMNS)
    if not events.empty:
        events["account_id"] = events["account_id"].map(clean_id)
        events["date"] = pd.to_datetime(events["date"], errors="coerce").dt.date
        events["amount"] = pd.to_numeric(events["amount"], errors="coerce").fillna(0.0)
        events["annual_yield"] = events["annual_yield"].map(normalize_annual_yield)
        events["event_type"] = events["event_type"].astype(str).str.upper().str.strip()
        events["cash_label"] = events["cash_label"].astype(str).replace("", "Cash")

    initial = _latest_initial_balance(events)
    initial_map = {str(r["account_id"]): r for _, r in initial.iterrows()} if not initial.empty else {}

    tx = transactions.copy() if transactions is not None else pd.DataFrame(columns=TX_COLUMNS)
    if not tx.empty:
        tx["account_id"] = tx["account_id"].map(clean_id)
        tx["transaction_date"] = pd.to_datetime(tx["transaction_date"], errors="coerce").dt.date
        tx["shares"] = pd.to_numeric(tx["shares"], errors="coerce").fillna(0.0)
        tx["price"] = pd.to_numeric(tx["price"], errors="coerce").fillna(0.0)
        tx["fee"] = pd.to_numeric(tx["fee"], errors="coerce").fillna(0.0)
        tx["transaction_type"] = tx["transaction_type"].astype(str).str.upper().str.strip()

    div = dividends.copy() if dividends is not None else pd.DataFrame(columns=DIV_COLUMNS)
    if not div.empty:
        div["account_id"] = div["account_id"].map(clean_id)
        div["payment_date"] = pd.to_datetime(div["payment_date"], errors="coerce").dt.date
        div["net_amount"] = pd.to_numeric(div["net_amount"], errors="coerce").fillna(0.0)

    account_meta = account_lookup(accounts) if accounts is not None and not accounts.empty else {}
    active_mv = pd.DataFrame(columns=["Account ID", "Invested Market Value"])
    if holdings is not None and not holdings.empty:
        active = holdings[holdings["Holding Status"] == "Active"].copy() if "Holding Status" in holdings.columns else holdings.copy()
        if not active.empty:
            active["Market Value"] = pd.to_numeric(active["Market Value"], errors="coerce").fillna(0.0)
            active_mv = active.groupby("Account ID", as_index=False)["Market Value"].sum().rename(columns={"Market Value": "Invested Market Value"})
    mv_map = dict(zip(active_mv["Account ID"].astype(str), active_mv["Invested Market Value"]))

    rows: List[Dict[str, Any]] = []
    today_ts = pd.Timestamp(TODAY)
    ytd_start = date(TODAY.year, 1, 1)
    for account_id in sorted(account_ids):
        init = initial_map.get(account_id)
        baseline_date = init["date"] if init is not None and not pd.isna(init["date"]) else None
        starting_cash = safe_float(init["amount"], 0.0) if init is not None else 0.0
        cash_label = str(init["cash_label"]) if init is not None and not _is_blank_like(init["cash_label"]) else "Cash"
        annual_yield = normalize_annual_yield(init["annual_yield"]) if init is not None else 0.0

        account_events = events[events["account_id"].astype(str) == account_id].copy() if not events.empty else pd.DataFrame()
        if not account_events.empty:
            nonblank_label = account_events[~account_events["cash_label"].map(_is_blank_like)].sort_values(["date", "row_id" if "row_id" in account_events.columns else "date"])
            if not nonblank_label.empty:
                cash_label = str(nonblank_label.iloc[-1]["cash_label"])
            nonzero_yield = account_events[pd.to_numeric(account_events["annual_yield"], errors="coerce").fillna(0.0) != 0].sort_values(["date", "row_id" if "row_id" in account_events.columns else "date"])
            if not nonzero_yield.empty:
                annual_yield = normalize_annual_yield(nonzero_yield.iloc[-1]["annual_yield"])

        def after_baseline(series: pd.Series) -> pd.Series:
            if baseline_date is None:
                return pd.Series(True, index=series.index)
            return pd.to_datetime(series, errors="coerce").dt.date > baseline_date

        tx_impact = 0.0
        if not tx.empty:
            tx_acc = tx[tx["account_id"].astype(str) == account_id].copy()
            if not tx_acc.empty:
                tx_acc = tx_acc[after_baseline(tx_acc["transaction_date"])]
                buys = tx_acc[tx_acc["transaction_type"] == "BUY"]
                sells = tx_acc[tx_acc["transaction_type"] == "SELL"]
                tx_impact -= safe_float((buys["shares"] * buys["price"] + buys["fee"]).sum()) if not buys.empty else 0.0
                tx_impact += safe_float((sells["shares"] * sells["price"] - sells["fee"]).sum()) if not sells.empty else 0.0

        dividend_impact = 0.0
        if not div.empty:
            div_acc = div[div["account_id"].astype(str) == account_id].copy()
            if not div_acc.empty:
                div_acc = div_acc[after_baseline(div_acc["payment_date"])]
                dividend_impact = safe_float(div_acc["net_amount"].sum())

        cash_event_impact = 0.0
        cash_interest_ytd = 0.0
        cash_interest_last_12m = 0.0
        last_cash_event = None
        if not account_events.empty:
            evt = account_events[account_events["event_type"] != "INITIAL_BALANCE"].copy()
            if baseline_date is not None:
                evt = evt[pd.to_datetime(evt["date"], errors="coerce").dt.date > baseline_date]
            if not evt.empty:
                evt["Impact"] = evt.apply(lambda r: _cash_event_impact(r["event_type"], r["amount"]), axis=1)
                cash_event_impact = safe_float(evt["Impact"].sum())
                interest = evt[evt["event_type"] == "INTEREST"].copy()
                if not interest.empty:
                    cash_interest_ytd = safe_float(interest.loc[pd.to_datetime(interest["date"], errors="coerce").dt.date >= ytd_start, "amount"].sum())
                    cash_interest_last_12m = safe_float(interest.loc[pd.to_datetime(interest["date"], errors="coerce") >= today_ts - pd.Timedelta(days=365), "amount"].sum())
                last_cash_event = evt.sort_values(["date", "row_id" if "row_id" in evt.columns else "date"]).iloc[-1]["date"]

        current_cash = starting_cash + tx_impact + dividend_impact + cash_event_impact
        invested_mv = safe_float(mv_map.get(account_id), 0.0)
        total_account_value = invested_mv + current_cash
        meta = account_meta.get(account_id, {})
        rows.append({
            "Account ID": account_id,
            "owner": meta.get("owner", "Unmapped"),
            "account_name": meta.get("account_name", account_id),
            "tax_bucket": meta.get("tax_bucket", "Unclassified"),
            "Cash Label": cash_label,
            "Initial Balance Date": baseline_date,
            "Initial Cash": starting_cash,
            "Transaction Cash Impact": tx_impact,
            "Dividend Cash Impact": dividend_impact,
            "Cash Event Impact": cash_event_impact,
            "Current Cash": current_cash,
            "Cash Interest YTD": cash_interest_ytd,
            "Cash Interest Last 12M": cash_interest_last_12m,
            "Annual Yield": annual_yield,
            "Estimated Annual Cash Interest": current_cash * annual_yield if current_cash > 0 else 0.0,
            "Invested Market Value": invested_mv,
            "Total Account Value": total_account_value,
            "Account Cash Weight %": current_cash / total_account_value if total_account_value else np.nan,
            "Last Cash Event": last_cash_event,
        })
    out = pd.DataFrame(rows)
    return out.sort_values("Total Account Value", ascending=False) if not out.empty else out


def apply_cash_summary(summary: Dict[str, float], cash_table: pd.DataFrame) -> Dict[str, float]:
    out = dict(summary)
    if cash_table is None or cash_table.empty:
        out.update({
            "cash_balance": 0.0,
            "total_account_value": out.get("current_value", 0.0),
            "cash_weight_pct": 0.0,
            "cash_interest_ytd": 0.0,
            "cash_interest_last_12m": 0.0,
            "estimated_annual_cash_interest": 0.0,
        })
        return out
    cash_balance = safe_float(cash_table["Current Cash"].sum()) if "Current Cash" in cash_table.columns else 0.0
    total_account_value = safe_float(out.get("current_value", 0.0)) + cash_balance
    out["cash_balance"] = cash_balance
    out["total_account_value"] = total_account_value
    out["cash_weight_pct"] = cash_balance / total_account_value if total_account_value else np.nan
    out["cash_interest_ytd"] = safe_float(cash_table.get("Cash Interest YTD", pd.Series(dtype=float)).sum())
    out["cash_interest_last_12m"] = safe_float(cash_table.get("Cash Interest Last 12M", pd.Series(dtype=float)).sum())
    out["estimated_annual_cash_interest"] = safe_float(cash_table.get("Estimated Annual Cash Interest", pd.Series(dtype=float)).sum())
    out["estimated_cash_yield"] = out["estimated_annual_cash_interest"] / cash_balance if cash_balance else np.nan
    return out


def _through_date(frame: pd.DataFrame, column: str, as_of: date) -> pd.DataFrame:
    """Exclude scheduled future rows from current valuation without editing the CSV."""
    if frame.empty:
        return frame.copy()
    dates = pd.to_datetime(frame[column], errors="coerce").dt.date
    return frame.loc[dates.notna() & (dates <= as_of)].copy()


def apply_simple_cumulative_return(
    summary: Dict[str, Any], cash_events: pd.DataFrame, transactions: pd.DataFrame,
    dividends: pd.DataFrame, accounts: pd.DataFrame, holdings: pd.DataFrame,
    cash_table: pd.DataFrame, online_data: Dict[str, Dict[str, Any]], *,
    ticker_subset: bool = False, ledger_errors: bool = False, as_of: Optional[date] = None,
) -> Dict[str, Any]:
    """Account-lifetime net-capital return, not a time-weighted or annualized return.

    Use a verified net-capital snapshot at the latest INITIAL_BALANCE date, or
    a confirmed complete funding history from inception. Never infer principal
    from turnover, current cost basis, or an unconfirmed cash snapshot.
    Inputs must be the same account scope and as-of date used by build_cash_table.
    """
    out = dict(summary)
    out.update(cumulative_profit=np.nan, cumulative_return_pct=np.nan,
               net_invested_capital=np.nan, cumulative_return_reason="")

    def unavailable(reason: str) -> Dict[str, Any]:
        out["cumulative_return_reason"] = reason
        return out

    if ticker_subset:
        return unavailable("Select all tickers for account-wide return.")
    if ledger_errors:
        return unavailable("Resolve ledger errors or duplicate rows in Data Quality.")
    if cash_table.empty:
        return unavailable("No account cash data.")
    as_of = as_of or TODAY
    events = _through_date(cash_events, "date", as_of)
    tx = _through_date(transactions, "transaction_date", as_of)
    div = _through_date(dividends, "payment_date", as_of)
    for frame, cols in ((tx, ("shares", "price", "fee")), (div, ("net_amount",))):
        if not frame.empty and any(not np.isfinite(pd.to_numeric(frame[c], errors="coerce")).all() for c in cols):
            return unavailable("Non-finite transaction or dividend amount.")
    account_ids = set(cash_table["Account ID"].astype(str))
    if cash_table["Account ID"].astype(str).duplicated().any():
        return unavailable("Duplicate account cash rows.")
    meta = account_lookup(accounts)
    if any(a not in meta or str(meta[a].get("currency", "")).upper() != "USD" for a in account_ids):
        return unavailable("All accounts must be registered and USD-denominated.")
    active = holdings.loc[holdings["Holding Status"] == "Active"] if not holdings.empty else holdings
    if not active.empty:
        if not set(active["Account ID"].astype(str)).issubset(account_ids):
            return unavailable("Missing cash data for an active account.")
        for _, row in active.iterrows():
            quote = online_data.get(str(row["Ticker"]), {}).get("price", {})
            p = safe_float(row["Current Price"], np.nan)
            mv = safe_float(row["Market Value"], np.nan)
            shares = safe_float(row["Shares"], np.nan)
            if (not math.isfinite(p) or p <= 0 or not math.isfinite(mv)
                    or not math.isfinite(shares) or shares <= 0
                    or not math.isclose(mv, p * shares, rel_tol=1e-9, abs_tol=0.01)
                    or str(quote.get("currency", "")).upper() != "USD" or quote.get("error")):
                return unavailable(f"Valid USD quote required: {row['Ticker']}.")
    cash_values = pd.to_numeric(cash_table["Current Cash"], errors="coerce")
    if not np.isfinite(cash_values).all():
        return unavailable("Invalid current cash balance.")
    capital_parts = []
    for account_id in sorted(account_ids):
        ae = events.loc[events["account_id"].astype(str) == account_id].copy()
        at = tx.loc[tx["account_id"].astype(str) == account_id]
        ad = div.loc[div["account_id"].astype(str) == account_id]
        init = ae.loc[ae["event_type"] == "INITIAL_BALANCE"].sort_values("date")
        if init.empty:
            return unavailable(f"{account_id}: INITIAL_BALANCE required.")
        last = init.iloc[-1]
        baseline = pd.Timestamp(last["date"]).date()
        if (pd.to_datetime(init["date"]).dt.date == baseline).sum() != 1:
            return unavailable(f"{account_id}: ambiguous cash baseline.")
        cash_row = cash_table.loc[cash_table["Account ID"].astype(str) == account_id].iloc[0]
        if pd.isna(cash_row["Initial Balance Date"]) or pd.Timestamp(cash_row["Initial Balance Date"]).date() != baseline:
            return unavailable(f"{account_id}: cash baseline mismatch.")
        amount = pd.to_numeric(ae["amount"], errors="coerce")
        if not np.isfinite(amount).all() or (amount.loc[ae["event_type"] != "ADJUSTMENT"] < 0).any():
            return unavailable(f"{account_id}: invalid cash event amount.")
        if not set(ae["event_type"]).issubset(CASH_EVENT_TYPES):
            return unavailable(f"{account_id}: unsupported cash event.")
        post = ae.loc[pd.to_datetime(ae["date"]).dt.date > baseline]
        note = str(last.get("note", ""))
        # A snapshot covers all activity through the end of its date.
        # Exactly one plain decimal marker; malformed or duplicate tags fail closed.
        tags = re.findall(r"(?i)\bNET_INVESTED_CAPITAL\s*=\s*([^;\s]+)", note)
        complete = bool(re.search(r"(?i)\bCAPITAL_HISTORY_COMPLETE\b", note))
        if complete and (tags or "NET_INVESTED_CAPITAL" in note.upper()):
            return unavailable(f"{account_id}: use only one capital confirmation mode.")
        if complete:
            # Confirmed lifetime ledger must reproduce the cash snapshot from zero.
            # Earlier INITIAL_BALANCE rows are snapshots, not contributions.
            pre = ae.loc[pd.to_datetime(ae["date"]).dt.date <= baseline]
            bt = at.loc[pd.to_datetime(at["transaction_date"]).dt.date <= baseline] if not at.empty else at
            bd = ad.loc[pd.to_datetime(ad["payment_date"]).dt.date <= baseline] if not ad.empty else ad
            trade_cash = 0.0
            if not bt.empty:
                trade_cash = math.fsum((-1 if r["transaction_type"] == "BUY" else 1) * float(r["shares"]) * float(r["price"]) - float(r["fee"]) for _, r in bt.iterrows())
            baseline_cash = math.fsum(_cash_event_impact(r["event_type"], r["amount"]) for _, r in pre.iterrows()) + trade_cash + float(bd["net_amount"].sum())
            if not math.isclose(baseline_cash, float(last["amount"]), rel_tol=0, abs_tol=0.02):
                return unavailable(f"{account_id}: full-history cash does not reconcile.")
            funding = ae
            base_capital = 0.0
        elif len(tags) == 1 and re.fullmatch(r"[+-]?\d+(?:\.\d{1,2})?", tags[0]):
            base_capital = float(tags[0])
            if not math.isfinite(base_capital):
                return unavailable(f"{account_id}: invalid confirmed net capital.")
            funding = post
        else:
            return unavailable(f"{account_id}: confirm net capital in INITIAL_BALANCE note.")
        # Explicitly classify corrections using the existing note field, never guess.
        capital_adjustments = []
        for _, adjustment in funding.loc[funding["event_type"] == "ADJUSTMENT"].iterrows():
            annotation = str(adjustment.get("note", ""))
            is_capital = bool(re.search(r"(?i)\bCAPITAL_FLOW\b", annotation))
            is_noncapital = bool(re.search(r"(?i)\bNON_CAPITAL_ADJUSTMENT\b", annotation))
            if is_capital == is_noncapital:
                return unavailable(f"{account_id}: classify ADJUSTMENT in note.")
            if is_capital:
                capital_adjustments.append(float(adjustment["amount"]))
        # Prevent the usual SPAXX double entry (same payment in both ledgers).
        interest = ae.loc[ae["event_type"] == "INTEREST"]
        if not complete:
            interest = interest.loc[pd.to_datetime(interest["date"]).dt.date > baseline]
        for _, item in interest.iterrows():
            if not ad.empty:
                duplicate = ((pd.to_datetime(ad["payment_date"]).dt.date == pd.Timestamp(item["date"]).date())
                             & (ad["ticker"].astype(str).str.upper() == str(item.get("cash_label", "")).upper())
                             & np.isclose(pd.to_numeric(ad["net_amount"], errors="coerce"), float(item["amount"]), rtol=0, atol=0.005))
                if duplicate.any():
                    return unavailable(f"{account_id}: possible duplicate cash interest/dividend.")
        capital_parts.append(base_capital + math.fsum(capital_adjustments) + math.fsum(_cash_event_impact(r["event_type"], r["amount"]) for _, r in funding.loc[funding["event_type"].isin(["CONTRIBUTION", "WITHDRAWAL"])].iterrows()))
    capital = math.fsum(capital_parts)
    current_value = math.fsum(float(v) for v in active["Market Value"]) if not active.empty else 0.0
    value = current_value + math.fsum(float(v) for v in cash_values)
    displayed_value = safe_float(summary.get("total_account_value"), np.nan)
    if not math.isfinite(value) or not math.isfinite(displayed_value) or not math.isclose(value, displayed_value, rel_tol=1e-9, abs_tol=0.01):
        return unavailable("Account valuation does not reconcile.")
    if not math.isfinite(capital):
        return unavailable("Invalid net invested capital.")
    profit = value - capital
    out.update(net_invested_capital=capital, cumulative_profit=profit)
    if capital <= 0.005:
        return unavailable("Net invested capital is zero/negative; return % unavailable.")
    out["cumulative_return_pct"] = profit / capital
    return out


def add_cash_to_allocation_holdings(holdings: pd.DataFrame, cash_table: pd.DataFrame) -> pd.DataFrame:
    base = holdings.copy() if holdings is not None else pd.DataFrame()
    if cash_table is None or cash_table.empty:
        return base
    cash_rows = []
    for _, row in cash_table.iterrows():
        cash_balance = safe_float(row.get("Current Cash"), 0.0)
        if cash_balance <= 1e-9:
            continue
        label = str(row.get("Cash Label", "Cash")).strip() or "Cash"
        cash_rows.append({
            "owner": row.get("owner", "Unmapped"),
            "Account ID": row.get("Account ID"),
            "account_name": row.get("account_name", row.get("Account ID")),
            "tax_bucket": row.get("tax_bucket", "Unclassified"),
            "Ticker": f"Cash / {label}",
            "Allocation Asset Type": "Cash",
            "Shares": np.nan,
            "Avg Buy Price": np.nan,
            "Current Price": 1.0,
            "Cost Basis": cash_balance,
            "Market Value": cash_balance,
            "Unrealized P/L": 0.0,
            "Return %": np.nan,
            "Realized P/L": 0.0,
            "Actual Dividends": 0.0,
            "Total Return incl. Dividends": 0.0,
            "Portfolio Weight %": 0.0,
            "Estimated Annual Dividend": 0.0,
            "Yield on Cost": np.nan,
            "Current Yield": np.nan,
            "Dividend Frequency": "Cash",
            "Dividend Status": "Cash / Sweep",
            "Holding Status": "Active",
        })
    if not cash_rows:
        return base
    return pd.concat([base, pd.DataFrame(cash_rows)], ignore_index=True, sort=False)

# ============================================================
# Charts
# ============================================================



def active_theme_base() -> str:
    """Return the active display theme for non-CSS renderers.

    Plotly SVG and Pandas Styler need concrete colors. Streamlit's active UI
    theme is not always exposed to Python in every deployment mode, so the app
    uses Auto detection first and provides a sidebar override for chart/table
    contrast when needed.
    """
    override = str(st.session_state.get("display_theme_mode", "Auto")).lower()
    if override in {"dark", "light"}:
        return override
    try:
        # Streamlit config theme. Works when theme.base is explicitly set.
        base = st.get_option("theme.base")
        if str(base).lower() in {"dark", "light"}:
            return str(base).lower()
    except Exception:
        pass
    try:
        # Defensive support for newer Streamlit context objects, if available.
        ctx = getattr(st, "context", None)
        theme = getattr(ctx, "theme", None) if ctx is not None else None
        if isinstance(theme, dict):
            base = theme.get("base") or theme.get("type")
            if str(base).lower() in {"dark", "light"}:
                return str(base).lower()
        elif theme is not None:
            base = getattr(theme, "base", None) or getattr(theme, "type", None)
            if str(base).lower() in {"dark", "light"}:
                return str(base).lower()
    except Exception:
        pass
    return "light"


def hwt_palette() -> Dict[str, str]:
    """Theme-aware CSS colors for custom HTML and optional table highlighting.

    Do not use Python-side dark/light detection for table/chart text. Streamlit's
    active browser theme is the source of truth. CSS variables are resolved by the
    browser after the user switches Light/Dark mode, so the same app run can adapt
    without stale bright/dark text being carried over from session state.
    """
    return {
        "text": "var(--text-color, #111827)",
        "muted": "var(--hwt-muted, var(--text-color, #475569))",
        "background": "var(--background-color, #ffffff)",
        "secondary_background": "var(--secondary-background-color, #f8fafc)",
        "table_header_bg": "var(--secondary-background-color, #f8fafc)",
        "table_row_bg": "transparent",
        "table_alt_bg": "var(--secondary-background-color, rgba(148, 163, 184, 0.08))",
        "border": "var(--hwt-border, rgba(128, 128, 128, 0.24))",
        "grid": "rgba(128, 128, 128, 0.24)",
        "positive": "var(--hwt-positive, #166534)",
        "negative": "var(--hwt-negative, #b91c1c)",
        "dividend": "var(--hwt-dividend, #1d4ed8)",
        "estimated": "var(--hwt-estimated, #92400e)",
        "info": "var(--hwt-muted, var(--text-color, #475569))",
    }

CHART_LABELS = {
    "ticker": "Ticker",
    "Ticker": "Ticker",
    "account_id": "Account ID",
    "Account ID": "Account ID",
    "Account IDs": "Account IDs",
    "account_name": "Account Name",
    "Account": "Account ID",
    "owner": "Owner",
    "tax_bucket": "Tax Bucket",
    "account_type": "Account Type",
    "Market Value": "Market Value ($)",
    "Cost Basis": "Cost Basis ($)",
    "Unrealized P/L": "Unrealized P/L ($)",
    "Realized P/L": "Realized P/L ($)",
    "Total Return incl. Dividends": "Total Return incl. Dividends ($)",
    "Estimated Annual Dividend": "Estimated Annual Dividend ($)",
    "Actual Dividends": "Actual Dividends ($)",
    "Estimated Dividend Amount": "Estimated Dividend Amount ($)",
    "Return %": "Return (%)",
    "Unrealized Return %": "Unrealized Return (%)",
    "Return incl. Dividends %": "Return incl. Dividends (%)",
    "Dividend Yield": "Dividend Yield (%)",
    "Month": "Month",
    "payment_date": "Payment Date",
    "Estimated Ex-Date": "Estimated Ex-Date",
    "Date": "Date",
    "Close": "Close Price ($)",
    "Normalized": "Normalized Performance (Start = 100)",
    "Drawdown": "Drawdown (%)",
}


def chart_label(name: str) -> str:
    if name is None:
        return ""
    return CHART_LABELS.get(str(name), str(name).replace("_", " ").replace("/", " / ").title())


def is_money_measure(label_or_name: str) -> bool:
    text = chart_label(label_or_name)
    return any(token in text for token in ["$", "P/L", "Dividend", "Value", "Cost", "Price", "Proceeds", "Amount", "Basis"])


def is_percent_measure(label_or_name: str) -> bool:
    text = chart_label(label_or_name)
    return "%" in text or "Yield" in text or "Return (%)" in text or "Drawdown" in text


def label_template_for_measure(label_or_name: str, value_is_fraction: bool = False) -> str:
    if is_money_measure(label_or_name):
        return "$%{text:,.2f}"
    if is_percent_measure(label_or_name):
        return "%{text:.1%}" if value_is_fraction else "%{text:,.1f}%"
    return "%{text:,.2f}"


def add_numeric_axis_padding(fig: go.Figure, values: Iterable[Any], axis: str = "y", zero_floor: bool = True) -> None:
    numeric = pd.to_numeric(pd.Series(list(values)), errors="coerce").dropna()
    if numeric.empty:
        return
    vmin = float(numeric.min())
    vmax = float(numeric.max())
    if math.isclose(vmin, vmax):
        pad = max(abs(vmax) * 0.18, 1.0)
    else:
        pad = max((vmax - vmin) * 0.18, abs(vmax) * 0.06, abs(vmin) * 0.06, 1e-9)
    lower = 0.0 if zero_floor and vmin >= 0 else vmin - pad
    upper = vmax + pad
    if axis == "x":
        fig.update_xaxes(range=[lower, upper])
    else:
        fig.update_yaxes(range=[lower, upper])


def apply_chart_theme(
    fig: go.Figure,
    *,
    height: int = 410,
    xaxis_title: str = "",
    yaxis_title: str = "",
    legend_title: str = "",
    top: int = 76,
    bottom: int = 76,
    left: int = 84,
    right: int = 54,
) -> go.Figure:
    """Apply layout spacing without forcing general chart text colors.

    Streamlit already applies its active Light/Dark theme to Plotly charts. Do not
    override all chart text with hard-coded or session-derived colors. Only chart
    geometry, margins, transparent backgrounds, grid lines, and axis labels are
    managed here. Red/green/blue emphasis is applied only in chart/table content
    where the value itself needs semantic highlighting.
    """
    theme_grid = "rgba(128, 128, 128, 0.24)"
    fig.update_layout(
        height=height,
        margin=dict(l=left, r=right, t=top, b=bottom),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        xaxis_title=xaxis_title,
        yaxis_title=yaxis_title,
        legend_title_text=legend_title,
        hovermode="closest",
        legend=dict(bgcolor="rgba(0,0,0,0)"),
    )
    fig.update_xaxes(
        automargin=True,
        title_standoff=18,
        gridcolor=theme_grid,
        zerolinecolor=theme_grid,
        linecolor=theme_grid,
    )
    fig.update_yaxes(
        automargin=True,
        title_standoff=18,
        gridcolor=theme_grid,
        zerolinecolor=theme_grid,
        linecolor=theme_grid,
    )
    return fig

def apply_bar_label_safety(fig: go.Figure, values: Iterable[Any], *, orientation: str = "v", zero_floor: bool = True) -> go.Figure:
    """Keep bar labels inside the visible plotting area by adding axis headroom.

    Plotly labels placed outside bars can be clipped or can overlap axes when the range is
    too tight. This helper expands the numeric axis and disables clipping for label text.
    """
    axis = "x" if orientation == "h" else "y"
    add_numeric_axis_padding(fig, values, axis=axis, zero_floor=zero_floor)
    fig.update_traces(cliponaxis=False, constraintext="none")
    return fig


def empty_figure(title: str) -> go.Figure:
    fig = go.Figure()
    fig.update_layout(
        title=title,
        annotations=[{"text": "No data available", "showarrow": False, "xref": "paper", "yref": "paper", "x": 0.5, "y": 0.5}],
    )
    return apply_chart_theme(fig, height=360, top=64, bottom=64, left=72, right=42)


def labeled_empty_figure(title: str, xaxis_title: str = "", yaxis_title: str = "") -> go.Figure:
    fig = empty_figure(title)
    return apply_chart_theme(fig, height=360, xaxis_title=xaxis_title, yaxis_title=yaxis_title, top=64, bottom=64, left=78, right=42)


def _short_label(value: Any, max_len: int = 24) -> str:
    text = str(value)
    return text if len(text) <= max_len else text[: max_len - 1] + "…"


def compact_account_id(value: Any, max_len: int = 14) -> str:
    """Return a compact, meaningful account_id label for chart axes.

    The goal is not generic truncation. Account IDs often include repeated broker
    tokens such as FID/FIDELITY plus verbose account-type tokens. The y-axis should
    keep the owner/family prefix and the account type, while removing common
    filler tokens.

    Examples:
    - ME_FID_TRA_IRA -> ME_TIRA
    - WIFE_FID_TRA_IRA -> WIFE_TIRA
    - ME_FID_ROTH_IRA -> ME_RIRA
    - ME_RH_TAXABLE -> ME_TAX
    """
    text = str(value).strip() if not _is_blank_like(value) else "Unknown"
    if not text:
        return "Unknown"

    normalized = text.upper().replace("-", "_").replace("/", "_").replace(" ", "_")
    parts = [p for p in normalized.split("_") if p]
    if not parts:
        return _short_label(text, max_len)

    owner = parts[0]

    broker_tokens = {
        "FID", "FIDELITY", "RH", "ROBINHOOD", "SCH", "SCHWAB",
        "VANGUARD", "VG", "IBKR", "TD", "TDA", "AMERITRADE",
        "CHASE", "JPM", "BOFA", "MERRILL", "ETRADE", "E",
    }
    filler_tokens = {"ACCOUNT", "ACCT", "BROKERAGE", "BROKER", "PLAN"}

    meaningful = [p for p in parts[1:] if p not in broker_tokens and p not in filler_tokens]

    def build_suffix(tokens: List[str]) -> str:
        token_set = set(tokens)
        if not tokens:
            return ""
        if ("TRA" in token_set or "TRAD" in token_set or "TRADITIONAL" in token_set) and "IRA" in token_set:
            return "TIRA"
        if "ROTH" in token_set and "IRA" in token_set:
            return "RIRA"
        if "ROLLOVER" in token_set and "IRA" in token_set:
            return "IRA"
        if "SEP" in token_set and "IRA" in token_set:
            return "SEPIRA"
        if "SIMPLE" in token_set and "IRA" in token_set:
            return "SIRA"
        if "IRA" in token_set:
            return "IRA"
        if "ROTH" in token_set:
            return "ROTH"
        if "TAXABLE" in token_set or "TAX" in token_set:
            return "TAX"
        if "HSA" in token_set:
            return "HSA"
        if "401K" in token_set or "401" in token_set:
            return "401K"
        if "529" in token_set:
            return "529"
        if "CMA" in token_set:
            return "CMA"

        cleaned: List[str] = []
        for token in tokens:
            alias = {
                "TRADITIONAL": "TRAD",
                "TAXABLE": "TAX",
                "INDIVIDUAL": "IND",
                "JOINT": "JNT",
            }.get(token, token)
            cleaned.append(alias)
        if len(cleaned) == 1:
            return cleaned[0][:8]
        return "".join(t[0] for t in cleaned if t)[:8]

    suffix = build_suffix(meaningful)
    candidate = f"{owner}_{suffix}" if suffix else owner
    if len(candidate) <= max_len:
        return candidate

    # Keep the owner prefix readable and compress only the suffix when needed.
    if suffix:
        room = max_len - len(owner) - 1
        if room >= 4:
            return f"{owner}_{suffix[:room]}"

    return _short_label(candidate, max_len)


def compact_account_axis_label(ticker: Any, account_id: Any, max_len: int = 22) -> str:
    """Build the short y-axis label used by Top Gainers / Losers."""
    ticker_text = str(ticker).strip().upper() if not _is_blank_like(ticker) else "Unknown"
    short_account = compact_account_id(account_id)
    label = f"{ticker_text} · {short_account}"
    return label if len(label) <= max_len else f"{_short_label(ticker_text, 8)} · {_short_label(short_account, max_len - min(len(ticker_text), 8) - 3)}"


def _is_cash_allocation_row(row: pd.Series) -> bool:
    """Cash from cash_events.csv has a USD balance, not tracked security shares."""
    asset_type = str(row.get("Allocation Asset Type", "")).strip().lower()
    ticker = str(row.get("Ticker", "")).strip().lower()
    return asset_type == "cash" or ticker.startswith("cash /")


def _fmt_donut_shares(value: Any) -> Optional[str]:
    """Format known security quantities only; never serialize NaN as shares."""
    try:
        qty = float(value)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(qty) or qty < 0:
        return None
    if abs(qty - round(qty)) < 1e-8:
        return f"{round(qty):,} SH"
    return f"{qty:,.6f}".rstrip("0").rstrip(".") + " SH"


def _donut_active_rows(holdings: pd.DataFrame, field: str) -> pd.DataFrame:
    """Exclude zero/invalid values so Plotly never sees non-finite pie weights."""
    if holdings is None or holdings.empty or field not in holdings.columns or "Market Value" not in holdings.columns:
        return pd.DataFrame()
    active = holdings.copy()
    if "Holding Status" in active.columns:
        active = active[active["Holding Status"] == "Active"].copy()
    active["Market Value"] = pd.to_numeric(active["Market Value"], errors="coerce")
    active["Market Value"] = active["Market Value"].replace([np.inf, -np.inf], np.nan)
    active = active[active["Market Value"].notna() & (active["Market Value"] > 0)].copy()
    if active.empty:
        return active
    active[field] = active[field].fillna("Unknown").astype(str)
    if "Shares" not in active.columns:
        active["Shares"] = np.nan
    else:
        active["Shares"] = pd.to_numeric(active["Shares"], errors="coerce").replace([np.inf, -np.inf], np.nan)
    if "Ticker" in active.columns:
        active["Is Cash Allocation"] = active.apply(_is_cash_allocation_row, axis=1)
    else:
        active["Is Cash Allocation"] = False
    return active


def _donut_grouped_rows(active: pd.DataFrame, field: str, *, include_account_count: bool = False) -> pd.DataFrame:
    """Aggregate allocation weights without turning unknown share quantities into 0."""
    if active is None or active.empty:
        return pd.DataFrame()
    data = (
        active.groupby(field, as_index=False)
        .agg({"Market Value": "sum"})
        .sort_values("Market Value", ascending=False)
        .reset_index(drop=True)
    )
    if field == "Ticker":
        shares = active.groupby(field)["Shares"].sum(min_count=1)
        all_shares_known = active.groupby(field)["Shares"].apply(lambda q: bool(q.notna().all()))
        data["Shares"] = data[field].map(shares).astype(float)
        data.loc[~data[field].map(all_shares_known).fillna(False), "Shares"] = np.nan
        cash_types = active.groupby(field)["Is Cash Allocation"].all()
        data["Is Cash Allocation"] = data[field].map(cash_types).fillna(False).astype(bool)
        if include_account_count and "Account ID" in active.columns:
            accounts = active.groupby(field)["Account ID"].nunique()
            data["Account Count"] = data[field].map(accounts).fillna(0).astype(int)
    return data


def _build_allocation_pie(
    grouped: pd.DataFrame,
    field: str,
    *,
    account_id: Optional[str] = None,
    show_account_count: bool = False,
    showlegend: bool = True,
) -> go.Pie:
    """Use per-slice label/hover text instead of a uniform SH placeholder.

    Stock/ETF -> exact known SH quantity.
    Cash / SPAXX -> USD balance (no fictitious units or 0 SH).
    Unknown quantity -> no SH line rather than NaN/0 SH.
    """
    inner_text: List[str] = []
    hovers: List[str] = []
    for _, row in grouped.iterrows():
        label = html.escape(str(row[field]))
        amount = float(row["Market Value"])
        parts = []
        if account_id is not None:
            parts.append(f"Account ID: {html.escape(str(account_id))}")
        parts.append(f"{html.escape(chart_label(field))}: {label}")
        if field == "Ticker":
            is_cash = bool(row.get("Is Cash Allocation", False))
            if is_cash:
                qty_label = fmt_currency(amount)
                parts.append(f"Cash balance: {qty_label}")
            else:
                qty_label = _fmt_donut_shares(row.get("Shares", np.nan))
                parts.append(f"Shares: {qty_label if qty_label is not None else 'Not available'}")
            inner_text.append(f"<b>{label}</b><br>{html.escape(qty_label)}" if qty_label else f"<b>{label}</b>")
            if show_account_count and "Account Count" in grouped.columns:
                account_count = int(row.get("Account Count", 0))
                parts.append(f"Holding Account IDs: {account_count}")
                inner_text[-1] += f"<br>{account_count} acct"
        else:
            inner_text.append(f"<b>{label}</b>")
        parts.append(f"Market Value: {fmt_currency(amount)}")
        hovers.append("<br>".join(parts))

    return go.Pie(
        labels=grouped[field].astype(str).tolist(),
        values=grouped["Market Value"].astype(float).tolist(),
        hole=0.44 if account_id is None else 0.48,
        name=str(account_id) if account_id is not None else None,
        text=inner_text,
        texttemplate="%{text}<br>%{percent}",
        textposition="inside",
        insidetextorientation="horizontal",
        textinfo="none",
        hovertext=hovers,
        hovertemplate="%{hovertext}<br>Weight: %{percent}<extra></extra>",
        showlegend=showlegend,
        sort=False,
    )


def make_allocation_chart(holdings: pd.DataFrame, field: str = "Ticker", title: str = "Allocation") -> go.Figure:
    active = _donut_active_rows(holdings, field)
    if active.empty:
        return labeled_empty_figure(title, chart_label(field), "Market Value ($)")
    grouped = _donut_grouped_rows(active, field, include_account_count=(field == "Ticker"))
    if grouped.empty:
        return labeled_empty_figure(title, chart_label(field), "Market Value ($)")
    fig = go.Figure(_build_allocation_pie(grouped, field, show_account_count=(field == "Ticker")))
    fig.update_layout(title=title, uniformtext_minsize=8, uniformtext_mode="show")
    return apply_chart_theme(fig, height=420, legend_title=chart_label(field), top=76, bottom=54, left=42, right=78)


def _account_allocation_active_data(holdings: pd.DataFrame, field: str) -> pd.DataFrame:
    """Return finite, positive holdings and cash amounts for account donut charts."""
    if holdings is None or "Account ID" not in holdings.columns:
        return pd.DataFrame()
    return _donut_active_rows(holdings, field)


def _account_allocation_order(active: pd.DataFrame, max_accounts: Optional[int] = None) -> List[str]:
    """Order Account IDs by total market value for account-level donut rendering."""
    if active is None or active.empty or "Account ID" not in active.columns:
        return []
    account_order = (
        active.groupby("Account ID", as_index=False)["Market Value"]
        .sum()
        .sort_values("Market Value", ascending=False)["Account ID"]
        .astype(str)
        .tolist()
    )
    if max_accounts is not None:
        account_order = account_order[:max_accounts]
    return account_order


def make_single_account_allocation_donut_chart(active: pd.DataFrame, account_id: str, field: str = "Ticker") -> go.Figure:
    """Render one responsive Account ID allocation donut, including cash in USD."""
    account_title = compact_account_id(account_id, max_len=18)
    if active is None or active.empty or field not in active.columns or "Account ID" not in active.columns:
        return labeled_empty_figure(account_title, chart_label(field), "Market Value ($)")
    subset = _donut_active_rows(active[active["Account ID"].astype(str) == str(account_id)], field)
    if subset.empty:
        return labeled_empty_figure(account_title, chart_label(field), "Market Value ($)")
    grouped = _donut_grouped_rows(subset, field)
    fig = go.Figure(_build_allocation_pie(grouped, field, account_id=str(account_id), showlegend=False))
    fig.update_layout(title=account_title, uniformtext_minsize=8, uniformtext_mode="show")
    return apply_chart_theme(fig, height=345, legend_title=chart_label(field), top=58, bottom=34, left=14, right=14)


def make_account_allocation_donut_chart(
    holdings: pd.DataFrame,
    field: str = "Ticker",
    title: str = "Allocation by Account ID",
    max_accounts: Optional[int] = None,
) -> go.Figure:
    """Backward-compatible subplot layout with the same safe slice labels."""
    active = _account_allocation_active_data(holdings, field)
    if active.empty:
        return labeled_empty_figure(title, chart_label(field), "Market Value ($)")

    account_order = _account_allocation_order(active, max_accounts=max_accounts)
    if not account_order:
        return labeled_empty_figure(title, chart_label(field), "Market Value ($)")

    account_count = len(account_order)
    rows = 1 if account_count <= 4 else 2
    cols = account_count if rows == 1 else int(math.ceil(account_count / rows))
    subplot_titles = [compact_account_id(account_id, max_len=18) for account_id in account_order]
    fig = make_subplots(
        rows=rows,
        cols=cols,
        specs=[[{"type": "domain"} for _ in range(cols)] for _ in range(rows)],
        subplot_titles=subplot_titles,
        horizontal_spacing=0.035 if cols >= 4 else 0.055,
        vertical_spacing=0.18 if rows > 1 else 0.10,
    )

    for i, account_id in enumerate(account_order):
        r = i // cols + 1
        c = i % cols + 1
        subset = active[active["Account ID"].astype(str) == account_id]
        grouped = _donut_grouped_rows(subset, field)
        if not grouped.empty:
            fig.add_trace(_build_allocation_pie(grouped, field, account_id=str(account_id), showlegend=False), row=r, col=c)

    dynamic_height = 470 if rows == 1 else 760
    fig.update_layout(title=title, uniformtext_minsize=8, uniformtext_mode="show")
    fig.update_annotations(font_size=11 if cols >= 4 else 12)
    return apply_chart_theme(fig, height=dynamic_height, legend_title=chart_label(field), top=86, bottom=54, left=30, right=30)


def render_account_allocation_donut_grid(
    holdings: pd.DataFrame,
    field: str = "Ticker",
    title: str = "Allocation by Account ID",
    max_accounts: Optional[int] = None,
    key_prefix: str = "account_allocation",
) -> None:
    """Render individual account donuts that collapse to one chart per mobile row.

    Desktop: up to 4 accounts in one row; 5+ accounts distributed over two rows.
    """
    active = _account_allocation_active_data(holdings, field)
    if active.empty:
        st.plotly_chart(labeled_empty_figure(title, chart_label(field), "Market Value ($)"), use_container_width=True, key=f"{key_prefix}_empty")
        return

    account_order = _account_allocation_order(active, max_accounts=max_accounts)
    if not account_order:
        st.plotly_chart(labeled_empty_figure(title, chart_label(field), "Market Value ($)"), use_container_width=True, key=f"{key_prefix}_empty_order")
        return

    st.markdown(f"### {html.escape(title)}")
    account_count = len(account_order)
    rows = 1 if account_count <= 4 else 2
    cols = account_count if rows == 1 else int(math.ceil(account_count / rows))

    for row_idx in range(rows):
        start = row_idx * cols
        row_accounts = account_order[start:start + cols]
        if not row_accounts:
            continue
        chart_columns = st.columns(len(row_accounts), gap="small")
        for i, (col, account_id) in enumerate(zip(chart_columns, row_accounts), start=start):
            with col:
                fig = make_single_account_allocation_donut_chart(active, str(account_id), field)
                st.plotly_chart(fig, use_container_width=True, key=f"{key_prefix}_{i}")

def make_bar_chart(df: pd.DataFrame, x: str, y: str, title: str, color: Optional[str] = None) -> go.Figure:
    if df is None or df.empty or x not in df.columns or y not in df.columns:
        return labeled_empty_figure(title, chart_label(x), chart_label(y))
    data = df.copy()
    labels = {x: chart_label(x), y: chart_label(y)}
    if color and color in data.columns:
        labels[color] = chart_label(color)
    fig = px.bar(
        data,
        x=x,
        y=y,
        color=color if color and color in data.columns else None,
        title=title,
        labels=labels,
        text=y,
    )
    fig.update_traces(
        texttemplate=label_template_for_measure(y),
        textposition="outside",
        hovertemplate=f"{chart_label(x)}: %{{x}}<br>{chart_label(y)}: %{{y:,.2f}}<extra></extra>",
    )
    fig.update_layout(uniformtext_minsize=10, uniformtext_mode="show")
    fig = apply_bar_label_safety(fig, data[y], orientation="v", zero_floor=True)
    legend_title = chart_label(color) if color and color in data.columns else ""
    return apply_chart_theme(fig, height=430, xaxis_title=chart_label(x), yaxis_title=chart_label(y), legend_title=legend_title, top=84, bottom=88, left=92, right=60)



def make_tax_bucket_account_performance_chart(df: pd.DataFrame, bucket: str) -> go.Figure:
    """Two-panel account comparison chart for one Bucket.

    The chart displays current open-position performance only:
    Unrealized P/L and Unrealized Return %. Realized sales, dividends, and cash
    interest are excluded from the plotted performance metrics.
    """
    title = f"{bucket} Current Holdings Performance"
    if df is None or df.empty:
        return labeled_empty_figure(title, "Unrealized return", "Account ID")

    data = df.copy()
    if "Short Account ID" not in data.columns and "Account ID" in data.columns:
        data["Short Account ID"] = data["Account ID"].map(compact_account_id)
    label_col = "Short Account ID" if "Short Account ID" in data.columns else "Account ID"
    for col in ["Unrealized P/L", "Unrealized Return %", "Invested + Cash Value", "Current Cash", "Market Value", "Cost Basis"]:
        if col not in data.columns:
            data[col] = np.nan
        data[col] = pd.to_numeric(data[col], errors="coerce")
    data = data.sort_values("Invested + Cash Value", ascending=True).reset_index(drop=True)
    y_labels = data[label_col].astype(str).tolist()

    height = int(min(720, max(340, 190 + 46 * len(data))))
    fig = make_subplots(
        rows=1,
        cols=2,
        subplot_titles=("Unrealized P/L ($)", "Unrealized return (%)"),
        horizontal_spacing=0.16,
        specs=[[{"type": "xy"}, {"type": "xy"}]],
    )
    fig.add_trace(
        go.Bar(
            x=data["Unrealized P/L"],
            y=y_labels,
            orientation="h",
            name="Unrealized P/L",
            text=data["Unrealized P/L"],
            texttemplate="$%{text:,.2f}",
            textposition="outside",
            customdata=np.stack([
                data["Account ID"].astype(str) if "Account ID" in data.columns else pd.Series(y_labels),
                data["Cost Basis"].fillna(0.0),
                data["Market Value"].fillna(0.0),
                data["Current Cash"].fillna(0.0),
                data["Unrealized Return %"],
            ], axis=-1),
            hovertemplate=(
                "Account ID: %{customdata[0]}<br>"
                "Unrealized P/L: $%{x:,.2f}<br>"
                "Unrealized return: %{customdata[4]:.2%}<br>"
                "Cost basis: $%{customdata[1]:,.2f}<br>"
                "Market value: $%{customdata[2]:,.2f}<br>"
                "Cash: $%{customdata[3]:,.2f}<extra></extra>"
            ),
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Bar(
            x=data["Unrealized Return %"],
            y=y_labels,
            orientation="h",
            name="Unrealized Return %",
            text=data["Unrealized Return %"],
            texttemplate="%{text:.1%}",
            textposition="outside",
            customdata=np.stack([
                data["Account ID"].astype(str) if "Account ID" in data.columns else pd.Series(y_labels),
                data["Unrealized P/L"].fillna(0.0),
                data["Cost Basis"].fillna(0.0),
                data["Market Value"].fillna(0.0),
                data["Current Cash"].fillna(0.0),
            ], axis=-1),
            hovertemplate=(
                "Account ID: %{customdata[0]}<br>"
                "Unrealized return: %{x:.2%}<br>"
                "Unrealized P/L: $%{customdata[1]:,.2f}<br>"
                "Cost basis: $%{customdata[2]:,.2f}<br>"
                "Market value: $%{customdata[3]:,.2f}<br>"
                "Cash: $%{customdata[4]:,.2f}<extra></extra>"
            ),
        ),
        row=1,
        col=2,
    )
    fig.update_xaxes(title_text="Unrealized P/L ($)", row=1, col=1, zeroline=True)
    fig.update_xaxes(title_text="Unrealized return (%)", row=1, col=2, tickformat=".1%", zeroline=True)
    fig.update_yaxes(title_text="Account ID", row=1, col=1, categoryorder="array", categoryarray=y_labels)
    fig.update_yaxes(title_text="", row=1, col=2, categoryorder="array", categoryarray=y_labels, showticklabels=False)
    fig.update_layout(title=title, showlegend=False, uniformtext_minsize=9, uniformtext_mode="show")
    fig.update_traces(cliponaxis=False, constraintext="none")

    def padded_range(values: Iterable[Any]) -> Optional[List[float]]:
        numeric = pd.to_numeric(pd.Series(list(values)), errors="coerce").dropna()
        if numeric.empty:
            return None
        vmin = float(numeric.min())
        vmax = float(numeric.max())
        if math.isclose(vmin, vmax):
            pad = max(abs(vmax) * 0.18, 1.0 if abs(vmax) > 1 else 0.01)
        else:
            pad = max((vmax - vmin) * 0.18, abs(vmax) * 0.06, abs(vmin) * 0.06, 1e-9)
        return [vmin - pad, vmax + pad]

    total_range = padded_range(data["Unrealized P/L"])
    pct_range = padded_range(data["Unrealized Return %"])
    if total_range:
        fig.update_xaxes(range=total_range, row=1, col=1)
    if pct_range:
        fig.update_xaxes(range=pct_range, row=1, col=2)
    fig = apply_chart_theme(fig, height=height, top=84, bottom=72, left=118, right=72)
    fig.update_xaxes(title_text="Unrealized P/L ($)", row=1, col=1, zeroline=True)
    fig.update_xaxes(title_text="Unrealized return (%)", row=1, col=2, tickformat=".1%", zeroline=True)
    fig.update_yaxes(title_text="Account ID", row=1, col=1, categoryorder="array", categoryarray=y_labels)
    fig.update_yaxes(title_text="", row=1, col=2, categoryorder="array", categoryarray=y_labels, showticklabels=False)
    return fig


def top_movers_data(holdings: pd.DataFrame) -> pd.DataFrame:
    """Return all active account_id-level positions for the overview gain/loss chart.

    Earlier versions used only nlargest(5) + nsmallest(5), which intentionally
    dropped middle-return positions. The chart now shows every active
    Ticker + Account ID row so no account-level holding is hidden.
    """
    if holdings is None or holdings.empty or "Return %" not in holdings.columns:
        return pd.DataFrame()

    active = holdings[holdings["Holding Status"] == "Active"].copy() if "Holding Status" in holdings.columns else holdings.copy()
    if active.empty:
        return pd.DataFrame()

    active["Return %"] = pd.to_numeric(active["Return %"], errors="coerce")
    active["Market Value"] = pd.to_numeric(active.get("Market Value", 0.0), errors="coerce").fillna(0.0)
    active["Unrealized P/L"] = pd.to_numeric(active.get("Unrealized P/L", 0.0), errors="coerce").fillna(0.0)
    active = active.dropna(subset=["Return %"])
    if active.empty:
        return pd.DataFrame()

    sort_cols = [c for c in ["Return %", "Ticker", "Account ID"] if c in active.columns]
    return active.sort_values(sort_cols, ascending=[True] + [True] * (len(sort_cols) - 1)).reset_index(drop=True)


def top_movers_chart_height(holdings: pd.DataFrame, *, min_height: int = 360, row_height: int = 24, max_height: int = 1000) -> int:
    """Calculate compact shared height for the gain/loss and upcoming dividend charts.

    The Top Gainers / Losers bars are intentionally thin, so the category-row
    height must be reduced as well. Earlier versions reduced only the bar width,
    leaving the chart canvas too tall. This keeps the paired Upcoming Dividend
    chart synchronized while making the entire lower overview row more compact.
    """
    rows = len(top_movers_data(holdings))
    if rows <= 0:
        return min_height
    return int(min(max_height, max(min_height, 150 + rows * row_height)))


def _make_unique_display_labels(labels: Iterable[str]) -> List[str]:
    """Make short y-axis labels unique without exposing long account IDs on the axis."""
    seen: Dict[str, int] = defaultdict(int)
    out: List[str] = []
    for label in labels:
        seen[label] += 1
        out.append(label if seen[label] == 1 else f"{label} #{seen[label]}")
    return out


def make_top_movers_chart(holdings: pd.DataFrame, height: Optional[int] = None) -> go.Figure:
    chart_height = int(height or top_movers_chart_height(holdings))
    axis_title = "Ticker / Short Account ID"
    title = "Top Gainers / Losers by Account ID"
    if holdings is None or holdings.empty:
        fig = labeled_empty_figure(title, "Return (%)", axis_title)
        fig.update_layout(height=chart_height)
        return fig

    top = top_movers_data(holdings)
    if top.empty:
        fig = labeled_empty_figure(title, "Return (%)", axis_title)
        fig.update_layout(height=chart_height)
        return fig

    top["Short Account ID"] = top["Account ID"].map(compact_account_id) if "Account ID" in top.columns else "Unknown"
    base_labels = top.apply(lambda r: compact_account_axis_label(r.get("Ticker", ""), r.get("Account ID", "")), axis=1).tolist()
    top["Ticker / Short Account ID"] = _make_unique_display_labels(base_labels)

    fig = px.bar(
        top,
        x="Return %",
        y="Ticker / Short Account ID",
        color="Short Account ID" if "Short Account ID" in top.columns else None,
        orientation="h",
        custom_data=["Ticker", "Account ID", "Short Account ID", "Market Value", "Unrealized P/L"],
        text="Return %",
        title=title,
        labels={
            "Return %": "Return (%)",
            "Ticker / Short Account ID": "Ticker / Short Account ID",
            "Short Account ID": "Account ID",
            "Account ID": "Full Account ID",
            "Market Value": "Market Value ($)",
            "Unrealized P/L": "Unrealized P/L ($)",
        },
    )
    fig.update_traces(
        width=0.38,
        texttemplate="%{text:.1%}",
        textposition="outside",
        cliponaxis=False,
        hovertemplate=(
            "Ticker: %{customdata[0]}<br>"
            "Account ID: %{customdata[1]}<br>"
            "Short Account ID: %{customdata[2]}<br>"
            "Return: %{x:.2%}<br>"
            "Market Value: $%{customdata[3]:,.2f}<br>"
            "Unrealized P/L: $%{customdata[4]:,.2f}<extra></extra>"
        ),
    )
    fig = apply_bar_label_safety(fig, top["Return %"], orientation="h", zero_floor=False)
    fig.update_xaxes(tickformat=".1%", zeroline=True)
    fig.update_yaxes(categoryorder="array", categoryarray=top["Ticker / Short Account ID"].tolist())
    return apply_chart_theme(fig, height=chart_height, xaxis_title="Return (%)", yaxis_title=axis_title, legend_title="Account ID", top=72, bottom=60, left=116, right=92)


def make_realized_chart(realized_df: pd.DataFrame, group: str = "Ticker") -> go.Figure:
    if realized_df is None or realized_df.empty or "Realized P/L" not in realized_df.columns:
        return labeled_empty_figure("Realized P/L", chart_label(group), "Realized P/L ($)")
    if group not in realized_df.columns:
        group = "Ticker"
    data = realized_df.groupby(group, as_index=False)["Realized P/L"].sum().sort_values("Realized P/L", ascending=False)
    return make_bar_chart(data, group, "Realized P/L", f"Realized P/L by {chart_label(group)}")


def make_monthly_actual_dividend_chart(dividends: pd.DataFrame) -> go.Figure:
    if dividends is None or dividends.empty:
        return labeled_empty_figure("Monthly Actual Dividend Received", "Month", "Actual Dividends ($)")
    data = dividends.copy()
    data["payment_date"] = pd.to_datetime(data["payment_date"], errors="coerce")
    data["net_amount"] = pd.to_numeric(data["net_amount"], errors="coerce").fillna(0.0)
    data = data.dropna(subset=["payment_date"])
    if data.empty:
        return labeled_empty_figure("Monthly Actual Dividend Received", "Month", "Actual Dividends ($)")
    data["Month"] = data["payment_date"].dt.to_period("M").astype(str)
    monthly = data.groupby("Month", as_index=False)["net_amount"].sum().rename(columns={"net_amount": "Actual Dividends"})
    fig = px.bar(monthly, x="Month", y="Actual Dividends", text="Actual Dividends", title="Monthly Actual Dividend Received", labels={"Month": "Month", "Actual Dividends": "Actual Dividends ($)"})
    fig.update_traces(texttemplate="$%{text:,.2f}", textposition="outside", hovertemplate="Month: %{x}<br>Actual Dividends: $%{y:,.2f}<extra></extra>")
    fig.update_layout(uniformtext_minsize=10, uniformtext_mode="show")
    fig = apply_bar_label_safety(fig, monthly["Actual Dividends"], orientation="v", zero_floor=True)
    return apply_chart_theme(fig, height=430, xaxis_title="Month", yaxis_title="Actual Dividends ($)", top=84, bottom=88, left=92, right=60)


def make_cumulative_dividend_chart(dividends: pd.DataFrame) -> go.Figure:
    if dividends is None or dividends.empty:
        return labeled_empty_figure("Cumulative Actual Dividend", "Payment Date", "Cumulative Dividend ($)")
    data = dividends.copy()
    data["payment_date"] = pd.to_datetime(data["payment_date"], errors="coerce")
    data["net_amount"] = pd.to_numeric(data["net_amount"], errors="coerce").fillna(0.0)
    data = data.dropna(subset=["payment_date"]).sort_values("payment_date")
    if data.empty:
        return labeled_empty_figure("Cumulative Actual Dividend", "Payment Date", "Cumulative Dividend ($)")
    data["Cumulative Dividend"] = data["net_amount"].cumsum()
    fig = px.line(data, x="payment_date", y="Cumulative Dividend", markers=True, title="Cumulative Actual Dividend", labels={"payment_date": "Payment Date", "Cumulative Dividend": "Cumulative Dividend ($)"})
    fig.update_traces(hovertemplate="Payment Date: %{x|%Y-%m-%d}<br>Cumulative Dividend: $%{y:,.2f}<extra></extra>")
    fig.update_xaxes(tickformat="%Y-%m-%d")
    return apply_chart_theme(fig, height=410, xaxis_title="Payment Date", yaxis_title="Cumulative Dividend ($)", top=76, bottom=82, left=92, right=54)


def build_upcoming_dividends(holdings: pd.DataFrame, dividend_analysis: Dict[str, Dict[str, Any]], days: int = 90) -> pd.DataFrame:
    rows = []
    if holdings is None or holdings.empty:
        return pd.DataFrame()
    active = holdings[holdings["Holding Status"] == "Active"].copy()
    for _, row in active.iterrows():
        ticker = row["Ticker"]
        analysis = dividend_analysis.get(ticker, {})
        ex = analysis.get("next_estimated_ex_date")
        status = analysis.get("dividend_status", "Unknown")
        if ex is None or status not in {"Estimated", "Confirmed"}:
            continue
        ex_date = pd.to_datetime(ex).date()
        if TODAY <= ex_date <= TODAY + timedelta(days=days):
            recent_div = safe_float(analysis.get("recent_dividend_per_share"))
            rows.append({
                "Ticker": ticker,
                "Account ID": row["Account ID"],
                "Account": row["Account ID"],
                "Estimated Ex-Date": ex_date,
                "Estimated Pay Date": "Unknown",
                "Estimated Dividend / Share": recent_div,
                "Shares": row["Shares"],
                "Estimated Dividend Amount": recent_div * row["Shares"],
                "Status": status,
                "Confidence Note": analysis.get("confidence_note", ""),
            })
    return pd.DataFrame(rows).sort_values("Estimated Ex-Date") if rows else pd.DataFrame()


def make_upcoming_dividend_chart(upcoming: pd.DataFrame, days: int = 30, height: Optional[int] = None) -> go.Figure:
    chart_height = int(height or 410)
    title = f"Upcoming Estimated Dividends in Next {days} Days"
    if upcoming is None or upcoming.empty:
        fig = labeled_empty_figure(title, "Estimated Ex-Date", "Estimated Dividend Amount ($)")
        fig.update_layout(height=chart_height)
        return fig
    data = upcoming.copy()
    data["Estimated Ex-Date"] = pd.to_datetime(data["Estimated Ex-Date"], errors="coerce")
    cutoff = pd.Timestamp(TODAY + timedelta(days=days))
    data = data[(data["Estimated Ex-Date"] >= pd.Timestamp(TODAY)) & (data["Estimated Ex-Date"] <= cutoff)]
    if data.empty:
        fig = labeled_empty_figure(title, "Estimated Ex-Date", "Estimated Dividend Amount ($)")
        fig.update_layout(height=chart_height)
        return fig
    grouped = data.groupby("Estimated Ex-Date", as_index=False)["Estimated Dividend Amount"].sum()
    fig = px.bar(grouped, x="Estimated Ex-Date", y="Estimated Dividend Amount", text="Estimated Dividend Amount", title=title, labels={"Estimated Ex-Date": "Estimated Ex-Date", "Estimated Dividend Amount": "Estimated Dividend Amount ($)"})
    fig.update_traces(texttemplate="$%{text:,.2f}", textposition="outside", hovertemplate="Estimated Ex-Date: %{x|%Y-%m-%d}<br>Estimated Dividend Amount: $%{y:,.2f}<extra></extra>")
    fig.update_xaxes(tickformat="%Y-%m-%d")
    fig.update_layout(uniformtext_minsize=10, uniformtext_mode="show")
    fig = apply_bar_label_safety(fig, grouped["Estimated Dividend Amount"], orientation="v", zero_floor=True)
    return apply_chart_theme(fig, height=chart_height, xaxis_title="Estimated Ex-Date", yaxis_title="Estimated Dividend Amount ($)", top=84, bottom=88, left=92, right=60)


def make_monthly_estimated_dividend_calendar(upcoming: pd.DataFrame) -> go.Figure:
    if upcoming is None or upcoming.empty:
        return labeled_empty_figure("Monthly Estimated Dividend Calendar", "Month", "Estimated Dividend Amount ($)")
    data = upcoming.copy()
    data["Estimated Ex-Date"] = pd.to_datetime(data["Estimated Ex-Date"], errors="coerce")
    data = data.dropna(subset=["Estimated Ex-Date"])
    if data.empty:
        return labeled_empty_figure("Monthly Estimated Dividend Calendar", "Month", "Estimated Dividend Amount ($)")
    data["Month"] = data["Estimated Ex-Date"].dt.to_period("M").astype(str)
    monthly = data.groupby("Month", as_index=False)["Estimated Dividend Amount"].sum()
    return make_bar_chart(monthly, "Month", "Estimated Dividend Amount", "Monthly Estimated Dividend Calendar")


def make_price_chart(ticker: str, online_data: Dict[str, Dict[str, Any]], transactions: pd.DataFrame, holdings: pd.DataFrame) -> go.Figure:
    hist = online_data.get(ticker, {}).get("history", {}).get("history", pd.DataFrame())
    if hist is None or hist.empty or "Close" not in hist.columns:
        return labeled_empty_figure(f"{ticker} Price Trend", "Date", "Price ($)")
    data = hist.copy()
    data["MA20"] = data["Close"].rolling(20).mean()
    data["MA60"] = data["Close"].rolling(60).mean()
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=data["Date"], y=data["Close"], mode="lines", name="Close Price", hovertemplate="Date: %{x|%Y-%m-%d}<br>Close Price: $%{y:,.2f}<extra></extra>"))
    fig.add_trace(go.Scatter(x=data["Date"], y=data["MA20"], mode="lines", name="20D Moving Average", hovertemplate="Date: %{x|%Y-%m-%d}<br>20D MA: $%{y:,.2f}<extra></extra>"))
    fig.add_trace(go.Scatter(x=data["Date"], y=data["MA60"], mode="lines", name="60D Moving Average", hovertemplate="Date: %{x|%Y-%m-%d}<br>60D MA: $%{y:,.2f}<extra></extra>"))
    tx = transactions[transactions["ticker"] == ticker].copy() if transactions is not None and not transactions.empty else pd.DataFrame()
    for ttype, symbol, name in [("BUY", "triangle-up", "Buy"), ("SELL", "triangle-down", "Sell")]:
        subset = tx[tx["transaction_type"] == ttype]
        if not subset.empty:
            fig.add_trace(go.Scatter(
                x=pd.to_datetime(subset["transaction_date"]),
                y=subset["price"],
                mode="markers",
                name=f"{name} Transaction",
                marker=dict(symbol=symbol, size=12, line=dict(width=1)),
                hovertemplate=f"{name} Date: %{{x|%Y-%m-%d}}<br>{name} Price: $%{{y:,.2f}}<extra></extra>",
            ))
    h = holdings[(holdings["Ticker"] == ticker) & (holdings["Holding Status"] == "Active")] if holdings is not None and not holdings.empty else pd.DataFrame()
    if not h.empty and safe_float(h["Shares"].sum()) > 0:
        avg = safe_float(h["Cost Basis"].sum()) / safe_float(h["Shares"].sum())
        fig.add_hline(
            y=avg,
            line_dash="dash",
            annotation_text="Avg Open Cost",
            annotation_position="top left",
        )
    fig.update_layout(title=f"{ticker} Price Trend with BUY/SELL Markers")
    return apply_chart_theme(fig, height=540, xaxis_title="Date", yaxis_title="Price ($)", legend_title="Price / Transaction", top=86, bottom=82, left=92, right=72)


def make_normalized_chart(tickers: List[str], online_data: Dict[str, Dict[str, Any]], benchmark: str) -> go.Figure:
    fig = go.Figure()
    used = False
    for ticker in sorted(set(tickers + ([benchmark] if benchmark and benchmark != "None" else []))):
        hist = online_data.get(ticker, {}).get("history", {}).get("history", pd.DataFrame())
        if hist is None or hist.empty or "Close" not in hist.columns:
            continue
        close = hist[["Date", "Close"]].dropna().copy()
        if close.empty or close["Close"].iloc[0] == 0:
            continue
        close["Normalized"] = close["Close"] / close["Close"].iloc[0] * 100
        fig.add_trace(go.Scatter(x=close["Date"], y=close["Normalized"], mode="lines", name=ticker, hovertemplate="Date: %{x|%Y-%m-%d}<br>Normalized Performance: %{y:,.2f}<extra></extra>"))
        used = True
    if not used:
        return labeled_empty_figure("Normalized Performance Comparison", "Date", "Normalized Performance (Start = 100)")
    fig.update_layout(title="Normalized Performance Comparison")
    return apply_chart_theme(fig, height=450, xaxis_title="Date", yaxis_title="Normalized Performance (Start = 100)", legend_title="Ticker / Benchmark", top=82, bottom=82, left=96, right=64)


def make_drawdown_chart(tickers: List[str], online_data: Dict[str, Dict[str, Any]]) -> go.Figure:
    fig = go.Figure()
    used = False
    for ticker in sorted(set(tickers)):
        hist = online_data.get(ticker, {}).get("history", {}).get("history", pd.DataFrame())
        if hist is None or hist.empty or "Close" not in hist.columns:
            continue
        data = hist[["Date", "Close"]].dropna().copy()
        data["Drawdown"] = data["Close"] / data["Close"].cummax() - 1
        fig.add_trace(go.Scatter(x=data["Date"], y=data["Drawdown"], mode="lines", name=ticker, hovertemplate="Date: %{x|%Y-%m-%d}<br>Drawdown: %{y:.2%}<extra></extra>"))
        used = True
    if not used:
        return labeled_empty_figure("Drawdown Chart", "Date", "Drawdown (%)")
    fig.update_layout(title="Drawdown Chart")
    fig.update_yaxes(tickformat=".1%", zeroline=True)
    return apply_chart_theme(fig, height=450, xaxis_title="Date", yaxis_title="Drawdown (%)", legend_title="Ticker", top=82, bottom=82, left=92, right=64)

# ============================================================
# Render helpers
# ============================================================


def render_kpi_card(label: str, value: str, help_text: str = "", color_class: str = "neutral") -> None:
    st.markdown(f"""
        <div class='kpi-card'>
            <div><div class='kpi-label'>{label}</div><div class='kpi-value {color_class}'>{value}</div></div>
            <div class='kpi-help'>{help_text}</div>
        </div>
        """, unsafe_allow_html=True)


def render_version_banner() -> None:
    st.markdown(f"""
        <div class="version-banner">
            <div class="version-banner-title">Prepared by: {CREATOR_NAME}</div>
            <div class="version-banner-meta">Code Version: {APP_VERSION}</div>
        </div>
        """, unsafe_allow_html=True)


def render_header(last_refresh: str) -> None:
    st.markdown(f"<div class='dashboard-title'>{APP_TITLE}</div>", unsafe_allow_html=True)
    st.markdown("<div class='dashboard-subtitle'>Household-level wealth tracker for investment holdings, BUY/SELL FIFO, actual dividends, cash/sweep balances, and multi-account views.</div>", unsafe_allow_html=True)


def render_source_footer(last_refresh: str) -> None:
    """Render data-source metadata at the bottom to keep the main dashboard readable."""
    st.markdown("---")
    st.markdown("### Data Sources & Runtime Info")
    st.markdown(f"""
        <div class="meta-box">
            <b>Portfolio Source:</b> {st.session_state.get('portfolio_source', 'unknown')} &nbsp; | &nbsp;
            <b>Dividend Source:</b> {st.session_state.get('dividends_source', 'unknown')} &nbsp; | &nbsp;
            <b>Cash Source:</b> {st.session_state.get('cash_events_source', 'unknown')} &nbsp; | &nbsp;
            <b>Alert Source:</b> {html.escape(str(st.session_state.get('price_alerts_source', 'unknown')))} &nbsp; | &nbsp;
            <b>Accounts Source:</b> {st.session_state.get('accounts_source', 'unknown')}<br>
            <b>Last Online Refresh:</b> {last_refresh} &nbsp; | &nbsp;
            <b>Price Source:</b> Yahoo Finance / optional Alpaca overnight &nbsp; | &nbsp;
            <b>Dividend Forecast:</b> yfinance historical dividends + estimated pattern &nbsp; | &nbsp;
            <b>Code Version:</b> {APP_VERSION}
        </div>
    """, unsafe_allow_html=True)


def _semantic_class(value: Any, column_name: str) -> str:
    """Return a semantic CSS class only when the cell should be highlighted.

    Base table text is left to Streamlit/CSS theme variables. Only values with
    clear financial or status meaning get red/green/blue classes.
    """
    low = str(column_name).lower()
    try:
        if value is None or pd.isna(value):
            return ""
    except Exception:
        pass

    if isinstance(value, str):
        text = value.strip().lower()
        if low == "severity":
            if text == "error":
                return "hwt-neg"
            if text == "info":
                return "hwt-blue"
            return ""
        if low in {"transaction_type", "type"}:
            if text == "buy":
                return "hwt-pos"
            if text == "sell":
                return "hwt-neg"
            return ""
        if "status" in low:
            if text in {"active", "confirmed"}:
                return "hwt-pos"
            if text in {"closed", "error"}:
                return "hwt-neg"
            if "dividend" in text:
                return "hwt-blue"
            return ""

    if any(k in low for k in ["p/l", "return", "drawdown", "difference", "change"]):
        try:
            numeric = float(value)
            if numeric > 0:
                return "hwt-pos"
            if numeric < 0:
                return "hwt-neg"
        except Exception:
            return ""
        return ""

    if (
        "dividend" in low
        or "yield" in low
        or low in {"net_amount", "actual dividends", "estimated annual dividend"}
        or "estimated dividend" in low
    ):
        try:
            numeric = float(value)
            if numeric != 0:
                return "hwt-blue"
        except Exception:
            if not _is_blank_like(value):
                return "hwt-blue"
        return ""

    return ""


def _display_value(value: Any, formatter: Optional[Any] = None, column_name: str = "") -> str:
    if formatter is not None:
        try:
            return str(formatter(value))
        except Exception:
            pass
    low = str(column_name).lower()
    if "date" in low:
        return fmt_date(value)
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except Exception:
        pass
    if isinstance(value, float):
        return fmt_number(value, 4) if abs(value) < 1 and value != 0 else fmt_number(value, 2)
    return str(value)


def render_semantic_table(df: pd.DataFrame, formatters: Optional[Dict[str, Any]] = None, height: int = 430) -> None:
    """Render a theme-aware HTML table with semantic-only color highlights.

    Streamlit's canvas dataframe renderer can ignore Pandas Styler text color in
    some versions. This renderer uses normal HTML so red/green/blue highlights
    are applied reliably, while all unhighlighted text inherits the active
    Streamlit light/dark theme.
    """
    if df is None or df.empty:
        st.info("No data available.")
        return

    formatters = formatters or {}
    columns = list(df.columns)
    max_height = max(int(height), 180)
    parts = [f"<div class='hwt-table-wrap' style='max-height:{max_height}px;'>", "<table class='hwt-table'>", "<thead><tr>"]
    for col in columns:
        parts.append(f"<th>{html.escape(str(col))}</th>")
    parts.append("</tr></thead><tbody>")

    for _, row in df.iterrows():
        parts.append("<tr>")
        for col in columns:
            raw = row[col]
            cls = _semantic_class(raw, col)
            if str(col).lower() in {"ticker", "account id", "account_id", "account", "account name", "account_name", "account ids", "owner", "tax_bucket"}:
                cls = (cls + " hwt-strong").strip()
            display = _display_value(raw, formatters.get(col), col)
            class_attr = f" class='{cls}'" if cls else ""
            parts.append(f"<td{class_attr}>{html.escape(display)}</td>")
        parts.append("</tr>")
    parts.append("</tbody></table></div>")
    st.markdown("".join(parts), unsafe_allow_html=True)


def style_dataframe_for_display(df: pd.DataFrame, formatters: Optional[Dict[str, Any]] = None) -> Any:
    """Backward-compatible helper retained for any remaining direct calls."""
    styler = df.style
    if formatters:
        styler = styler.format(formatters)
    return styler


def format_dataframe_for_native_display(df: pd.DataFrame, formatters: Optional[Dict[str, Any]] = None) -> pd.DataFrame:
    """Return a display-only copy for native st.dataframe rendering."""
    out = df.copy()
    if formatters:
        for col, formatter in formatters.items():
            if col in out.columns:
                out[col] = out[col].map(formatter)
    for col in out.columns:
        low = str(col).lower()
        if "date" in low:
            out[col] = out[col].map(fmt_date)
    return out


def style_money_table(df: pd.DataFrame, height: int = 430) -> None:
    if df is None or df.empty:
        st.info("No data available.")
        return
    formatters = {}
    for c in df.columns:
        low = str(c).lower()

        # Date/text columns must be handled before the broad money-keyword rules.
        # For example, "Initial Balance Date" contains the word "balance" and
        # "Cash Label" contains the word "cash". Earlier versions formatted
        # those as currency, which made them display as N/A in HTML tables.
        if "date" in low:
            formatters[c] = fmt_date
            continue
        if any(k in low for k in ["label", "name", "id", "type", "status", "note", "owner", "bucket"]):
            continue

        if any(k in low for k in ["value", "cost", "price", "p/l", "dividend", "proceeds", "amount", "basis", "cash", "interest", "balance", "impact"]):
            formatters[c] = fmt_currency
        if "%" in str(c) or "yield" in low or ("return" in low and str(c).endswith("%")) or "weight" in low:
            formatters[c] = fmt_pct
        if "shares" in low:
            formatters[c] = lambda v: fmt_number(v, 4)
    render_semantic_table(df, formatters=formatters, height=height)


def style_quality_table(df: pd.DataFrame, height: int = 360) -> None:
    if df is None or df.empty:
        st.success("No data quality issues found.")
        return
    render_semantic_table(df, height=height)

# ============================================================
# Sidebar and session controls
# ============================================================


def render_sidebar(accounts_clean: pd.DataFrame, tx_clean: pd.DataFrame) -> Dict[str, Any]:
    st.sidebar.header("Controls")
    if st.sidebar.button("Refresh Online Data", type="primary", use_container_width=True):
        st.cache_data.clear()
        st.session_state.last_online_refresh = now_et_str()
        st.rerun()

    auto_refresh_enabled = st.sidebar.checkbox(
        "Auto Refresh Online Data",
        value=False,
        help="Automatically refresh session quotes at the selected interval; historical prices and dividends retain their existing cache TTLs.",
    )
    auto_refresh_seconds = st.sidebar.number_input(
        "Auto refresh interval (seconds)",
        min_value=5,
        max_value=3600,
        value=60,
        step=5,
        disabled=not auto_refresh_enabled,
        help="Default is 60 seconds. Auto refresh is disabled on first load.",
    )
    if not auto_refresh_enabled:
        st.session_state["_last_online_autorefresh_count"] = -1
    if auto_refresh_enabled:
        if st_autorefresh is None:
            st.sidebar.warning("Install streamlit-autorefresh to enable automatic refresh.")
        else:
            refresh_count = st_autorefresh(
                interval=int(auto_refresh_seconds) * 1000,
                limit=None,
                key="online_data_autorefresh",
            )
            last_count = st.session_state.get("_last_online_autorefresh_count", -1)
            if refresh_count != last_count:
                st.session_state["_last_online_autorefresh_count"] = refresh_count
                # Refresh at activation (count=0), too. Otherwise old cached
                # prices may trigger alerts before the first timed poll.
                fetch_current_price.clear()
                fetch_overnight_batch.clear()
                st.session_state.last_online_refresh = now_et_str()

    with st.sidebar.expander("Target Price Alerts (CSV)", expanded=False):
        st.caption("ABOVE: latest price >= target; BELOW: latest price <= target. Checked only while Auto Refresh is enabled and the app session is open.")
        uploaded_alerts = st.file_uploader("Upload price_alerts.csv", type=["csv"], key="price_alerts_uploader")
        if uploaded_alerts is not None:
            payload = uploaded_alerts.getvalue()
            digest = hashlib.sha256(payload).hexdigest()
            if digest != st.session_state.get("_price_alerts_upload_digest"):
                try:
                    candidate = pd.read_csv(io.BytesIO(payload))
                    # Do not replace existing rules with malformed CSV.
                    _, upload_issues = normalize_price_alerts(candidate)
                    if any(x not in candidate.columns.str.strip().str.lower() for x in PRICE_ALERT_REQUIRED_COLUMNS):
                        st.error("Invalid file: ticker, target_price and direction columns are required.")
                    else:
                        st.session_state.price_alerts_df = drop_fully_empty_rows(candidate)
                        st.session_state.price_alerts_source = uploaded_alerts.name
                        st.session_state.price_alerts_source_type = "uploaded"
                        st.session_state.price_alerts_signature = f"upload::{digest}"
                        st.session_state._price_alerts_upload_digest = digest
                except Exception as exc:
                    st.error(f"Could not read price alerts CSV: {exc}")
        st.download_button(
            "Download CSV Template",
            data=SAMPLE_PRICE_ALERTS_CSV.encode("utf-8-sig"),
            file_name=SAMPLE_PRICE_ALERTS_CSV_NAME,
            mime="text/csv", use_container_width=True,
        )
        col_a, col_b = st.columns(2)
        with col_a:
            if st.button("Reload alerts CSV", use_container_width=True):
                load_file_into_session("price_alerts")
                # If a file remains attached to the upload widget, do not
                # re-import it immediately on this rerun after a local reload.
                if uploaded_alerts is not None:
                    st.session_state._price_alerts_upload_digest = hashlib.sha256(uploaded_alerts.getvalue()).hexdigest()
                st.rerun()
        with col_b:
            if st.button("Save alerts CSV", use_container_width=True):
                try:
                    path = BASE_DIR / PRICE_ALERTS_CSV_NAME
                    path.write_bytes(to_csv_bytes(st.session_state.price_alerts_df))
                    st.session_state.price_alerts_source = str(path)
                    st.session_state.price_alerts_source_type = "local_file"
                    st.success(f"Saved {PRICE_ALERTS_CSV_NAME} on the Streamlit server.")
                except OSError as exc:
                    st.error(f"Server file is not writable: {exc}")
        rules_preview, issues_preview = normalize_price_alerts(st.session_state.price_alerts_df)
        valid_enabled = int(rules_preview["enabled"].sum()) if not rules_preview.empty else 0
        st.caption(f"Rules: {len(rules_preview)} valid / {valid_enabled} enabled; {len(issues_preview)} invalid rows. Source: {st.session_state.get('price_alerts_source', 'unknown')}")
        if not issues_preview.empty:
            st.error("Some rows are invalid and will not be monitored.")
            st.dataframe(issues_preview, use_container_width=True, hide_index=True)
        if st.button("Rearm all target alerts", use_container_width=True, help="Clear in-session trigger states. Any already-reached price can alert again on the next enabled refresh."):
            st.session_state.price_alert_latches = {}
            st.session_state.price_alert_statuses = pd.DataFrame()
            st.rerun()
        st.caption("In-app alerts only. Closing the browser/session stops monitoring; this is not a background or mobile push notification service.")

    st.sidebar.caption(f"{CREATOR_NAME} · {APP_VERSION}")
    theme_options = ["Auto", "Light", "Dark"]
    current_theme_mode = st.session_state.get("display_theme_mode", "Auto")
    if current_theme_mode not in theme_options:
        current_theme_mode = "Auto"
    st.session_state.display_theme_mode = st.sidebar.selectbox(
        "Chart/Table Text Contrast",
        theme_options,
        index=theme_options.index(current_theme_mode),
        help="Auto follows Streamlit theme when exposed. Choose Light or Dark if chart/table text contrast does not match the browser mode.",
    )

    with st.sidebar.expander("CSV Sources", expanded=False):
        uploaded_accounts = st.file_uploader("Upload accounts.csv", type=["csv"], key="accounts_uploader")
        if uploaded_accounts is not None:
            try:
                st.session_state.accounts_df = drop_fully_empty_rows(pd.read_csv(uploaded_accounts))
                st.session_state.accounts_source = getattr(uploaded_accounts, "name", "uploaded accounts.csv")
                st.session_state.accounts_source_type = "uploaded"
                st.session_state.accounts_signature = f"uploaded::{datetime.now(ET).timestamp()}"
            except Exception as exc:
                st.error(f"Could not read uploaded accounts CSV: {exc}")
        col_a, col_b = st.columns(2)
        with col_a:
            if st.button("Reload accounts.csv", use_container_width=True):
                load_file_into_session("accounts")
                st.rerun()
        with col_b:
            if st.button("Use sample accounts", use_container_width=True):
                st.session_state.accounts_df = embedded_sample_df("accounts")
                st.session_state.accounts_source = "embedded sample_accounts.csv"
                st.session_state.accounts_source_type = "embedded_sample_accounts"
                st.session_state.accounts_signature = f"sample_accounts::{datetime.now(ET).timestamp()}"
                st.rerun()

        uploaded_portfolio = st.file_uploader("Upload portfolio.csv", type=["csv"], key="portfolio_uploader")
        if uploaded_portfolio is not None:
            try:
                st.session_state.portfolio_df = drop_fully_empty_rows(pd.read_csv(uploaded_portfolio))
                st.session_state.portfolio_source = getattr(uploaded_portfolio, "name", "uploaded portfolio.csv")
                st.session_state.portfolio_source_type = "uploaded"
                st.session_state.portfolio_signature = f"uploaded::{datetime.now(ET).timestamp()}"
            except Exception as exc:
                st.error(f"Could not read uploaded portfolio CSV: {exc}")
        col_c, col_d = st.columns(2)
        with col_c:
            if st.button("Reload portfolio.csv", use_container_width=True):
                load_file_into_session("portfolio")
                st.rerun()
        with col_d:
            if st.button("Use sample portfolio", use_container_width=True):
                st.session_state.portfolio_df = embedded_sample_df("portfolio")
                st.session_state.portfolio_source = "embedded sample_portfolio.csv"
                st.session_state.portfolio_source_type = "embedded_sample_portfolio"
                st.session_state.portfolio_signature = f"sample_portfolio::{datetime.now(ET).timestamp()}"
                st.rerun()

        uploaded_dividends = st.file_uploader("Upload dividends.csv", type=["csv"], key="dividends_uploader")
        if uploaded_dividends is not None:
            try:
                st.session_state.dividends_df = drop_fully_empty_rows(pd.read_csv(uploaded_dividends))
                st.session_state.dividends_source = getattr(uploaded_dividends, "name", "uploaded dividends.csv")
                st.session_state.dividends_source_type = "uploaded"
                st.session_state.dividends_signature = f"uploaded::{datetime.now(ET).timestamp()}"
            except Exception as exc:
                st.error(f"Could not read uploaded dividends CSV: {exc}")
        col_e, col_f = st.columns(2)
        with col_e:
            if st.button("Reload dividends.csv", use_container_width=True):
                load_file_into_session("dividends")
                st.rerun()
        with col_f:
            if st.button("Use sample dividends", use_container_width=True):
                st.session_state.dividends_df = embedded_sample_df("dividends")
                st.session_state.dividends_source = "embedded sample_dividends.csv"
                st.session_state.dividends_source_type = "embedded_sample_dividends"
                st.session_state.dividends_signature = f"sample_dividends::{datetime.now(ET).timestamp()}"
                st.rerun()

        uploaded_cash = st.file_uploader("Upload cash_events.csv", type=["csv"], key="cash_events_uploader")
        if uploaded_cash is not None:
            try:
                st.session_state.cash_events_df = drop_fully_empty_rows(pd.read_csv(uploaded_cash))
                st.session_state.cash_events_source = getattr(uploaded_cash, "name", "uploaded cash_events.csv")
                st.session_state.cash_events_source_type = "uploaded"
                st.session_state.cash_events_signature = f"uploaded::{datetime.now(ET).timestamp()}"
            except Exception as exc:
                st.error(f"Could not read uploaded cash events CSV: {exc}")
        col_g, col_h = st.columns(2)
        with col_g:
            if st.button("Reload cash_events.csv", use_container_width=True):
                load_file_into_session("cash_events")
                st.rerun()
        with col_h:
            if st.button("Use sample cash events", use_container_width=True):
                st.session_state.cash_events_df = embedded_sample_df("cash_events")
                st.session_state.cash_events_source = "embedded sample_cash_events.csv"
                st.session_state.cash_events_source_type = "embedded_sample_cash_events"
                st.session_state.cash_events_signature = f"sample_cash_events::{datetime.now(ET).timestamp()}"
                st.rerun()

    active_accounts = accounts_clean[accounts_clean["is_active"] == True].copy() if accounts_clean is not None and not accounts_clean.empty else pd.DataFrame()
    owners = sorted(active_accounts["owner"].dropna().astype(str).unique().tolist()) if not active_accounts.empty else []
    tax_buckets = sorted(active_accounts["tax_bucket"].dropna().astype(str).unique().tolist()) if not active_accounts.empty else []
    account_types = sorted(active_accounts["account_type"].dropna().astype(str).unique().tolist()) if not active_accounts.empty else []
    account_options = active_accounts[["account_id", "account_name", "owner"]].copy() if not active_accounts.empty else pd.DataFrame(columns=["account_id", "account_name", "owner"])
    account_label_map = {r["account_id"]: f"{r['account_name']} ({r['owner']})" for _, r in account_options.iterrows()}
    ticker_options = sorted(tx_clean["ticker"].dropna().astype(str).unique().tolist()) if tx_clean is not None and not tx_clean.empty and "ticker" in tx_clean.columns else []

    st.sidebar.markdown("---")
    view_mode = st.sidebar.selectbox("View Mode", ["Household", "By Owner", "By Account", "By Tax Bucket"], index=0)
    selected_owners = st.sidebar.multiselect("Owner Filter", owners, default=owners)
    selected_tax = st.sidebar.multiselect("Tax Bucket Filter", tax_buckets, default=tax_buckets)
    selected_types = st.sidebar.multiselect("Account Type Filter", account_types, default=account_types)
    selected_account_ids = st.sidebar.multiselect("Account Filter", options=list(account_label_map.keys()), default=list(account_label_map.keys()), format_func=lambda x: account_label_map.get(x, x))
    selected_tickers = st.sidebar.multiselect("Ticker Filter", ticker_options, default=ticker_options)
    period = st.sidebar.selectbox("Price History Period", list(PERIOD_MAP.keys()), index=4)
    benchmark = st.sidebar.selectbox("Benchmark", BENCHMARK_OPTIONS, index=0)
    dividend_mode = st.sidebar.selectbox("Dividend Calculation Mode", DIVIDEND_MODES, index=0)
    show_closed = st.sidebar.checkbox("Show Closed Positions", value=False)
    concentration_threshold = st.sidebar.slider("Concentration Warning Threshold", min_value=0.05, max_value=0.75, value=0.25, step=0.05, format="%.0f%%")

    return {
        "accounts_clean": accounts_clean,
        "view_mode": view_mode,
        "owners": selected_owners,
        "tax_buckets": selected_tax,
        "account_types": selected_types,
        "account_ids": selected_account_ids,
        "tickers": selected_tickers,
        "period": period,
        "benchmark": benchmark,
        "dividend_mode": dividend_mode,
        "show_closed": show_closed,
        "concentration_threshold": concentration_threshold,
        "auto_refresh_enabled": bool(auto_refresh_enabled),
        "auto_refresh_running": bool(auto_refresh_enabled and st_autorefresh is not None),
        "auto_refresh_seconds": int(auto_refresh_seconds),
    }

# Display calculations are kept independent of trigger evaluation so that
# formatting and sorting cannot change notification state.
ALERT_NEAR_TARGET_THRESHOLD = 0.02  # 2% move from last price to threshold.


def build_price_alert_display_table(
    rules: pd.DataFrame,
    statuses: Optional[pd.DataFrame],
    monitoring_enabled: bool,
) -> pd.DataFrame:
    """Build a complete alert watchlist even before the first auto-refresh.

    Gap ($) = last USD price - target; Gap (%) = (last price / target) - 1.
    Move Needed (%) = max(0, signed move still needed to meet the rule) /
    last price; it is zero when the target is already reached. The denominator
    differs from Gap (%) intentionally: one is target-relative, the other is
    current-price-relative. Missing/invalid quotes never become zero prices.
    """
    columns = [
        "Ticker", "Status", "Direction", "Current Price", "Target Price",
        "Gap ($)", "Gap (%)", "Move Needed (%)", "Move Direction",
        "Last Checked", "Price Fetched At", "Last Triggered", "Quote Session", "Quote Time (ET)", "Quote Source",
        "Alert ID", "Note", "Error", "Rule Key", "Sort Rank", "Sort Distance",
    ]
    if rules is None or rules.empty:
        return pd.DataFrame(columns=columns)

    status_by_key: Dict[str, Dict[str, Any]] = {}
    if statuses is not None and not statuses.empty and "Rule Key" in statuses.columns:
        for _, prior_row in statuses.iterrows():
            status_by_key[str(prior_row["Rule Key"])] = prior_row.to_dict()

    def finite_positive(value: Any) -> float:
        try:
            converted = float(value)
        except (TypeError, ValueError, OverflowError):
            return float("nan")
        return converted if math.isfinite(converted) and converted > 0 else float("nan")

    output: List[Dict[str, Any]] = []
    for _, rule in rules.iterrows():
        key = str(rule["rule_key"])
        prior = status_by_key.get(key, {})
        enabled = bool(rule["enabled"])
        target = finite_positive(rule["target_price"])
        price = finite_positive(prior.get("Current Price")) if enabled else float("nan")
        valid_quote = math.isfinite(price) and math.isfinite(target)
        deviation_usd = price - target if valid_quote else float("nan")
        deviation = deviation_usd / target if valid_quote else float("nan")
        direction = str(rule["direction"])
        reached = valid_quote and (price >= target if direction == "ABOVE" else price <= target)
        distance = (max(target - price, 0.0) if direction == "ABOVE" else max(price - target, 0.0)) / price if valid_quote else float("nan")
        condition = "↑" if direction == "ABOVE" else "↓"

        # Monitoring OFF never suggests that a previous quote is live/current.
        if not enabled:
            status = "Disabled"
            rank = 5
        elif not monitoring_enabled:
            status = "Paused"
            rank = 4
        elif not prior:
            status = "Awaiting first check"
            rank = 3
        elif reached:
            status = str(prior.get("Status", "Reached"))
            if status not in {"Triggered", "Reached (already notified)"}:
                status = "Reached"
            rank = 0
        elif valid_quote:
            status = "Near target" if distance <= ALERT_NEAR_TARGET_THRESHOLD else "Waiting"
            rank = 1 if status == "Near target" else 2
        else:
            status = str(prior.get("Status", "Price unavailable"))
            rank = 3

        output.append({
            "Ticker": str(rule["ticker"]),
            "Status": status,
            "Direction": direction,
            "Current Price": price,
            "Target Price": target,
            "Gap ($)": deviation_usd,
            "Gap (%)": deviation,
            "Move Needed (%)": distance,
            "Move Direction": condition,
            "Last Checked": str(prior.get("Last Checked", "Not checked") or "Not checked") if enabled else "—",
            "Price Fetched At": str(prior.get("Price Fetched At", "") or ""),
            "Quote Session": str(prior.get("Quote Session", "") or ""),
            "Quote Time (ET)": str(prior.get("Quote Time (ET)", "") or ""),
            "Quote Source": str(prior.get("Quote Source", "") or ""),
            "Last Triggered": str(prior.get("Last Triggered", "") or ""),
            "Alert ID": str(rule["alert_id"]),
            "Note": str(rule.get("note", "")),
            "Error": str(prior.get("Error", "") or ""),
            "Rule Key": key,
            "Sort Rank": rank,
            "Sort Distance": distance if valid_quote else float("inf"),
        })
    return pd.DataFrame(output, columns=columns).sort_values(
        ["Sort Rank", "Sort Distance", "Ticker", "Alert ID"],
        ascending=[True, True, True, True], kind="stable",
    ).reset_index(drop=True)


def price_alerts_table_html(display: pd.DataFrame) -> str:
    """Generate compact HTML watchlist; escape all user-defined CSV fields."""
    head = (
        ("Ticker", "Monitored ticker"),
        ("Status", "Current alert monitoring status"),
        ("Current", "Valid session USD quote from the most recent monitoring run"),
        ("Session", "Session of the quote, not the scheduled session"),
        ("Target", "Alert trigger price in USD"),
        ("Gap ($)", "Current price minus target price (USD)"),
        ("Gap (%)", "(Current price / target price - 1) × 100"),
        ("To trigger", "Move needed from current price to meet the trigger; 0% when already reached"),
        ("Condition", "ABOVE: ≥ target, BELOW: ≤ target"),
        ("Last check (ET)", "Latest monitoring check, Eastern Time"),
        ("Last alert (ET)", "Most recent threshold crossing notification"),
        ("Note", "User-provided description"),
    )
    out = ["<div class='hwt-table-wrap hwt-alert-wrap' role='region' aria-label='Price alert watchlist' tabindex='0'>",
           "<table class='hwt-table hwt-alert-table'><thead><tr>"]
    for label, help_text in head:
        out.append(f"<th scope='col' title='{html.escape(help_text, quote=True)}'>{html.escape(label)}</th>")
    out.append("</tr></thead><tbody>")
    for _, row in display.iterrows():
        status = str(row["Status"])
        tone = ("hit" if status in {"Triggered", "Reached", "Reached (already notified)"}
                else "near" if status == "Near target"
                else "waiting" if status == "Waiting"
                else "error" if "unavailable" in status.lower() or "mismatch" in status.lower()
                else "quiet")
        # Tooltip preserves the full status, error, and previous notification time.
        tooltip = " | ".join(part for part in [
            status, f"Alert: {row['Alert ID']}",
            f"Price fetched: {row['Price Fetched At']}" if row['Price Fetched At'] else "",
            f"Quote time: {row['Quote Time (ET)']}" if row['Quote Time (ET)'] else "",
            f"Source: {row['Quote Source']}" if row['Quote Source'] else "",
            f"Last triggered: {row['Last Triggered']}" if row['Last Triggered'] else "",
            f"Error: {row['Error']}" if row['Error'] else "",
        ] if part)
        escaped_tooltip = html.escape(tooltip, quote=True)
        def format_money(value: Any, *, signed: bool = False) -> str:
            try:
                number = float(value)
                if not math.isfinite(number):
                    return "—"
            except (ValueError, TypeError):
                return "—"
            if signed:
                return f"+${number:,.2f}" if number > 0 else (f"-${abs(number):,.2f}" if number < 0 else "$0.00")
            return f"${number:,.2f}"
        def format_percent(value: Any, *, signed: bool = False) -> str:
            try:
                number = float(value)
                return (f"{number:+.2%}" if signed else f"{number:.2%}") if math.isfinite(number) else "—"
            except (ValueError, TypeError):
                return "—"
        movement = format_percent(row["Move Needed (%)"])
        move_str = "—" if movement == "—" else ("Reached" if row["Sort Rank"] == 0 else f"{row['Move Direction']} {movement}")
        note = str(row["Note"] or "")
        note_short = note if len(note) <= 42 else note[:39] + "…"
        cells = [
            (html.escape(str(row['Ticker'])), "hwt-alert-ticker"),
            (f"<span class='hwt-alert-badge hwt-alert-{tone}' title='{escaped_tooltip}'>{html.escape(status)}</span>", ""),
            (html.escape(format_money(row["Current Price"])), "hwt-alert-num hwt-alert-bold"),
            (f"<span title='{html.escape(str(row['Quote Time (ET)']) + ' | ' + str(row['Quote Source']), quote=True)}'>{html.escape(str(row['Quote Session'] or '—'))}</span>", "hwt-alert-muted"),
            (html.escape(format_money(row["Target Price"])), "hwt-alert-num"),
            (html.escape(format_money(row["Gap ($)"], signed=True)), "hwt-alert-num"),
            (html.escape(format_percent(row["Gap (%)"], signed=True)), "hwt-alert-num"),
            (html.escape(move_str), f"hwt-alert-num hwt-alert-{tone}-text"),
            (f"<span title='{html.escape('At or above target' if row['Direction'] == 'ABOVE' else 'At or below target', quote=True)}'>{html.escape(row['Move Direction'])} {html.escape(row['Direction'])}</span>", "hwt-alert-condition"),
            (html.escape(str(row["Last Checked"])), "hwt-alert-muted"),
            (html.escape(str(row["Last Triggered"] or "—")), "hwt-alert-muted"),
            (f"<span title='{html.escape(note, quote=True)}'>{html.escape(note_short)}</span>", "hwt-alert-muted"),
        ]
        out.append("<tr>")
        for content, cls in cells:
            out.append(f"<td class='{cls}'>{content}</td>")
        out.append("</tr>")
    out.append("</tbody></table></div>")
    return "".join(out)


def render_target_alerts_overview() -> None:
    rules = st.session_state.get("_price_alert_rules", pd.DataFrame())
    if rules is None or rules.empty:
        return
    enabled = bool(st.session_state.get("_price_alert_monitor_enabled", False))
    statuses = st.session_state.get("price_alert_statuses", pd.DataFrame())
    events = st.session_state.get("price_alert_events", [])
    display = build_price_alert_display_table(rules, statuses, enabled)
    reached = display[display["Sort Rank"] == 0] if enabled else display.iloc[0:0]
    if not reached.empty:
        summaries = ", ".join(f"{r['Ticker']} {r['Direction']} ${r['Target Price']:,.2f} (last ${r['Current Price']:,.2f})" for _, r in reached.head(5).iterrows())
        st.warning(f"Target price reached: {summaries}" + (" …" if len(reached) > 5 else ""))

    with st.expander(f"Target Price Alerts ({len(rules)} rules)", expanded=not reached.empty):
        st.caption("Monitoring ACTIVE — values are from the most recent price check." if enabled else "Monitoring PAUSED — enable Auto Refresh Online Data to check target prices. Displayed prices are previous observations, not live quotes.")
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            st.metric("Reached", int((display["Sort Rank"] == 0).sum()) if enabled else "—")
        with c2:
            st.metric("Near (≤2%)", int((display["Status"] == "Near target").sum()) if enabled else "—")
        with c3:
            st.metric("Waiting", int((display["Status"] == "Waiting").sum()) if enabled else "—")
        with c4:
            st.metric("Unchecked / No quote", int((display["Sort Rank"] == 3).sum()) if enabled else "—")
        st.markdown(price_alerts_table_html(display), unsafe_allow_html=True)
        st.caption("Gap (%) = (current − target) / target; signed values show which side of the target the last price is on. To trigger = % move still needed from current price; ↑ rise or ↓ fall. 'Near' means ≤2% away (not an early alert).")
        st.caption("Only recent matching-session USD trade/bar observations can trigger/rearm alerts; indicative midpoint and delayed indicative trades are excluded. Quotes may be delayed. Last check is the app's check time; hover Session for quote time and source. Scroll the table horizontally on small screens; hover a status badge for error/trigger details.")
        st.download_button("Download watchlist status CSV", data=to_csv_bytes(display.drop(columns=["Rule Key", "Sort Rank", "Sort Distance"])), file_name="price_alert_status.csv", mime="text/csv", key="download_price_alert_status")
        if events:
            st.caption("Recent alert triggers (latest 20 events first)")
            st.dataframe(pd.DataFrame(list(reversed(events[-20:]))), hide_index=True, use_container_width=True)
        st.caption("Alerts run only while this Streamlit page session is active. Rules are saved by Save alerts CSV; runtime history and latch state are session-only.")


# ============================================================
# Main rendering
# ============================================================


def render_market_session_quotes(quotes: Dict[str, Dict[str, Any]], active_tickers: Iterable[str]) -> None:
    """Display selected valuation quotes and individual observed session prices."""
    if not quotes:
        return
    st.markdown("### Market Session Prices")
    st.caption("ET · Auto-select recent session observations; Change = vs preceding regular close (regular: previous close). Session columns show latest observed prices, which can have different dates. Quotes may be delayed; nominal hours do not confirm an open venue.")
    active = set(active_tickers)
    rows = []
    fallback, missing, estimated = [], [], []
    for ticker, q in sorted(quotes.items()):
        if ticker in active and q.get("price") is None:
            missing.append(ticker)
        elif ticker in active and not q.get("fresh_session", q.get("alert_eligible")):
            fallback.append(ticker)
        elif ticker in active and q.get("price_kind") in ("INDICATIVE_MIDPOINT", "DELAYED_INDICATIVE_TRADE"):
            estimated.append(ticker)
        def snapshot(name):
            v = q.get("sessions", {}).get(name, {})
            return f"{fmt_currency(v.get('price'))} ({fmt_pct(v.get('change_pct'))}) · {v.get('time', '')}" if v.get("price") is not None else "N/A"
        nd = q.get("night_details", {})
        rows.append({"Ticker": ticker, "Session": q.get("session", "UNAVAILABLE"),
                     "Current Price": q.get("price"), "Change ($)": q.get("change"), "Change (%)": q.get("change_pct"), "Reference Price": q.get("reference_price"),
                     "Quote time (ET)": q.get("quote_time") or "N/A", "Source": q.get("source") or "N/A",
                     "Status": q.get("status", "Unavailable"), "Expected": q.get("expected_session", ""),
                     "Price Type": q.get("price_kind", ""), "Age (s)": q.get("quote_age_seconds"),
                     "Night Bid": nd.get("bid"), "Night Ask": nd.get("ask"), "Night Mid": nd.get("price"), "Spread (%)": nd.get("spread_pct"),
                     "Bid/Ask Time (ET)": nd.get("bid_ask_time", ""), "Night Trade": nd.get("last_trade_price"),
                     "Night Trade Time (ET)": nd.get("last_trade_time", ""), "Night Trade Type": nd.get("last_trade_kind", ""),
                     "Pre": snapshot("PRE"), "Regular": snapshot("REGULAR"), "After": snapshot("AFTER"), "Night": snapshot("OVERNIGHT"),
                     "Detail": q.get("session_note", "")})
    if missing:
        st.error("Missing holdings prices; portfolio valuation and P/L are incomplete: " + ", ".join(missing))
    if fallback:
        st.warning("Valuation uses last observed prices (not a fresh session quote): " + ", ".join(fallback))
    if estimated:
        st.info("Valuation uses indicative overnight estimates (not confirmed executions; price alerts blocked): " + ", ".join(estimated))
    fresh_count = sum(bool(quotes[t].get("fresh_session")) for t in active if t in quotes)
    if active:
        st.caption(f"Current-session coverage: {fresh_count}/{len(active)} holdings · indicative: {len(estimated)} · fallback: {len(fallback)} · missing: {len(missing)}")
    render_semantic_table(pd.DataFrame(rows), {"Current Price": fmt_currency, "Change ($)": fmt_currency, "Change (%)": fmt_pct, "Reference Price": fmt_currency,
        "Night Bid": fmt_currency, "Night Ask": fmt_currency, "Night Mid": fmt_currency, "Night Trade": fmt_currency, "Spread (%)": fmt_pct, "Age (s)": lambda v: fmt_number(v, 0)}, height=420)


def render_overview(holdings: pd.DataFrame, realized_df: pd.DataFrame, dividends: pd.DataFrame, upcoming: pd.DataFrame, summary: Dict[str, float], concentration_threshold: float, cash_table: pd.DataFrame, market_quotes: Optional[Dict[str, Dict[str, Any]]] = None) -> None:
    render_version_banner()
    render_target_alerts_overview()
    st.subheader("Portfolio Summary")
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card("Current Holdings Cost", fmt_currency(summary["current_holdings_cost"]), "Open-lot FIFO cost basis")
    with c2:
        render_kpi_card("Current Value", fmt_currency(summary["current_value"]), "Active holdings only")
    with c3:
        tone = "positive" if summary["unrealized_pl"] >= 0 else "negative"
        render_kpi_card("Unrealized P/L", fmt_currency_with_pct(summary["unrealized_pl"], summary.get("unrealized_return_pct")), "Open positions", tone)
    with c4:
        tone = "positive" if summary["realized_pl"] >= 0 else "negative"
        render_kpi_card("Realized P/L", fmt_currency_with_pct(summary["realized_pl"], summary.get("realized_return_pct")), "FIFO-matched sales", tone)
    st.markdown('<div class="kpi-row-gap"></div>', unsafe_allow_html=True)
    d1, d2, d3, d4 = st.columns(4)
    with d1:
        render_kpi_card("Actual Dividends YTD", fmt_currency_with_pct(summary["actual_dividends_ytd"], summary.get("actual_dividend_ytd_yield"), signed=False), "Net payments received", "blue")
    with d2:
        render_kpi_card("Actual Dividends All-Time", fmt_currency_with_pct(summary["actual_dividends_all_time"], summary.get("actual_dividend_all_time_yield"), signed=False), "From dividends.csv", "blue")
    with d3:
        profit = summary.get("cumulative_profit", np.nan)
        rate = summary.get("cumulative_return_pct", np.nan)
        reason = summary.get("cumulative_return_reason", "")
        tone = "neutral" if pd.isna(profit) else ("positive" if profit >= 0 else "negative")
        value = fmt_currency_with_pct(profit, rate) if not pd.isna(rate) else ("N/A" if pd.isna(profit) else f"{fmt_currency(profit)} (N/A)")
        help_text = html.escape(reason) if reason else f"Net capital {fmt_currency(summary.get('net_invested_capital'))} · includes cash interest"
        render_kpi_card("Total Return incl. Dividends", value, help_text, tone)
    with d4:
        render_kpi_card("Estimated Annual Dividend", fmt_currency_with_pct(summary["estimated_annual_dividend"], summary.get("estimated_dividend_yield"), signed=False), "Estimated, not guaranteed", "blue")

    st.markdown('<div class="kpi-row-gap"></div>', unsafe_allow_html=True)
    e1, e2, e3, e4 = st.columns(4)
    with e1:
        render_kpi_card("Cash Balance", fmt_currency(summary.get("cash_balance", 0.0)), "Calculated from cash events + post-baseline activity", "blue")
    with e2:
        render_kpi_card("Total Account Value", fmt_currency(summary.get("total_account_value", summary.get("current_value", 0.0))), "Invested market value + cash")
    with e3:
        render_kpi_card("Cash Weight", fmt_pct(summary.get("cash_weight_pct"), signed=False), "Cash / total account value", "blue")
    with e4:
        render_kpi_card("Est. Annual Cash Interest", fmt_currency_with_pct(summary.get("estimated_annual_cash_interest", 0.0), summary.get("estimated_cash_yield"), signed=False), "Cash balance × annual yield", "blue")

    active_tickers = holdings.loc[holdings["Holding Status"] == "Active", "Ticker"].unique() if not holdings.empty else []
    render_market_session_quotes(market_quotes or {}, active_tickers)

    tax_perf = tax_bucket_performance_table(holdings, cash_table)
    tax_account_perf = tax_bucket_account_performance_table(holdings, cash_table)
    if not tax_perf.empty or not tax_account_perf.empty:
        st.markdown("### Bucket Performance")
        st.caption(
            "Bucket Performance uses only currently held ETF/stock positions. "
            "Realized P/L, actual dividends, and SPAXX/cash interest are not included in the performance return. "
            "Cash/sweep balances are shown only as account context."
        )

        bucket_order = tax_bucket_account_bucket_order(tax_perf, tax_account_perf)

        if not tax_perf.empty:
            ordered_tax_perf = tax_perf.copy()
            if bucket_order:
                ordered_tax_perf["_bucket_order"] = ordered_tax_perf["tax_bucket"].astype(str).map({b: i for i, b in enumerate(bucket_order)})
                ordered_tax_perf = ordered_tax_perf.sort_values(["_bucket_order", "Invested + Cash Value"], ascending=[True, False]).drop(columns=["_bucket_order"], errors="ignore")
            card_cols = st.columns(min(4, max(1, len(ordered_tax_perf))))
            for idx, (_, row) in enumerate(ordered_tax_perf.iterrows()):
                with card_cols[idx % len(card_cols)]:
                    tone = "positive" if safe_float(row.get("Unrealized P/L"), 0.0) >= 0 else "negative"
                    render_kpi_card(
                        f"{row.get('tax_bucket', 'Unclassified')} Open Positions",
                        fmt_currency_with_pct(row.get("Unrealized P/L"), row.get("Unrealized Return %")),
                        f"Value {fmt_currency(row.get('Market Value'))} · Cash {fmt_currency(row.get('Current Cash'))}",
                        tone,
                    )

        if bucket_order:
            tabs = st.tabs(bucket_order)
            for tab, bucket in zip(tabs, bucket_order):
                with tab:
                    bucket_total = tax_perf[tax_perf["tax_bucket"].astype(str) == str(bucket)].copy() if not tax_perf.empty else pd.DataFrame()
                    bucket_accounts = tax_account_perf[tax_account_perf["tax_bucket"].astype(str) == str(bucket)].copy() if not tax_account_perf.empty else pd.DataFrame()

                    if not bucket_total.empty:
                        total_row = bucket_total.iloc[0]
                        b1, b2, b3, b4 = st.columns(4)
                        with b1:
                            render_kpi_card(
                                f"{bucket} Unrealized P/L",
                                fmt_currency_with_pct(total_row.get("Unrealized P/L"), total_row.get("Unrealized Return %")),
                                "Current open holdings only",
                                "positive" if safe_float(total_row.get("Unrealized P/L"), 0.0) >= 0 else "negative",
                            )
                        with b2:
                            render_kpi_card("Open Cost Basis", fmt_currency(total_row.get("Cost Basis")), "Current holding cost basis")
                        with b3:
                            render_kpi_card("Market Value", fmt_currency(total_row.get("Market Value")), "ETF/stock market value")
                        with b4:
                            render_kpi_card("Current Cash", fmt_currency(total_row.get("Current Cash")), "Cash/sweep balance", "blue")

                    if bucket_accounts.empty:
                        st.info(f"No account-level current holding data available for {bucket}.")
                    else:
                        chart_col, table_col = st.columns([1.05, 1.45])
                        with chart_col:
                            st.plotly_chart(
                                make_tax_bucket_account_performance_chart(bucket_accounts, str(bucket)),
                                use_container_width=True,
                                key=f"overview_bucket_account_chart_{str(bucket).lower().replace(' ', '_')}",
                            )
                        with table_col:
                            display_cols = [
                                "Short Account ID", "Account ID", "account_name", "owner",
                                "Cost Basis", "Market Value", "Current Cash", "Invested + Cash Value",
                                "Unrealized P/L", "Unrealized Return %",
                                "Cash Interest YTD", "Estimated Annual Cash Interest", "Estimated Annual Dividend",
                            ]
                            style_money_table(bucket_accounts[[c for c in display_cols if c in bucket_accounts.columns]], height=390)

    exp = exposure_by_ticker(holdings)
    allocation_holdings = add_cash_to_allocation_holdings(holdings, cash_table)
    if not exp.empty:
        concentrated = exp[exp["Household Weight %"] >= concentration_threshold]
        if not concentrated.empty:
            tickers = ", ".join([f"{r['Ticker']} ({fmt_pct(r['Household Weight %'], 1, False)})" for _, r in concentrated.iterrows()])
            st.markdown(f"<div class='warning-box'><b>Concentration warning:</b> {tickers} exceed the selected household exposure threshold.</div>", unsafe_allow_html=True)

    a, b = st.columns(2)
    with a:
        st.plotly_chart(make_allocation_chart(allocation_holdings, "Ticker", "Allocation by Ticker incl. Cash"), use_container_width=True, key="overview_allocation_ticker")
    with b:
        st.plotly_chart(make_allocation_chart(allocation_holdings, "tax_bucket", "Allocation by Tax Bucket incl. Cash"), use_container_width=True, key="overview_allocation_tax")

    render_account_allocation_donut_grid(
        allocation_holdings,
        "Ticker",
        "Account ID-Level Allocation by Ticker incl. Cash",
        key_prefix="overview_account_allocation_ticker",
    )

    lower_row_height = top_movers_chart_height(holdings)
    c, d = st.columns(2)
    with c:
        st.plotly_chart(make_top_movers_chart(holdings, height=lower_row_height), use_container_width=True, key="overview_top_movers")
    with d:
        st.plotly_chart(make_upcoming_dividend_chart(upcoming, 30, height=lower_row_height), use_container_width=True, key="overview_upcoming_dividends")

    st.markdown("### Household Holding Exposure")
    style_money_table(exp, height=320)

    st.markdown("### Household Cash Exposure")
    cash_cols = [
        "Account ID", "Cash Label", "Initial Balance Date", "Initial Cash", "Transaction Cash Impact",
        "Dividend Cash Impact", "Cash Event Impact", "Current Cash", "Cash Interest YTD",
        "Cash Interest Last 12M", "Annual Yield", "Estimated Annual Cash Interest",
        "Invested Market Value", "Total Account Value", "Account Cash Weight %", "Last Cash Event",
    ]
    style_money_table(cash_table[[c for c in cash_cols if c in cash_table.columns]] if cash_table is not None and not cash_table.empty else pd.DataFrame(), height=320)


def render_accounts_tab(holdings: pd.DataFrame, accounts: pd.DataFrame, dividends: pd.DataFrame) -> None:
    st.subheader("Accounts")
    acct = account_summary_table(holdings, accounts, dividends)
    st.markdown("### Account Summary")
    style_money_table(acct, height=420)
    c1, c2 = st.columns(2)
    with c1:
        st.plotly_chart(make_bar_chart(group_summary(holdings, "owner"), "owner", "Market Value", "Market Value by Owner"), use_container_width=True, key="acct_owner_mv")
    with c2:
        st.plotly_chart(make_bar_chart(group_summary(holdings, "Account ID"), "Account ID", "Market Value", "Market Value by Account ID", color="Account ID"), use_container_width=True, key="acct_account_mv")
    c3, c4 = st.columns(2)
    with c3:
        st.plotly_chart(make_bar_chart(group_summary(holdings, "tax_bucket"), "tax_bucket", "Market Value", "Market Value by Tax Bucket"), use_container_width=True, key="acct_tax_mv")
    with c4:
        st.plotly_chart(make_bar_chart(group_summary(holdings, "owner"), "owner", "Estimated Annual Dividend", "Estimated Annual Dividend by Owner"), use_container_width=True, key="acct_owner_div")


def render_holdings_tab(holdings: pd.DataFrame, show_closed: bool) -> None:
    st.subheader("Holdings")
    display = holdings.copy() if holdings is not None else pd.DataFrame()
    if not show_closed and not display.empty:
        display = display[display["Holding Status"] == "Active"].copy()
    st.caption("Closed positions are hidden by default and are excluded from future dividend projections. Enable 'Show Closed Positions' in the sidebar to inspect fully sold positions.")
    cols = [
        "owner", "Account ID", "account_name", "tax_bucket", "Ticker", "Shares", "Avg Buy Price", "Current Price", "Cost Basis", "Market Value", "Unrealized P/L", "Return %", "Realized P/L", "Actual Dividends", "Total Return incl. Dividends", "Portfolio Weight %", "Estimated Annual Dividend", "Yield on Cost", "Current Yield", "Dividend Frequency", "Next Estimated Ex-Date", "Dividend Status", "Holding Status",
    ]
    cols = [c for c in cols if c in display.columns]
    style_money_table(display[cols] if not display.empty else display, height=560)
    st.markdown("### Cross-Account Holding Exposure")
    style_money_table(exposure_by_ticker(holdings), height=360)


def render_realized_tab(realized_df: pd.DataFrame, holdings: pd.DataFrame) -> None:
    st.subheader("Realized P/L")
    st.caption("SELL transactions are matched to BUY lots using FIFO by account_id and ticker. Closed positions remain visible when enabled and keep realized P/L and historical dividends.")
    c1, c2 = st.columns(2)
    with c1:
        st.plotly_chart(make_realized_chart(realized_df, "Ticker"), use_container_width=True, key="realized_by_ticker")
    with c2:
        group = "Account ID"
        st.plotly_chart(make_realized_chart(realized_df, group), use_container_width=True, key="realized_by_account")
    st.markdown("### Realized Lot Matches")
    style_money_table(realized_df, height=480)
    st.markdown("### Closed Position Performance incl. Dividends")
    if holdings is None or holdings.empty:
        st.info("No closed position data.")
    else:
        closed = holdings[holdings["Holding Status"] == "Closed"].copy()
        if closed.empty:
            st.info("No closed positions in the selected filters.")
        else:
            style_money_table(closed[[c for c in ["owner", "Account ID", "account_name", "Ticker", "Realized P/L", "Actual Dividends", "Total Return incl. Dividends", "Holding Status"] if c in closed.columns]], height=320)


def render_dividend_tab(holdings: pd.DataFrame, dividends: pd.DataFrame, upcoming: pd.DataFrame, dividend_analysis: Dict[str, Dict[str, Any]]) -> None:
    st.subheader("Dividend")
    st.markdown("<div class='warning-box'><b>Dividend date policy:</b> yfinance future dividend dates are not treated as confirmed. Pattern-derived dates are labeled Estimated; unavailable dates are Unknown.</div>", unsafe_allow_html=True)
    st.markdown("### Actual Dividend Payments")
    c1, c2 = st.columns(2)
    with c1:
        st.plotly_chart(make_monthly_actual_dividend_chart(dividends), use_container_width=True, key="div_monthly_actual")
    with c2:
        st.plotly_chart(make_cumulative_dividend_chart(dividends), use_container_width=True, key="div_cumulative_actual")
    c3, c4 = st.columns(2)
    if dividends is not None and not dividends.empty:
        by_ticker = dividends.groupby("ticker", as_index=False)["net_amount"].sum().rename(columns={"ticker": "Ticker", "net_amount": "Actual Dividends"})
        div_enriched = enrich_with_accounts(dividends, holdings.rename(columns={"Account ID": "account_id"}) if False else st.session_state.get("_accounts_clean", pd.DataFrame()))
    else:
        by_ticker = pd.DataFrame()
        div_enriched = pd.DataFrame()
    with c3:
        st.plotly_chart(make_bar_chart(by_ticker, "Ticker", "Actual Dividends", "Actual Dividends by Ticker"), use_container_width=True, key="div_by_ticker")
    with c4:
        if not div_enriched.empty and "account_id" in div_enriched.columns:
            by_account = div_enriched.groupby("account_id", as_index=False)["net_amount"].sum().rename(columns={"account_id": "Account ID", "net_amount": "Actual Dividends"})
        else:
            by_account = pd.DataFrame()
        st.plotly_chart(make_bar_chart(by_account, "Account ID", "Actual Dividends", "Actual Dividends by Account ID", color="Account ID"), use_container_width=True, key="div_by_account")
    st.markdown("### Actual Dividend Table")
    style_money_table(dividends, height=320)

    st.markdown("### Estimated Dividend Forecast")
    c5, c6 = st.columns(2)
    with c5:
        st.plotly_chart(make_monthly_estimated_dividend_calendar(upcoming), use_container_width=True, key="div_monthly_estimated")
    with c6:
        est = holdings[holdings["Holding Status"] == "Active"].groupby("Ticker", as_index=False)["Estimated Annual Dividend"].sum() if holdings is not None and not holdings.empty else pd.DataFrame()
        st.plotly_chart(make_bar_chart(est, "Ticker", "Estimated Annual Dividend", "Estimated Annual Dividend by Ticker"), use_container_width=True, key="div_est_by_ticker")
    st.markdown("### Upcoming Estimated Dividend Table")
    style_money_table(upcoming, height=320)

    st.markdown("### Estimated vs Actual Last 12M")
    if holdings is None or holdings.empty:
        st.info("No data available.")
    else:
        est12 = holdings.groupby("Ticker", as_index=False)["Estimated Annual Dividend"].sum().rename(columns={"Estimated Annual Dividend": "Estimated Annual Dividend"})
        if dividends is not None and not dividends.empty:
            d = dividends.copy()
            d["payment_date"] = pd.to_datetime(d["payment_date"], errors="coerce")
            d = d[d["payment_date"] >= pd.Timestamp(TODAY - timedelta(days=365))]
            act12 = d.groupby("ticker", as_index=False)["net_amount"].sum().rename(columns={"ticker": "Ticker", "net_amount": "Actual Last 12M Dividends"})
        else:
            act12 = pd.DataFrame(columns=["Ticker", "Actual Last 12M Dividends"])
        comp = est12.merge(act12, on="Ticker", how="outer").fillna(0.0)
        comp["Difference"] = comp["Actual Last 12M Dividends"] - comp["Estimated Annual Dividend"]
        style_money_table(comp, height=300)


def render_price_tab(transactions: pd.DataFrame, holdings: pd.DataFrame, online_data: Dict[str, Dict[str, Any]], benchmark: str) -> None:
    st.subheader("Price Trend")
    tickers = sorted(transactions["ticker"].dropna().astype(str).unique().tolist()) if transactions is not None and not transactions.empty else []
    if not tickers:
        st.info("No tickers available.")
        return
    selected = st.selectbox("Selected Ticker", tickers)
    render_market_session_quotes({selected: online_data.get(selected, {}).get("price", {})}, [])
    st.caption("Historical trend below uses daily regular-session closes; live session observations are shown above.")
    st.plotly_chart(make_price_chart(selected, online_data, transactions, holdings), use_container_width=True, key="price_selected_chart")
    st.plotly_chart(make_normalized_chart(tickers, online_data, benchmark), use_container_width=True, key="price_normalized_chart")
    st.plotly_chart(make_drawdown_chart(tickers, online_data), use_container_width=True, key="price_drawdown_chart")


def render_data_manager(accounts_clean: pd.DataFrame, tx_clean: pd.DataFrame, div_clean: pd.DataFrame, cash_clean: pd.DataFrame, data_quality: pd.DataFrame) -> None:
    st.subheader("Data Manager")
    st.markdown("### Data Quality Check")
    st.caption("Review data quality issues before editing account, transaction, or dividend CSV data.")
    if data_quality is None or data_quality.empty:
        st.success("No data quality issues detected.")
    else:
        dq_errors = int((data_quality["Severity"] == "Error").sum()) if "Severity" in data_quality.columns else 0
        dq_warnings = int((data_quality["Severity"] == "Warning").sum()) if "Severity" in data_quality.columns else 0
        dq_infos = int((data_quality["Severity"] == "Info").sum()) if "Severity" in data_quality.columns else 0
        qc1, qc2, qc3 = st.columns(3)
        qc1.metric("Errors", dq_errors)
        qc2.metric("Warnings", dq_warnings)
        qc3.metric("Info", dq_infos)
        style_quality_table(data_quality, height=360)
    st.markdown("---")
    st.markdown("### Accounts Manager")
    st.code("account_id,owner,account_name,broker,account_type,tax_bucket,currency,is_active,note", language="text")
    acct_base = accounts_clean[ACCOUNT_COLUMNS].copy() if accounts_clean is not None and not accounts_clean.empty else pd.DataFrame(columns=ACCOUNT_COLUMNS)
    edited_accounts = st.data_editor(
        acct_base,
        use_container_width=True,
        num_rows="dynamic",
        height=280,
        column_config={
            "account_id": st.column_config.TextColumn("account_id", required=True),
            "owner": st.column_config.TextColumn("owner", required=True),
            "account_name": st.column_config.TextColumn("account_name", required=True),
            "broker": st.column_config.TextColumn("broker"),
            "account_type": st.column_config.TextColumn("account_type"),
            "tax_bucket": st.column_config.SelectboxColumn("tax_bucket", options=["Retirement", "Taxable", "Unclassified"]),
            "currency": st.column_config.TextColumn("currency"),
            "is_active": st.column_config.CheckboxColumn("is_active"),
            "note": st.column_config.TextColumn("note"),
        },
        key="accounts_editor",
    )
    a1, a2, a3 = st.columns(3)
    with a1:
        if st.button("Apply Edited Accounts", type="primary", use_container_width=True):
            st.session_state.accounts_df = normalize_accounts(drop_fully_empty_rows(edited_accounts))
            st.session_state.accounts_source = "edited in Data Manager"
            st.session_state.accounts_source_type = "edited"
            st.session_state.accounts_signature = f"edited_accounts::{datetime.now(ET).timestamp()}"
            st.success("Edited accounts applied to current session.")
            st.rerun()
    with a2:
        st.download_button("Download accounts.csv", data=to_csv_bytes(normalize_accounts(drop_fully_empty_rows(edited_accounts))), file_name=ACCOUNTS_CSV_NAME, mime="text/csv", use_container_width=True)
    with a3:
        if st.button("Save to local accounts.csv", use_container_width=True):
            try:
                normalize_accounts(drop_fully_empty_rows(edited_accounts)).to_csv(BASE_DIR / ACCOUNTS_CSV_NAME, index=False, encoding="utf-8-sig")
                load_file_into_session("accounts")
                st.success("Saved accounts.csv locally.")
                st.rerun()
            except Exception as exc:
                st.error(f"Could not save accounts.csv: {exc}")

    st.markdown("### Add New Account")
    with st.form("add_account_form", clear_on_submit=True):
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            new_account_id = st.text_input("Account ID", value="")
            new_owner = st.text_input("Owner", value="Me")
        with c2:
            new_account_name = st.text_input("Account Name", value="")
            new_broker = st.text_input("Broker", value="Fidelity")
        with c3:
            new_account_type = st.text_input("Account Type", value="Taxable Brokerage")
            new_tax_bucket = st.selectbox("Tax Bucket", ["Retirement", "Taxable", "Unclassified"], index=1)
        with c4:
            new_currency = st.text_input("Currency", value="USD")
            new_note = st.text_input("Account Note", value="")
        if st.form_submit_button("Add Account", type="primary"):
            row = pd.DataFrame([{"account_id": new_account_id, "owner": new_owner, "account_name": new_account_name, "broker": new_broker, "account_type": new_account_type, "tax_bucket": new_tax_bucket, "currency": new_currency, "is_active": True, "note": new_note}])
            current = normalize_accounts(drop_fully_empty_rows(st.session_state.accounts_df))
            st.session_state.accounts_df = pd.concat([current, row], ignore_index=True)
            st.session_state.accounts_source = "edited in Data Manager"
            st.session_state.accounts_source_type = "edited"
            st.session_state.accounts_signature = f"edited_accounts::{datetime.now(ET).timestamp()}"
            st.success("New account added.")
            st.rerun()

    st.markdown("---")
    st.markdown("### Portfolio Transactions Manager")
    st.code("transaction_date,transaction_type,ticker,shares,price,fee,account_id,note", language="text")
    tx_base = tx_clean[TX_COLUMNS].copy() if tx_clean is not None and not tx_clean.empty else pd.DataFrame(columns=TX_COLUMNS)
    account_ids = sorted(accounts_clean["account_id"].dropna().astype(str).unique().tolist()) if accounts_clean is not None and not accounts_clean.empty else ["DEFAULT"]
    edited_tx = st.data_editor(
        tx_base,
        use_container_width=True,
        num_rows="dynamic",
        height=320,
        column_config={
            "transaction_date": st.column_config.DateColumn("transaction_date", format="YYYY-MM-DD"),
            "transaction_type": st.column_config.SelectboxColumn("transaction_type", options=TRANSACTION_TYPES),
            "ticker": st.column_config.TextColumn("ticker", required=True),
            "shares": st.column_config.NumberColumn("shares", min_value=0.000001, step=1.0, format="%.6f"),
            "price": st.column_config.NumberColumn("price", min_value=0.000001, step=0.01, format="%.4f"),
            "fee": st.column_config.NumberColumn("fee", step=0.01, format="%.4f"),
            "account_id": st.column_config.SelectboxColumn("account_id", options=account_ids),
            "note": st.column_config.TextColumn("note"),
        },
        key="transaction_editor",
    )
    t1, t2, t3 = st.columns(3)
    with t1:
        if st.button("Apply Edited Transactions", type="primary", use_container_width=True):
            normalized, _ = migrate_transaction_schema(drop_fully_empty_rows(edited_tx))
            normalized["ticker"] = normalized["ticker"].astype("string").fillna("").str.strip().str.upper()
            normalized["account_id"] = normalized["account_id"].map(clean_id)
            st.session_state.portfolio_df = normalized
            st.session_state.portfolio_source = "edited in Data Manager"
            st.session_state.portfolio_source_type = "edited"
            st.session_state.portfolio_signature = f"edited_portfolio::{datetime.now(ET).timestamp()}"
            st.success("Edited transactions applied.")
            st.rerun()
    with t2:
        st.download_button("Download portfolio.csv", data=to_csv_bytes(migrate_transaction_schema(drop_fully_empty_rows(edited_tx))[0]), file_name=PORTFOLIO_CSV_NAME, mime="text/csv", use_container_width=True)
    with t3:
        if st.button("Save to local portfolio.csv", use_container_width=True):
            try:
                migrate_transaction_schema(drop_fully_empty_rows(edited_tx))[0].to_csv(BASE_DIR / PORTFOLIO_CSV_NAME, index=False, encoding="utf-8-sig")
                load_file_into_session("portfolio")
                st.success("Saved portfolio.csv locally.")
                st.rerun()
            except Exception as exc:
                st.error(f"Could not save portfolio.csv: {exc}")

    st.markdown("### Add New Transaction")
    with st.form("add_transaction_form", clear_on_submit=True):
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            new_date = st.date_input("Date", value=TODAY)
            new_type = st.selectbox("Type", TRANSACTION_TYPES)
        with c2:
            new_ticker = st.text_input("Ticker", value="")
            new_account_id = st.selectbox("Account ID", account_ids)
        with c3:
            new_shares = st.number_input("Shares", min_value=0.000001, value=1.0, step=1.0, format="%.6f")
            new_price = st.number_input("Price", min_value=0.000001, value=1.0, step=0.01, format="%.4f")
        with c4:
            new_fee = st.number_input("Fee", value=0.0, step=0.01, format="%.4f")
            new_note = st.text_input("Note", value="")
        if st.form_submit_button("Add Transaction", type="primary"):
            row = pd.DataFrame([{"transaction_date": new_date, "transaction_type": new_type, "ticker": new_ticker.strip().upper(), "shares": new_shares, "price": new_price, "fee": new_fee, "account_id": new_account_id, "note": new_note}])
            current, _ = migrate_transaction_schema(drop_fully_empty_rows(st.session_state.portfolio_df))
            st.session_state.portfolio_df = pd.concat([current, row], ignore_index=True)
            st.session_state.portfolio_source = "edited in Data Manager"
            st.session_state.portfolio_source_type = "edited"
            st.session_state.portfolio_signature = f"edited_portfolio::{datetime.now(ET).timestamp()}"
            st.success("New transaction added.")
            st.rerun()

    st.markdown("---")
    st.markdown("### Dividend Payments Manager")
    st.code("payment_date,ticker,net_amount,account_id,note", language="text")
    div_base = div_clean[DIV_COLUMNS].copy() if div_clean is not None and not div_clean.empty else pd.DataFrame(columns=DIV_COLUMNS)
    edited_div = st.data_editor(
        div_base,
        use_container_width=True,
        num_rows="dynamic",
        height=300,
        column_config={
            "payment_date": st.column_config.DateColumn("payment_date", format="YYYY-MM-DD"),
            "ticker": st.column_config.TextColumn("ticker", required=True),
            "net_amount": st.column_config.NumberColumn("net_amount", step=0.01, format="%.4f"),
            "account_id": st.column_config.SelectboxColumn("account_id", options=account_ids),
            "note": st.column_config.TextColumn("note"),
        },
        key="dividend_editor",
    )
    d1, d2, d3 = st.columns(3)
    with d1:
        if st.button("Apply Edited Dividends", type="primary", use_container_width=True):
            normalized, _ = migrate_dividend_schema(drop_fully_empty_rows(edited_div))
            normalized["ticker"] = normalized["ticker"].astype("string").fillna("").str.strip().str.upper()
            normalized["account_id"] = normalized["account_id"].map(clean_id)
            st.session_state.dividends_df = normalized
            st.session_state.dividends_source = "edited in Data Manager"
            st.session_state.dividends_source_type = "edited"
            st.session_state.dividends_signature = f"edited_dividends::{datetime.now(ET).timestamp()}"
            st.success("Edited dividends applied.")
            st.rerun()
    with d2:
        st.download_button("Download dividends.csv", data=to_csv_bytes(migrate_dividend_schema(drop_fully_empty_rows(edited_div))[0]), file_name=DIVIDENDS_CSV_NAME, mime="text/csv", use_container_width=True)
    with d3:
        if st.button("Save to local dividends.csv", use_container_width=True):
            try:
                migrate_dividend_schema(drop_fully_empty_rows(edited_div))[0].to_csv(BASE_DIR / DIVIDENDS_CSV_NAME, index=False, encoding="utf-8-sig")
                load_file_into_session("dividends")
                st.success("Saved dividends.csv locally.")
                st.rerun()
            except Exception as exc:
                st.error(f"Could not save dividends.csv: {exc}")

    st.markdown("### Add New Dividend Payment")
    with st.form("add_dividend_form", clear_on_submit=True):
        dc1, dc2, dc3, dc4 = st.columns(4)
        with dc1:
            new_payment_date = st.date_input("Payment Date", value=TODAY, key="new_div_payment_date")
        with dc2:
            new_div_ticker = st.text_input("Dividend Ticker", value="")
            new_div_account_id = st.selectbox("Dividend Account ID", account_ids)
        with dc3:
            new_net_amount = st.number_input("Net Amount", value=0.01, step=0.01, format="%.4f")
        with dc4:
            new_div_note = st.text_input("Dividend Note", value="")
        if st.form_submit_button("Add Dividend Payment", type="primary"):
            row = pd.DataFrame([{"payment_date": new_payment_date, "ticker": new_div_ticker.strip().upper(), "net_amount": new_net_amount, "account_id": new_div_account_id, "note": new_div_note}])
            current, _ = migrate_dividend_schema(drop_fully_empty_rows(st.session_state.dividends_df))
            st.session_state.dividends_df = pd.concat([current, row], ignore_index=True)
            st.session_state.dividends_source = "edited in Data Manager"
            st.session_state.dividends_source_type = "edited"
            st.session_state.dividends_signature = f"edited_dividends::{datetime.now(ET).timestamp()}"
            st.success("New dividend payment added.")
            st.rerun()

    st.markdown("---")
    st.markdown("### Cash Events Manager")
    st.caption("Use INITIAL_BALANCE as the end-of-day cash baseline. For Total Return, add NET_INVESTED_CAPITAL=amount (confirmed lifetime net deposits through that date) or CAPITAL_HISTORY_COMPLETE (complete reconciled funding history) to its existing note. Later funding is calculated automatically.")
    st.code("date,account_id,event_type,amount,cash_label,annual_yield,note", language="text")
    cash_base = cash_clean[CASH_COLUMNS].copy() if cash_clean is not None and not cash_clean.empty else pd.DataFrame(columns=CASH_COLUMNS)
    edited_cash = st.data_editor(
        cash_base,
        use_container_width=True,
        num_rows="dynamic",
        height=300,
        column_config={
            "date": st.column_config.DateColumn("date", format="YYYY-MM-DD"),
            "account_id": st.column_config.SelectboxColumn("account_id", options=account_ids),
            "event_type": st.column_config.SelectboxColumn("event_type", options=CASH_EVENT_TYPES),
            "amount": st.column_config.NumberColumn("amount", step=0.01, format="%.4f"),
            "cash_label": st.column_config.TextColumn("cash_label"),
            "annual_yield": st.column_config.NumberColumn("annual_yield", step=0.0001, format="%.4f"),
            "note": st.column_config.TextColumn("note"),
        },
        key="cash_events_editor",
    )
    ce1, ce2, ce3 = st.columns(3)
    with ce1:
        if st.button("Apply Edited Cash Events", type="primary", use_container_width=True):
            normalized, _ = migrate_cash_event_schema(drop_fully_empty_rows(edited_cash))
            normalized["account_id"] = normalized["account_id"].map(clean_id)
            normalized["event_type"] = normalized["event_type"].astype("string").fillna("").str.strip().str.upper()
            normalized["annual_yield"] = normalized["annual_yield"].map(normalize_annual_yield)
            st.session_state.cash_events_df = normalized
            st.session_state.cash_events_source = "edited in Data Manager"
            st.session_state.cash_events_source_type = "edited"
            st.session_state.cash_events_signature = f"edited_cash_events::{datetime.now(ET).timestamp()}"
            st.success("Edited cash events applied.")
            st.rerun()
    with ce2:
        st.download_button("Download cash_events.csv", data=to_csv_bytes(migrate_cash_event_schema(drop_fully_empty_rows(edited_cash))[0]), file_name=CASH_EVENTS_CSV_NAME, mime="text/csv", use_container_width=True)
    with ce3:
        if st.button("Save to local cash_events.csv", use_container_width=True):
            try:
                migrate_cash_event_schema(drop_fully_empty_rows(edited_cash))[0].to_csv(BASE_DIR / CASH_EVENTS_CSV_NAME, index=False, encoding="utf-8-sig")
                load_file_into_session("cash_events")
                st.success("Saved cash_events.csv locally.")
                st.rerun()
            except Exception as exc:
                st.error(f"Could not save cash_events.csv: {exc}")

    st.markdown("### Add New Cash Event")
    with st.form("add_cash_event_form", clear_on_submit=True):
        ca1, ca2, ca3, ca4 = st.columns(4)
        with ca1:
            new_cash_date = st.date_input("Cash Event Date", value=TODAY, key="new_cash_date")
            new_cash_account_id = st.selectbox("Cash Account ID", account_ids)
        with ca2:
            new_cash_event_type = st.selectbox("Cash Event Type", CASH_EVENT_TYPES)
            new_cash_label = st.text_input("Cash Label", value="SPAXX")
        with ca3:
            new_cash_amount = st.number_input("Cash Amount", value=0.01, step=0.01, format="%.4f")
            new_cash_yield = st.number_input("Annual Yield", value=0.0349, step=0.0001, format="%.4f")
        with ca4:
            new_cash_note = st.text_input("Cash Note", value="")
        if st.form_submit_button("Add Cash Event", type="primary"):
            row = pd.DataFrame([{
                "date": new_cash_date,
                "account_id": new_cash_account_id,
                "event_type": new_cash_event_type,
                "amount": new_cash_amount,
                "cash_label": new_cash_label,
                "annual_yield": normalize_annual_yield(new_cash_yield),
                "note": new_cash_note,
            }])
            current, _ = migrate_cash_event_schema(drop_fully_empty_rows(st.session_state.cash_events_df))
            st.session_state.cash_events_df = pd.concat([current, row], ignore_index=True)
            st.session_state.cash_events_source = "edited in Data Manager"
            st.session_state.cash_events_source_type = "edited"
            st.session_state.cash_events_signature = f"edited_cash_events::{datetime.now(ET).timestamp()}"
            st.success("New cash event added.")
            st.rerun()

    st.markdown("---")
    st.markdown("### Migration Notes")
    st.markdown(
        """
        - `accounts.csv` is the account master. Do not use real account numbers; use aliases such as `ME_FID_ROTH`.
        - `portfolio.csv` uses `account_id` and stores only `BUY` / `SELL` transactions.
        - `dividends.csv` uses `account_id` and stores actual net dividend payments.
        - `cash_events.csv` stores account-level cash baselines, external cash events, and sweep/MMF interest such as SPAXX.
        - `INITIAL_BALANCE` is treated as the confirmed cash balance on that date; earlier BUY/SELL/dividend activity is excluded from cash calculations.
        - SELL transactions use positive shares and are FIFO-matched within the same `account_id + ticker`.
        - Closed positions are hidden by default, excluded from future dividend projections, and included in realized/dividend-inclusive performance.
        """
    )


def main() -> None:
    inject_css()
    initialize_session_state()
    if "last_online_refresh" not in st.session_state:
        st.session_state.last_online_refresh = "Not refreshed in this session"

    accounts_clean, account_quality, account_valid_mask = validate_accounts(st.session_state.accounts_df)
    valid_account_ids = accounts_clean.loc[account_valid_mask, "account_id"].tolist() if not accounts_clean.empty and not account_valid_mask.empty else []
    tx_clean, tx_quality, tx_valid_mask, tx_migrated = clean_and_validate_transactions(st.session_state.portfolio_df, valid_account_ids)
    known_tickers = tx_clean["ticker"].dropna().astype(str).unique().tolist() if not tx_clean.empty else []
    div_clean, div_quality, div_valid_mask, div_migrated = clean_and_validate_dividends(st.session_state.dividends_df, valid_account_ids, known_tickers)
    cash_clean, cash_quality, cash_valid_mask, cash_migrated = clean_and_validate_cash_events(st.session_state.cash_events_df, valid_account_ids)

    st.session_state["_accounts_clean"] = accounts_clean
    controls = render_sidebar(accounts_clean, tx_clean)

    # Apply filters after validation. Unknown-account rows are retained but metadata becomes Unmapped.
    tx_valid = tx_clean.loc[tx_valid_mask].copy() if not tx_valid_mask.empty else pd.DataFrame(columns=TX_COLUMNS)
    div_valid = div_clean.loc[div_valid_mask].copy() if not div_valid_mask.empty else pd.DataFrame(columns=DIV_COLUMNS)
    tx_valid = _through_date(tx_valid, "transaction_date", TODAY)
    div_valid = _through_date(div_valid, "payment_date", TODAY)
    filtered_tx = filter_frame_by_controls(tx_valid, controls)
    filtered_div = filtered_dividends(div_valid, controls)
    cash_valid = cash_clean.loc[cash_valid_mask].copy() if not cash_valid_mask.empty else pd.DataFrame(columns=CASH_COLUMNS)
    cash_valid = _through_date(cash_valid, "date", TODAY)
    cash_controls = dict(controls)
    cash_controls["tickers"] = []
    filtered_tx_for_cash = filter_frame_by_controls(tx_valid, cash_controls)
    filtered_div_for_cash = filtered_dividends(div_valid, cash_controls)
    filtered_cash = filtered_cash_events(cash_valid, cash_controls)
    filtered_accounts = accounts_clean.copy()
    if controls.get("owners"):
        filtered_accounts = filtered_accounts[filtered_accounts["owner"].astype(str).isin(controls["owners"])]
    if controls.get("tax_buckets"):
        filtered_accounts = filtered_accounts[filtered_accounts["tax_bucket"].astype(str).isin(controls["tax_buckets"])]
    if controls.get("account_types"):
        filtered_accounts = filtered_accounts[filtered_accounts["account_type"].astype(str).isin(controls["account_types"])]
    if controls.get("account_ids"):
        filtered_accounts = filtered_accounts[filtered_accounts["account_id"].astype(str).isin(controls["account_ids"])]

    tickers = sorted(filtered_tx["ticker"].dropna().astype(str).unique().tolist()) if not filtered_tx.empty else []
    rules, alert_quality = normalize_price_alerts(st.session_state.price_alerts_df)
    batch_tickers = set(tickers)
    if controls["benchmark"] and controls["benchmark"] != "None":
        batch_tickers.add(controls["benchmark"])
    if controls["auto_refresh_running"] and not rules.empty:
        batch_tickers.update(rules.loc[rules["enabled"], "ticker"])
    with st.spinner("Refreshing online market data..."):
        overnight_batch = fetch_overnight_batch(tuple(sorted(batch_tickers))) if session_at(datetime.now(ET)) == "OVERNIGHT" else None
        online_data, online_quality = fetch_all_online_data(tickers, controls["period"], controls["benchmark"], overnight_batch)
        if st.session_state.last_online_refresh == "Not refreshed in this session":
            st.session_state.last_online_refresh = now_et_str()

    # Alert tickers are independent of portfolio positions and sidebar ticker filters.
    st.session_state._price_alert_rules = rules
    st.session_state._price_alert_monitor_enabled = bool(controls["auto_refresh_running"])
    alert_quotes = {}
    if controls["auto_refresh_running"] and not rules.empty:
        alert_quotes = collect_alert_quotes(rules, online_data, overnight_batch)
        statuses, latches, new_events = evaluate_price_alerts(
            rules, alert_quotes,
            st.session_state.get("price_alert_latches", {}),
            now_et_str(),
        )
        st.session_state.price_alert_latches = latches
        st.session_state.price_alert_statuses = statuses
        if new_events:
            recent = st.session_state.get("price_alert_events", [])
            st.session_state.price_alert_events = (recent + new_events)[-100:]
            for event in new_events:
                message = f"PRICE ALERT: {event['Ticker']} {event['Direction']} ${event['Target Price']:,.2f} — ${event['Current Price']:,.2f}"
                st.toast(message, icon="🔔")
    # Alerts are paused whenever Auto Refresh is disabled or unavailable.

    tx_detail, realized_df, holdings, dividend_analysis, summary = build_portfolio_tables(filtered_tx, filtered_div, filtered_accounts, online_data, controls["dividend_mode"])
    cash_table = build_cash_table(filtered_cash, filtered_tx_for_cash, filtered_div_for_cash, filtered_accounts, holdings)
    summary = apply_cash_summary(summary, cash_table)
    # Ticker-filtered holdings and whole-account cash cannot form an account return.
    full_tickers = set(filtered_tx_for_cash["ticker"].astype(str)) | set(filtered_div_for_cash["ticker"].astype(str))
    shown_tickers = set(filtered_tx["ticker"].astype(str)) | set(filtered_div["ticker"].astype(str))
    # Default sidebar selects every transaction ticker; dividends-only tickers must
    # also be included for the full-account calculation, not treated as a subset.
    tx_tickers = set(tx_clean["ticker"].dropna().astype(str))
    selected_tickers = set(controls.get("tickers") or [])
    ticker_subset = bool(selected_tickers and not tx_tickers.issubset(selected_tickers) and full_tickers != shown_tickers)
    ledger_errors = any(q is not None and not q.empty and (
        q["Severity"].astype(str).str.lower().eq("error") | q["Column"].astype(str).str.lower().str.contains("duplicate", regex=False)
    ).any() for q in (account_quality, tx_quality, div_quality, cash_quality))
    summary = apply_simple_cumulative_return(
        summary, filtered_cash, filtered_tx_for_cash, filtered_div_for_cash,
        filtered_accounts, holdings, cash_table, online_data,
        ticker_subset=ticker_subset, ledger_errors=ledger_errors,
    )
    active_tickers = set(holdings.loc[holdings["Holding Status"] == "Active", "Ticker"]) if not holdings.empty else set()
    market_quotes = {t: online_data[t]["price"] for t in active_tickers if t in online_data}
    market_quotes.update(alert_quotes)
    upcoming = build_upcoming_dividends(holdings, dividend_analysis, days=90)

    quality_frames = [q for q in [account_quality, tx_quality, div_quality, cash_quality, online_quality, alert_quality] if q is not None and not q.empty]
    data_quality = pd.concat(quality_frames, ignore_index=True) if quality_frames else pd.DataFrame(columns=["Severity", "Row", "Column", "Raw Value", "Issue"])

    render_header(st.session_state.last_online_refresh)

    tabs = st.tabs(["Overview", "Accounts", "Holdings", "Realized P/L", "Dividend", "Price Trend", "Data Manager"])
    with tabs[0]:
        render_overview(holdings, realized_df, filtered_div, upcoming, summary, controls["concentration_threshold"], cash_table, market_quotes)
    with tabs[1]:
        render_accounts_tab(holdings, filtered_accounts, filtered_div)
    with tabs[2]:
        render_holdings_tab(holdings, controls["show_closed"])
    with tabs[3]:
        render_realized_tab(realized_df, holdings)
    with tabs[4]:
        render_dividend_tab(holdings, filtered_div, upcoming, dividend_analysis)
    with tabs[5]:
        render_price_tab(filtered_tx, holdings, online_data, controls["benchmark"])
    with tabs[6]:
        render_data_manager(accounts_clean, tx_clean, div_clean, cash_clean, data_quality)

    render_source_footer(st.session_state.last_online_refresh)


if __name__ == "__main__":
    main()
