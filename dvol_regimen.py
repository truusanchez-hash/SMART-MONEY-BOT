#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dvol_regimen.py · Filtro de régimen por volatilidad implícita

- BTC/ETH: usa DVOL de Deribit (API pública, sin autenticación).
- Resto de alts (no tienen opciones líquidas): percentil del ATR% sobre velas que pases.
- Solo librería estándar (urllib). No hay que tocar requirements.txt.
- Si la API falla NUNCA bloquea el bot: devuelve régimen NORMAL con ok=False.

USO EN UN BOT
-------------
    from dvol_regimen import obtener_regimen

    r = obtener_regimen("BTC-USDT")                 # BTC/ETH -> DVOL
    r = obtener_regimen("WIF-USDT", ohlc={"high": H, "low": L, "close": C})  # alts -> ATR%
    r = obtener_regimen("WIF-USDT")                 # sin velas -> contexto DVOL de BTC

    qty     = qty_base * r.mult_tamano              # menos tamaño con vol alta
    sl_dist = atr * k_stop * r.mult_stop            # stops más anchos con vol alta
    if r.favorece_ruptura:   ...                    # IV comprimida: prioriza breakouts
    if r.favorece_reversion: ...                    # IV extrema: prioriza reversión / reduce
    texto = r.resumen()                             # línea lista para Telegram

CONFIG (variables de entorno, opcionales)
-----------------------------------------
    DVOL_LOOKBACK_DIAS=365   ventana del percentil
    DVOL_P_BAJO=20           percentil <= este valor -> COMPRIMIDA
    DVOL_P_ALTO=80           percentil >= este valor -> ALTA
    DVOL_P_EXTREMO=95        percentil >= este valor -> EXTREMA
    DVOL_CACHE_SEG=600       caché para no llamar a Deribit en cada ciclo

Los multiplicadores de AJUSTES son un punto de partida razonable, NO están
optimizados: valídalos con tu backtest antes de operar con dinero real.

CLI:  python dvol_regimen.py            (resumen BTC y ETH)
      python dvol_regimen.py --selftest (prueba offline)
