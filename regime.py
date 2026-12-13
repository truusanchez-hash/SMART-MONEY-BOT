"""Régimen de mercado: trending_up / trending_down / ranging / high_volatility."""
from enum import Enum

import numpy as np

from indicators import atr, ema


class Regime(Enum):
    TRENDING_UP = "trending_up"
    TRENDING_DOWN = "trending_down"
    RANGING = "ranging"
    HIGH_VOLATILITY = "high_volatility"


def detect_regime(candles) -> Regime:
    a = np.asarray(candles, dtype=float)
    if len(a) < 100:
        return Regime.RANGING
    h, l, c = a[:, 2], a[:, 3], a[:, 4]
    at = atr(h, l, c, 14)
    clean = at[~np.isnan(at)][-200:]
    if len(clean) < 50 or np.isnan(at[-1]) or at[-1] <= 0:
        return Regime.RANGING
    if at[-1] > np.percentile(clean, 85):
        return Regime.HIGH_VOLATILITY
    e21 = ema(c, 21)
    slope_atr = (e21[-1] - e21[-10]) / at[-1]                      # pendiente EMA21 en ATRs
    path = np.abs(np.diff(c[-21:])).sum()
    eff = abs(c[-1] - c[-21]) / path if path > 0 else 0.0          # eficiencia de Kaufman
    if eff > 0.40 and abs(slope_atr) > 1.5:
        return Regime.TRENDING_UP if slope_atr > 0 else Regime.TRENDING_DOWN
    return Regime.RANGING


def regime_params(r: Regime) -> dict:
    """sl_mult escala el buffer del SL; thr_adj se suma al score mínimo exigido."""
    return {
        Regime.TRENDING_UP:     {"allow_counter": False, "sl_mult": 1.0, "thr_adj": 0.0},
        Regime.TRENDING_DOWN:   {"allow_counter": False, "sl_mult": 1.0, "thr_adj": 0.0},
        Regime.RANGING:         {"allow_counter": True,  "sl_mult": 0.8, "thr_adj": -0.5},
        Regime.HIGH_VOLATILITY: {"allow_counter": True,  "sl_mult": 1.8, "thr_adj": 1.5},
    }[r]
