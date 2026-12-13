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
    timeframe = os.getenv("TIMEFRAME", "15m")
    htf = os.getenv("HTF", "4h")
    top_n = _i("TOP_N", 150)
    min_vol = _f("MIN_VOL_USDT", 5_000_000)
    concurrency = _i("CONCURRENCY", 5)
    candles = _i("CANDLES", 300)

    ob_len = _i("OB_LOOKBACK", 7)
    ob_keep = _i("OB_KEEP", 4)
    ob_pos = os.getenv("OB_POSITION", "Preciso")
    fvg_min_atr = _f("FVG_MIN_ATR", 0.4)
    pd_len = _i("PD_LEN", 60)

    min_score = _f("MIN_SCORE", 8.5)
    vol_mult = _f("VOL_MULT", 1.5)
    sl_buf = _f("SL_ATR_BUFFER", 0.25)
    max_risk = _f("MAX_RISK_PCT", 2.5)      # SL máximo en % del precio
    rr1 = _f("RR_TP1", 2.0)
    rr2 = _f("RR_TP2", 3.5)
    cooldown_min = _i("COOLDOWN_MIN", 180)
    expire_candles = _i("EXPIRE_CANDLES", 96)

    # ---- Filtros de calidad (puertas duras, además del score) ----
    min_features = _i("MIN_FEATURES", 5)              # confluencias mínimas
    min_core = _i("MIN_CORE", 1)                      # al menos N de: liq_grab, fvg, absorption, div, flow_real
    min_rel_vol = _f("MIN_REL_VOL", 1.0)              # volumen relativo mínimo de la vela de señal
    require_pd = _b("REQUIRE_PD", True)               # long en descuento / short en premium
    htf_block_counter = _b("HTF_BLOCK_COUNTER", True) # bloquea señales contra la tendencia 4H
    htf_neutral_penalty = _f("HTF_NEUTRAL_PENALTY", 1.0)  # +score exigido si 4H es neutral
    btc_filter = _b("BTC_FILTER", True)               # no long en alts con BTC en tendencia bajista (y viceversa)
    min_risk_pct = _f("MIN_RISK_PCT", 0.4)            # SL mínimo en % (comisiones/slippage se comen stops cortos)
    min_risk_atr = _f("MIN_RISK_ATR", 0.6)            # SL mínimo en ATRs
    max_zone_atr = _f("MAX_ZONE_ATR", 3.0)            # altura máx. de la zona en ATRs
    max_zone_age = _i("MAX_ZONE_AGE", 150)            # antigüedad máx. de la zona (velas)
    max_touches = _i("MAX_ZONE_TOUCHES", 2)           # toques previos máx. a la zona
    min_close_pos = _f("MIN_CLOSE_POS", 0.6)          # cierre en el 60% favorable del rango de la vela
    max_signals_cycle = _i("MAX_SIGNALS_CYCLE", 3)    # solo las N mejores por ciclo
    max_signals_day = _i("MAX_SIGNALS_DAY", 8)        # tope diario de señales enviadas
    send_no_edge = _b("SEND_NO_EDGE", False)          # False: sin ventaja estadística => seguimiento silencioso

    # ---- Régimen de volatilidad implícita (DVOL de Deribit; ver dvol_regimen.py) ----
    dvol_filter = _b("DVOL_FILTER", True)             # activa el filtro (si Deribit falla, no bloquea nada)
    dvol_thr_extremo = _f("DVOL_THR_EXTREMO", 1.0)    # +score exigido cuando DVOL está en percentil extremo

    funding_extreme = _f("FUNDING_EXTREME", 0.0002)
    adaptive = _b("ADAPTIVE", True)
    stats_hours = _f("STATS_HOURS", 6)

    # Gestión de riesgo (% del capital)
    capital = _f("CAPITAL_USD", 10000)
    default_risk_pct = _f("DEFAULT_RISK_PCT", 0.5)   # riesgo/señal hasta tener >=30 señales resueltas
    max_risk_pct = _f("MAX_RISK_PER_TRADE_PCT", 1.0)  # techo de half-Kelly
    max_heat_pct = _f("MAX_HEAT_PCT", 6.0)            # riesgo total abierto
    max_group_pct = _f("MAX_GROUP_RISK_PCT", 2.0)     # riesgo abierto por grupo correlacionado
    max_leverage = _f("MAX_LEVERAGE", 5.0)            # techo de nocional / capital por señal

    data_dir = os.getenv("DATA_DIR", "data")


cfg = Config()
