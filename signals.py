"""Toque de zona (OB) + rechazo + confluencias (régimen, liquidez, order flow)."""
from dataclasses import dataclass, field

import numpy as np

from indicators import atr, candle_delta, ema
from liquidity import detect_liquidity_grab, detect_liquidity_pools, liquidity_target
from orderflow import absorption
from regime import Regime, regime_params
from settings import cfg
from zones import find_fvgs, find_order_blocks

CORE = {"liq_grab", "fvg", "absorption", "div", "flow_real"}


@dataclass
class Candidate:
    exchange: str
    symbol: str
    base: str
    side: str
    entry: float
    sl: float
    tp1: float
    tp2: float
    zone_top: float
    zone_btm: float
    atr: float
    rel_vol: float
    ts: int
    funding: float = 0.0
    exchanges: list = field(default_factory=list)
    features: set = field(default_factory=set)
    score: float = 0.0
    regime: str = "ranging"
    thr_adj: float = 0.0
    htf: int = 0          # +1 / -1 / 0 tendencia 4H
    dvol: str = ""        # régimen DVOL al detectar (COMPRIMIDA/NORMAL/ALTA/EXTREMA, "" si no disponible)


def analyze(exchange, symbol, base, candles, tick, funding, regime=Regime.RANGING, sl_extra=1.0):
    """Analiza velas CERRADAS. Devuelve Candidate o None.
    sl_extra: multiplicador extra del buffer del SL (>=1) según régimen DVOL."""
    if len(candles) < max(120, cfg.pd_len + 20):
        return None
    a = np.array(candles, dtype=float)
    ts, o, h, l, c, v = a[:, 0], a[:, 1], a[:, 2], a[:, 3], a[:, 4], a[:, 5]
    n = len(c)
    atr_arr = atr(h, l, c, 14)
    at = atr_arr[-1]
    if np.isnan(at) or at <= 0 or v[-21:-1].mean() <= 0:
        return None
    params = regime_params(regime)
    rel_vol = v[-1] / v[-21:-1].mean()
    if rel_vol < cfg.min_rel_vol:
        return None

    bulls, bears = find_order_blocks(ts, o, h, l, c, v, atr_arr, cfg.ob_len, cfg.ob_pos, tick, cfg.ob_keep)
    fb, fs = find_fvgs(o[:-1], h[:-1], l[:-1], c[:-1], atr_arr[:-1], cfg.fvg_min_atr)

    hi, lo = h[-cfg.pd_len:].max(), l[-cfg.pd_len:].min()
    eq = (hi + lo) / 2
    delta = candle_delta(o, h, l, c, v)
    cvd_s = ema(np.cumsum(delta), 5)
    slope = cvd_s[-1] - cvd_s[-4]
    ef, es = ema(c, 21), ema(c, 55)
    rng = h[-1] - l[-1]
    liq = None
    absorb = absorption(o, h, l, c, v, at)

    best = None
    for side, zones in (("long", bulls), ("short", bears)):
        is_long = side == "long"
        if not params["allow_counter"] and ((regime == Regime.TRENDING_UP and not is_long) or
                                            (regime == Regime.TRENDING_DOWN and is_long)):
            continue
        for z in zones:
            if z.created_idx >= n - 1:
                continue
            touched = (l[-1] <= z.top and c[-1] > z.btm) if is_long else (h[-1] >= z.btm and c[-1] < z.top)
            if not touched or rng <= 0:
                continue
            if (z.top - z.btm) > cfg.max_zone_atr * at or (n - 1 - z.created_idx) > cfg.max_zone_age:
                continue
            prev = slice(z.created_idx + 1, n - 1)
            touches = int(np.sum(l[prev] <= z.top)) if is_long else int(np.sum(h[prev] >= z.btm))
            if touches > cfg.max_touches:
                continue
            cpos = (c[-1] - l[-1]) / rng                      # 0 = cierre en el mínimo, 1 = en el máximo
            if is_long:
                wick = (min(o[-1], c[-1]) - l[-1]) / rng
                reject = cpos >= cfg.min_close_pos and (wick >= 0.25 or c[-1] > o[-1])
            else:
                wick = (h[-1] - max(o[-1], c[-1])) / rng
                reject = (1 - cpos) >= cfg.min_close_pos and (wick >= 0.25 or c[-1] < o[-1])
            if not reject:
                continue

            entry = c[-1]
            buf = cfg.sl_buf * at * params["sl_mult"] * sl_extra
            if is_long:
                sl = min(z.btm, l[-1]) - buf
                risk = entry - sl
                tp1, tp2 = entry + cfg.rr1 * risk, entry + cfg.rr2 * risk
            else:
                sl = max(z.top, h[-1]) + buf
                risk = sl - entry
                tp1, tp2 = entry - cfg.rr1 * risk, entry - cfg.rr2 * risk
            rp = risk / entry * 100
            if risk <= 0 or rp > cfg.max_risk or rp < cfg.min_risk_pct or risk < cfg.min_risk_atr * at:
                continue

            f = set()
            if touches == 0:
                f.add("fresh")
            if rel_vol >= cfg.vol_mult:
                f.add("vol")
            if (delta[-1] > 0 and slope > 0) if is_long else (delta[-1] < 0 and slope < 0):
                f.add("delta")
            if (c[-1] < eq) if is_long else (c[-1] > eq):
                f.add("zone_pd")
            if cfg.require_pd and "zone_pd" not in f:
                continue
            for g in (fb if is_long else fs):
                if z.btm < g[0] and z.top > g[1]:
                    f.add("fvg")
                    break
            if (ef[-1] > es[-1]) if is_long else (ef[-1] < es[-1]):
                f.add("trend_ltf")
            w = slice(-8, None)
            if is_long and l[-1] == l[w].min() and cvd_s[-1] > cvd_s[w].min() and slope > 0:
                f.add("div")
            if (not is_long) and h[-1] == h[w].max() and cvd_s[-1] < cvd_s[w].max() and slope < 0:
                f.add("div")
            if funding is not None:
                if (is_long and funding <= -cfg.funding_extreme) or ((not is_long) and funding >= cfg.funding_extreme):
                    f.add("funding")
            if absorb == side:
                f.add("absorption")
            if liq is None:
                liq = detect_liquidity_pools(a[:-1])
            if detect_liquidity_grab(a, liq, side):
                f.add("liq_grab")
            if liquidity_target(side, liq, entry, risk):
                f.add("liq_target")

            cand = Candidate(exchange=exchange, symbol=symbol, base=base, side=side, entry=float(entry),
                             sl=float(sl), tp1=float(tp1), tp2=float(tp2), zone_top=float(z.top),
                             zone_btm=float(z.btm), atr=float(at), rel_vol=float(rel_vol), ts=int(ts[-1]),
                             funding=funding or 0.0, exchanges=[exchange], features=f,
                             regime=regime.value, thr_adj=params["thr_adj"])
            if best is None or len(f) > len(best.features):
                best = cand
    return best


