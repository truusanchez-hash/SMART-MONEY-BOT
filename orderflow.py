"""Order flow: delta REAL desde trades (vela de señal) + absorción por delta estimado."""
import numpy as np

from indicators import candle_delta


async def fetch_trade_delta(ex, sym, t0, t1):
    """Delta real (USDT) de la vela [t0,t1). None si los últimos trades no cubren la vela entera."""
    trades = await ex.fetch_trades(sym, limit=1000)
    if not trades or trades[0].get("timestamp") is None or trades[0]["timestamp"] > t0:
        return None
    buy = sell = 0.0
    for t in trades:
        ts = t.get("timestamp")
        if ts is None or ts < t0 or ts >= t1:
            continue
        notional = t.get("cost") or (t["amount"] * t["price"])
        if t.get("side") == "buy":
            buy += notional
        elif t.get("side") == "sell":
            sell += notional
    tot = buy + sell
    if tot <= 0:
        return None
    return {"delta": buy - sell, "ratio": buy / tot}


def absorption(o, h, l, c, v, at, n=3):
    """Delta acumulado grande en n velas con precio casi quieto => lado que absorbe ('long'/'short')."""
    d = candle_delta(o, h, l, c, v)
    if len(d) < n + 30:
        return None
    sums = np.convolve(d, np.ones(n), "valid")
    ref = np.median(np.abs(sums[-60:-1]))
    s = d[-n:].sum()
    if ref <= 0 or abs(s) < 2.5 * ref or abs(c[-1] - o[-n]) > 0.8 * at:
        return None
    return "long" if s < 0 else "short"       # ventas agresivas absorbidas => compra
