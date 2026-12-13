"""Liquidez: equal highs/lows, swings sin barrer y liquidity grabs."""
import numpy as np


def detect_liquidity_pools(candles, lb=5, tol=0.002):
    """Pools de liquidez NO barridos. Pasar velas sin la última para detectar grabs sobre ella."""
    a = np.asarray(candles, dtype=float)
    h, l = a[:, 2], a[:, 3]
    n = len(a)
    hi = [i for i in range(lb, n - lb) if h[i] >= h[i - lb:i + lb + 1].max()][-15:]
    lo = [i for i in range(lb, n - lb) if l[i] <= l[i - lb:i + lb + 1].min()][-15:]

    def build(idx, arr, is_high):
        out = []
        for i in idx:
            p = arr[i]
            swept = (arr[i + 1:].max() > p) if is_high else (arr[i + 1:].min() < p)
            if swept:
                continue
            eq = any(j != i and abs(arr[j] - p) / p < tol for j in idx)
            out.append({"price": float(p), "strength": 2 if eq else 1, "idx": i})
        return out

    return {"buy_side": build(hi, h, True), "sell_side": build(lo, l, False)}


def detect_liquidity_grab(candles, liq, side):
    """Mecha que barre un pool y cierra de vuelta dentro. side: 'long' (barre SSL) / 'short' (barre BSL)."""
    last = np.asarray(candles[-1], dtype=float)
    hi, lo, cl = last[2], last[3], last[4]
    if side == "long":
        return any(lo < x["price"] < cl for x in liq["sell_side"])
    return any(cl < x["price"] < hi for x in liq["buy_side"])


def liquidity_target(side, liq, entry, risk):
    """Hay un pool en la dirección del trade entre 1R y 5R (imán/objetivo)."""
    pools = liq["buy_side"] if side == "long" else liq["sell_side"]
    for x in pools:
        d = (x["price"] - entry) if side == "long" else (entry - x["price"])
        if risk <= d <= 5 * risk:
            return True
    return False
