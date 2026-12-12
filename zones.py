"""Port a Python de tu indicador: Order Blocks (rotura de estructura) + FVG."""
from dataclasses import dataclass

import numpy as np


@dataclass
class Zone:
    side: str          # "long" (zona de compra) | "short" (zona de venta)
    top: float
    btm: float
    ob_idx: int
    ob_ts: int
    created_idx: int
    vol: float
    buy_share: float


def _bounds(bull, h, l, o, c, a, pos, tick):
    if bull:
        b = l
        if pos == "Completo":
            t = h
        elif pos == "Medio":
            t = (h + l) / 2
        elif pos == "Exacto":
            t = min(h, l + a)
        else:  # Preciso
            t = min(h, max(min(max(o, c), l + 0.5 * a), l + tick))
        return t, b
    t = h
    if pos == "Completo":
        b = l
    elif pos == "Medio":
        b = (h + l) / 2
    elif pos == "Exacto":
        b = max(l, h - a)
    else:
        b = max(l, min(max(min(o, c), h - 0.5 * a), h - tick))
    return t, b


def _add(lst, z, keep):
    for q in lst:  # método "Anterior": si solapa con una existente, se descarta la nueva
        if z.btm < q.top and z.top > q.btm:
            return
    lst.append(z)
    del lst[:-keep]


def find_order_blocks(ts, o, h, l, c, v, atr_arr, L, pos, tick, keep):
    n = len(c)
    bulls, bears = [], []
    last_ph = last_pl = None
    phb = plb = 0
    ph_live = pl_live = False
    for i in range(2 * L, n):
        # mitigación "Absoluto"
        bulls = [z for z in bulls if c[i] >= z.btm]
        bears = [z for z in bears if c[i] <= z.top]

        p = i - L
        if h[p] >= h[p - L:i + 1].max():
            last_ph, phb, ph_live = h[p], p, True
        if l[p] <= l[p - L:i + 1].min():
            last_pl, plb, pl_live = l[p], p, True

        if ph_live and c[i] > last_ph:
            ph_live = False
            seg = l[phb:i + 1]
            ix = phb + len(seg) - 1 - int(np.argmin(seg[::-1]))
            a = atr_arr[ix] if not np.isnan(atr_arr[ix]) else h[ix] - l[ix]
            t, b = _bounds(True, h[ix], l[ix], o[ix], c[ix], a, pos, tick)
            vv = v[ix:i + 1]
            tv = float(vv.sum())
            bv = float(vv[c[ix:i + 1] >= o[ix:i + 1]].sum())
            _add(bulls, Zone("long", t, b, ix, int(ts[ix]), i, tv, bv / tv if tv > 0 else 0.5), keep)

        if pl_live and c[i] < last_pl:
            pl_live = False
            seg = h[plb:i + 1]
            ix = plb + len(seg) - 1 - int(np.argmax(seg[::-1]))
            a = atr_arr[ix] if not np.isnan(atr_arr[ix]) else h[ix] - l[ix]
            t, b = _bounds(False, h[ix], l[ix], o[ix], c[ix], a, pos, tick)
            vv = v[ix:i + 1]
            tv = float(vv.sum())
            bv = float(vv[c[ix:i + 1] >= o[ix:i + 1]].sum())
            _add(bears, Zone("short", t, b, ix, int(ts[ix]), i, tv, bv / tv if tv > 0 else 0.5), keep)
    return bulls, bears


def find_fvgs(o, h, l, c, atr_arr, min_atr, lookback=150):
    """FVG clásicos sin mitigar (mitigación 'Medio'). Devuelve (bull, bear) como (top, btm)."""
    n = len(c)
    bulls, bears = [], []
    for i in range(max(2, n - lookback), n):
        a = atr_arr[i] if not np.isnan(atr_arr[i]) else 0.0
        mg = a * min_atr
        bulls = [g for g in bulls if l[i] > (g[0] + g[1]) / 2]
        bears = [g for g in bears if h[i] < (g[0] + g[1]) / 2]
        if l[i] > h[i - 2] and l[i] - h[i - 2] >= mg and c[i - 1] > o[i - 1] and c[i - 1] > h[i - 2]:
            bulls.append((l[i], h[i - 2]))
        if h[i] < l[i - 2] and l[i - 2] - h[i] >= mg and c[i - 1] < o[i - 1] and c[i - 1] < l[i - 2]:
            bears.append((l[i - 2], h[i]))
    return bulls, bears