def add_flow(cand, flow):
    """Confirma con delta REAL de trades (solo si cubre la vela de señal)."""
    if not flow:
        return
    if (cand.side == "long" and flow["delta"] > 0 and flow["ratio"] >= 0.55) or \
       (cand.side == "short" and flow["delta"] < 0 and flow["ratio"] <= 0.45):
        cand.features.add("flow_real")


def htf_trend(candles):
    """+1 alcista / -1 bajista según EMA21/55 en HTF (pasar solo velas cerradas)."""
    if not candles or len(candles) < 60:
        return 0
    c = np.array([x[4] for x in candles], dtype=float)
    ef, es = ema(c, 21)[-1], ema(c, 55)[-1]
    if ef > es and c[-1] > es:
        return 1
    if ef < es and c[-1] < es:
        return -1
    return 0


def quality_gate(c, btc=None):
    """Puertas duras de calidad, independientes del score. Devuelve (ok, motivo)."""
    f = c.features
    if len(f) < cfg.min_features:
        return False, "pocas_confluencias"
    if len(f & CORE) < cfg.min_core:
        return False, "sin_confluencia_core"
    if cfg.btc_filter and c.base != "BTC" and btc is not None:
        if (c.side == "long" and btc == Regime.TRENDING_DOWN) or (c.side == "short" and btc == Regime.TRENDING_UP):
            return False, "contra_btc"
    return True, "ok"