"""
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, replace
from typing import Dict, List, Optional, Sequence

DERIBIT = "https://www.deribit.com/api/v2/public"
LOOKBACK = int(os.getenv("DVOL_LOOKBACK_DIAS", "365"))
P_BAJO = float(os.getenv("DVOL_P_BAJO", "20"))
P_ALTO = float(os.getenv("DVOL_P_ALTO", "80"))
P_EXTREMO = float(os.getenv("DVOL_P_EXTREMO", "95"))
CACHE_TTL = int(os.getenv("DVOL_CACHE_SEG", "600"))

# Qué hacer en cada régimen (punto de partida, calibrar con backtest)
AJUSTES: Dict[str, dict] = {
    "COMPRIMIDA": dict(mult_tamano=1.0, mult_stop=0.8, sesgo="RUPTURA"),
    "NORMAL":     dict(mult_tamano=1.0, mult_stop=1.0, sesgo="NEUTRO"),
    "ALTA":       dict(mult_tamano=0.7, mult_stop=1.3, sesgo="NEUTRO"),
    "EXTREMA":    dict(mult_tamano=0.5, mult_stop=1.6, sesgo="REVERSION"),
}

_cache: dict = {}


# ───────────────────────── Resultado ─────────────────────────
@dataclass
class Regimen:
    nombre: str                 # COMPRIMIDA / NORMAL / ALTA / EXTREMA
    fuente: str                 # "DVOL BTC", "ATR% 14", ...
    valor: float                # nivel actual (% anualizado en DVOL, % del precio en ATR)
    percentil: float            # 0-100 dentro de la ventana
    mult_tamano: float = 1.0
    mult_stop: float = 1.0
    sesgo: str = "NEUTRO"       # RUPTURA / REVERSION / NEUTRO
    ok: bool = True             # False = dato no fiable (error de API o pocas velas)
    nota: str = ""
    iv_menos_rv: Optional[float] = None   # prima de riesgo de vol (puntos de vol)
    mov_1d: Optional[float] = None        # movimiento esperado 1σ a 1 día (%)
    delta_7d: Optional[float] = None      # cambio de la IV en 7 días (%)

    @property
    def favorece_ruptura(self) -> bool:
        return self.ok and self.sesgo == "RUPTURA"

    @property
    def favorece_reversion(self) -> bool:
        return self.ok and self.sesgo == "REVERSION"

    def resumen(self) -> str:
        s = f"🌡 Régimen vol: {self.nombre} · {self.fuente} {self.valor:.1f}% (p{self.percentil:.0f})"
        if self.mov_1d is not None:
            s += f" · mov 1σ/día ±{self.mov_1d:.1f}%"
        if self.iv_menos_rv is not None:
            s += f" · IV−RV {self.iv_menos_rv:+.1f}"
        if self.delta_7d is not None:
            s += f" · 7d {self.delta_7d:+.0f}%"
        if not self.ok:
            s += f" ⚠ dato no fiable ({self.nota})"
        return s


# ───────────────────────── Matemática ─────────────────────────
def percentil(serie: Sequence[float], valor: float) -> float:
    """% de observaciones de la serie que son <= valor."""
    if not serie:
        return 50.0
    return 100.0 * sum(1 for x in serie if x <= valor) / len(serie)


def clasificar(pct: float) -> str:
    if pct <= P_BAJO:
        return "COMPRIMIDA"
    if pct >= P_EXTREMO:
        return "EXTREMA"
    if pct >= P_ALTO:
        return "ALTA"
    return "NORMAL"


def movimiento_esperado(iv_pct: float, dias: float = 1.0) -> float:
    """Movimiento 1σ esperado (%) a `dias` días: IV × √(días/365)."""
    return iv_pct * math.sqrt(dias / 365.0)


def vol_realizada(cierres: Sequence[float], ventana: int = 30, dias_anio: int = 365) -> Optional[float]:
    """Vol realizada anualizada (%) con retornos log diarios."""
    c = list(cierres)[-(ventana + 1):]
    if len(c) < 5:
        return None
    r = [math.log(c[i] / c[i - 1]) for i in range(1, len(c))]
    m = sum(r) / len(r)
    var = sum((x - m) ** 2 for x in r) / (len(r) - 1)
    return math.sqrt(var) * math.sqrt(dias_anio) * 100.0


def atr_pct_serie(high: Sequence[float], low: Sequence[float], close: Sequence[float],
                  periodo: int = 14) -> List[float]:
    """Serie de ATR (Wilder) como % del cierre."""
    n = len(close)
    if n < periodo + 2:
        return []
    tr = [max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
          for i in range(1, n)]                       # tr[j] corresponde a la vela j+1
    atr = sum(tr[:periodo]) / periodo
    out = [atr / close[periodo] * 100.0]
    for i in range(periodo, len(tr)):
        atr = (atr * (periodo - 1) + tr[i]) / periodo
        out.append(atr / close[i + 1] * 100.0)
    return out


# ───────────────────────── Deribit (público) ─────────────────────────
def _get(endpoint: str, params: dict, timeout: int = 10) -> dict:
    url = f"{DERIBIT}/{endpoint}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "dvol-regimen/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "result" not in data:
        raise RuntimeError(f"Deribit: {data.get('error')}")
    return data["result"]


def fetch_dvol_diario(moneda: str = "BTC", dias: int = LOOKBACK) -> List[float]:
    """Cierres diarios del DVOL (% anualizado), de más antiguo a más reciente.
    El último valor es el DVOL actual (vela del día en curso)."""
    fin = int(time.time() * 1000)
    ini = fin - dias * 86400 * 1000
    filas: Dict[int, float] = {}
    for _ in range(6):                                  # paginación por continuation
        res = _get("get_volatility_index_data", {
            "currency": moneda, "start_timestamp": ini,
            "end_timestamp": fin, "resolution": "1D"})
        for fila in res.get("data", []):
            filas[int(fila[0])] = float(fila[4])        # [ts, open, high, low, close]
        cont = res.get("continuation")
        if not cont or int(cont) >= fin or int(cont) <= ini:
            break
        fin = int(cont)
    return [filas[k] for k in sorted(filas)]


def fetch_cierres_diarios(moneda: str = "BTC", dias: int = 60) -> List[float]:
    """Cierres diarios del perpetuo de Deribit (para calcular la vol realizada)."""
    fin = int(time.time() * 1000)
    ini = fin - dias * 86400 * 1000
    res = _get("get_tradingview_chart_data", {
        "instrument_name": f"{moneda}-PERPETUAL", "start_timestamp": ini,
        "end_timestamp": fin, "resolution": "1D"})
    return [float(x) for x in res.get("close", [])]


# ───────────────────────── Regímenes ─────────────────────────
def _construir(fuente: str, valor: float, pct: float, **extra) -> Regimen:
    nombre = clasificar(pct)
    return Regimen(nombre=nombre, fuente=fuente, valor=valor, percentil=pct,
                   **AJUSTES[nombre], **extra)


def _neutro(fuente: str, motivo: str) -> Regimen:
    return Regimen(nombre="NORMAL", fuente=fuente, valor=0.0, percentil=50.0,
                   ok=False, nota=motivo, **AJUSTES["NORMAL"])


def regimen_dvol(moneda: str = "BTC") -> Regimen:
    """Régimen a partir del DVOL de Deribit (solo BTC y ETH)."""
    moneda = moneda.upper()
    clave = ("dvol", moneda)
    ahora = time.time()
    hit = _cache.get(clave)
    if hit and ahora - hit[0] < CACHE_TTL:
        return hit[1]
    try:
        serie = fetch_dvol_diario(moneda, LOOKBACK)
        if len(serie) < 30:
            raise RuntimeError("serie DVOL demasiado corta")
        valor = serie[-1]
        pct = percentil(serie, valor)
        delta7 = (valor / serie[-8] - 1.0) * 100.0 if len(serie) > 8 else None
        vrp = None
        try:
            rv = vol_realizada(fetch_cierres_diarios(moneda, 60))
            if rv is not None:
                vrp = valor - rv
        except Exception:
            pass                                        # IV−RV es opcional
        r = _construir(f"DVOL {moneda}", valor, pct, iv_menos_rv=vrp,
                       mov_1d=movimiento_esperado(valor, 1), delta_7d=delta7)
        _cache[clave] = (ahora, r)
        return r
    except Exception as e:
        if hit:                                         # dato viejo mejor que nada
            r = replace(hit[1], ok=False, nota=f"caché antigua: {e}")
        else:
            r = _neutro(f"DVOL {moneda}", str(e)[:80])
        _cache[clave] = (ahora - CACHE_TTL + 60, r)     # reintenta en ~60 s
        return r


def regimen_atr(high: Sequence[float], low: Sequence[float], close: Sequence[float],
                periodo: int = 14, min_velas: int = 150, nombre: str = "") -> Regimen:
    """Régimen para alts: percentil del ATR% actual frente a su propia historia.
    Pásale tantas velas como puedas (idealmente 500+ del timeframe que operas)."""
    fuente = f"ATR%{periodo}" + (f" {nombre}" if nombre else "")
    try:
        serie = atr_pct_serie(high, low, close, periodo)
        if len(serie) < min_velas:
            return _neutro(fuente, f"solo {len(serie)} velas útiles (<{min_velas})")
        valor = serie[-1]
        return _construir(fuente, valor, percentil(serie, valor),
                          delta_7d=None, mov_1d=None)
    except Exception as e:
        return _neutro(fuente, str(e)[:80])


def _base(simbolo: str) -> str:
    """'BTC-USDT', 'BTC/USDT:USDT', 'BTCUSDT' -> 'BTC'."""
    s = simbolo.upper().split(":")[0]
    for sep in ("-", "/", "_"):
        s = s.replace(sep, "")
    for suf in ("USDT", "USDC", "USD", "PERP"):
        if s.endswith(suf):
            return s[: -len(suf)]
    return s


def obtener_regimen(simbolo: str, ohlc: Optional[dict] = None) -> Regimen:
    """Punto de entrada único.
    - BTC/ETH            -> DVOL propio.
    - Otra moneda + ohlc -> percentil ATR% (ohlc = {'high': [...], 'low': [...], 'close': [...]}).
    - Otra moneda sin ohlc -> DVOL de BTC como contexto general de mercado."""
    base = _base(simbolo)
    if base in ("BTC", "ETH"):
        return regimen_dvol(base)
    if ohlc:
        return regimen_atr(ohlc["high"], ohlc["low"], ohlc["close"], nombre=base)
    r = regimen_dvol("BTC")
    return replace(r, fuente=r.fuente + " (contexto mercado)")


# ───────────────────────── Selftest offline ─────────────────────────
def _selftest() -> int:
    global _get
    original = _get
    fallos = 0

    def check(cond, msg):
        nonlocal fallos
        print(("OK   " if cond else "FALLA"), msg)
        if not cond:
            fallos += 1

    # 1) matemática pura
    check(abs(movimiento_esperado(50, 1) - 2.617) < 0.01, "mov esperado 1d con IV 50% ≈ 2.62%")
    check(abs(movimiento_esperado(50, 7) - 6.93) < 0.02, "mov esperado 7d con IV 50% ≈ 6.93%")
    check(percentil([1, 2, 3, 4], 4) == 100.0 and percentil([1, 2, 3, 4], 1) == 25.0, "percentil")
    check([clasificar(p) for p in (5, 50, 85, 97)] == ["COMPRIMIDA", "NORMAL", "ALTA", "EXTREMA"],
          "clasificación por umbrales")
    cierres = [100 * math.exp(0.02 * math.sin(i)) for i in range(60)]
    rv = vol_realizada(cierres)
    check(rv is not None and rv > 0, f"vol realizada calculada ({rv:.1f}%)")

    # 2) ATR% con serie sintética (vol baja al final -> percentil bajo)
    n = 400
    close = [100.0] * n
    for i in range(1, n):
        close[i] = close[i - 1] * (1 + (0.02 if i < 350 else 0.002) * math.sin(i * 1.7))
    high = [c * (1 + (0.02 if i < 350 else 0.002)) for i, c in enumerate(close)]
    low = [c * (1 - (0.02 if i < 350 else 0.002)) for i, c in enumerate(close)]
    r = regimen_atr(high, low, close, nombre="TEST")
    check(r.ok and r.nombre == "COMPRIMIDA", f"ATR% comprimido detectado (p{r.percentil:.0f})")
    check(regimen_atr(high[:50], low[:50], close[:50]).ok is False, "pocas velas -> neutro ok=False")

    # 3) DVOL con API simulada
    def fabricar(ultimo):
        serie = [50 + 15 * math.sin(i / 20) for i in range(365)]
        serie[-1] = ultimo
        ahora = int(time.time() * 1000)
        data = [[ahora - (364 - i) * 86400000, v, v, v, v] for i, v in enumerate(serie)]

        def fake(endpoint, params, timeout=10):
            if endpoint == "get_volatility_index_data":
                return {"data": data, "continuation": None}
            return {"close": cierres}
        return fake

    _get = fabricar(30.0)
    _cache.clear()
    r = obtener_regimen("BTC-USDT")
    check(r.ok and r.nombre == "COMPRIMIDA" and r.favorece_ruptura, "DVOL bajo -> COMPRIMIDA + favorece ruptura")
    check(r.iv_menos_rv is not None and r.mov_1d is not None, "IV−RV y mov 1d presentes")
    print("     ", r.resumen())

    _get = fabricar(80.0)
    _cache.clear()
    r = obtener_regimen("ETH/USDT:USDT")
    check(r.nombre == "EXTREMA" and r.mult_tamano == 0.5 and r.favorece_reversion,
          "DVOL extremo -> EXTREMA, tamaño x0.5, favorece reversión")

    _cache.clear()
    r = obtener_regimen("WIF-USDT")
    check("contexto mercado" in r.fuente, "alt sin velas -> contexto DVOL de BTC")

    # 4) fallo de API no bloquea
    def roto(*a, **k):
        raise OSError("sin red")
    _get = roto
    _cache.clear()
    r = obtener_regimen("BTC-USDT")
    check((not r.ok) and r.nombre == "NORMAL" and r.mult_tamano == 1.0, "API caída -> NORMAL neutro, no bloquea")

    _get = original
    print("\nSELFTEST:", "TODO OK" if fallos == 0 else f"{fallos} fallo(s)")
    return fallos


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(1 if _selftest() else 0)
    for m in ("BTC", "ETH"):
        print(regimen_dvol(m).resumen())
