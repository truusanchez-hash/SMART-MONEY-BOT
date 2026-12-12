import os


def _b(name, default):
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "si", "sí")


def _f(name, default):
    return float(os.getenv(name, default))


def _i(name, default):
    return int(float(os.getenv(name, default)))


class Config:
    tg_token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    tg_chat = os.getenv("TELEGRAM_CHAT_ID", "")

    exchanges = [e.strip().lower() for e in os.getenv("EXCHANGES", "bingx,mexc").split(",") if e.strip()]
    timeframe = os.getenv("TIMEFRAME", "5m")
    htf = os.getenv("HTF", "4h")
    top_n = _i("TOP_N", 150)
    min_vol = _f("MIN_VOL_USDT", 3_000_000)
    concurrency = _i("CONCURRENCY", 8)
    candles = _i("CANDLES", 300)

    ob_len = _i("OB_LOOKBACK", 7)
    ob_keep = _i("OB_KEEP", 4)
    ob_pos = os.getenv("OB_POSITION", "Preciso")
    fvg_min_atr = _f("FVG_MIN_ATR", 0.4)
    pd_len = _i("PD_LEN", 60)

    min_score = _f("MIN_SCORE", 6.0)
    vol_mult = _f("VOL_MULT", 1.5)
    sl_buf = _f("SL_ATR_BUFFER", 0.25)
    max_risk = _f("MAX_RISK_PCT", 3.0)
    rr1 = _f("RR_TP1", 1.5)
    rr2 = _f("RR_TP2", 3.0)
    cooldown_min = _i("COOLDOWN_MIN", 180)

    funding_extreme = _f("FUNDING_EXTREME", 0.0002)
    adaptive = _b("ADAPTIVE", True)
    stats_hours = _f("STATS_HOURS", 12)

    data_dir = os.getenv("DATA_DIR", "data")


cfg = Config()
