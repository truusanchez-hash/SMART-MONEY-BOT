import numpy as np


def atr(h, l, c, n=14):
    pc = np.roll(c, 1)
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    tr[0] = h[0] - l[0]
    out = np.full(len(tr), np.nan)
    if len(tr) < n:
        return out
    out[n - 1] = tr[:n].mean()
    for i in range(n, len(tr)):
        out[i] = (out[i - 1] * (n - 1) + tr[i]) / n
    return out


def ema(x, n):
    a = 2.0 / (n + 1)
    out = np.empty(len(x))
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def candle_delta(o, h, l, c, v):
    """Delta estimado por la forma de la vela (igual que tu Pine)."""
    rng = h - l
    safe = np.where(rng > 0, rng, 1.0)
    buy = np.where(rng > 0, v * (c - l) / safe, v * 0.5)
    sell = v - buy
    return buy - sell
