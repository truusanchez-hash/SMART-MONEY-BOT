"""Memoria: registra señales, resuelve TP1/SL y aprende pesos con posterior Beta por confluencia."""
import asyncio
import json
import os
import time

import ccxt.async_support as ccxt

from settings import cfg

BASE_SCORE = 2.0
DEFAULT_W = {"fresh": 1.0, "vol": 1.0, "delta": 1.0, "zone_pd": 1.0, "fvg": 1.0, "trend_ltf": 0.5,
             "trend_htf": 1.0, "funding": 1.0, "xex": 1.0, "div": 1.5, "liq_grab": 2.0, "liq_target": 0.5,
             "absorption": 1.5, "flow_real": 1.0}
LABELS = {"fresh": "Zona fresca", "vol": "Volumen", "delta": "Delta/CVD", "zone_pd": "Prem/Desc",
          "fvg": "FVG", "trend_ltf": "Tend. TF", "trend_htf": "Tend. 4H", "funding": "Funding extremo",
          "xex": "2 exchanges", "div": "Div. CVD", "liq_grab": "Liquidity grab", "liq_target": "Liq. objetivo",
          "absorption": "Absorción", "flow_real": "Flujo real"}


class Tracker:
    def __init__(self):
        os.makedirs(cfg.data_dir, exist_ok=True)
        self.path = os.path.join(cfg.data_dir, "memory.json")
        self.d = {"open": [], "closed": [], "sent": {}, "sent_log": [], "overall": [0, 0], "feat": {}, "regime": {}, "dvol": {}}
        if os.path.exists(self.path):
            try:
                with open(self.path) as f:
                    self.d.update(json.load(f))
            except Exception as e:
                print("Tracker: no se pudo leer memory.json:", e)

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.d, f)
        os.replace(tmp, self.path)

    # ---------- anti-duplicados ----------
    def already_sent(self, key):
        t = self.d["sent"].get(key)
        return t is not None and time.time() - t < cfg.cooldown_min * 60

    def mark_sent(self, key):
        now = time.time()
        self.d["sent"][key] = now
        self.d["sent"] = {k: t for k, t in self.d["sent"].items() if now - t < 86400}

    def sent_today(self):
        now = time.time()
        self.d["sent_log"] = [x for x in self.d.get("sent_log", []) if now - x < 86400]
        return len(self.d["sent_log"])

    def log_send(self):
        self.d.setdefault("sent_log", []).append(time.time())

    # ---------- aprendizaje bayesiano ----------
    def n_resolved(self):
        w, l = self.d["overall"]
        return w + l

    def p_overall(self):
        w, l = self.d["overall"]
        return (w + 2) / (w + l + 5)          # prior Beta(2,3): media 0.40

    def _valid(self):
        return [x for x in self.d["closed"] if x["res"] in ("tp1", "sl")]

    def weights(self):
        w = dict(DEFAULT_W)
        if not cfg.adaptive:
            return w
        base = self.p_overall()
        for f in w:
            fw, fl = self.d["feat"].get(f, [0, 0])
            n = fw + fl
            if n < 10:
                continue
            lift = (fw + 1) / (n + 2) - base                   # media posterior de la feature vs global
            shrink = n / (n + 20)                              # poca muestra => menos confianza
            w[f] = round(min(1.6 * DEFAULT_W[f], max(0.3 * DEFAULT_W[f],
                                                     DEFAULT_W[f] * (1 + 4 * lift * shrink))), 2)
        return w

    def score(self, features):
        w = self.weights()
        return round(BASE_SCORE + sum(w.get(f, 0) for f in features), 2)

    def recent_wr(self, n=30):
        h = self._valid()[-n:]
        return (sum(x["res"] == "tp1" for x in h) / len(h), len(h)) if h else (None, 0)

    def dynamic_min_score(self):
        """Solo SUBE el umbral (nunca baja de MIN_SCORE): calidad > cantidad."""
        m = cfg.min_score
        if cfg.adaptive:
            wr, k = self.recent_wr(30)
            if k >= 15:
                be = 1 / (1 + cfg.rr1)                       # WR de equilibrio
                if wr < be:
                    m += 1.5
                elif wr < be + 0.08:
                    m += 0.5
        return m

    def _learn(self, s):
        win = s["res"] == "tp1"
        i = 0 if win else 1
        self.d["overall"][i] += 1
        for f in s["features"]:
            self.d["feat"].setdefault(f, [0, 0])[i] += 1
        self.d["regime"].setdefault(s.get("regime", "?"), [0, 0])[i] += 1
        self.d.setdefault("dvol", {}).setdefault(s.get("dvol") or "n/d", [0, 0])[i] += 1

    def add_signal(self, c, tf, risk_usd, notional, group):
        self.d["open"].append({"ex": c.exchange, "sym": c.symbol, "base": c.base, "side": c.side, "tf": tf,
                               "ts": c.ts, "entry": c.entry, "sl": c.sl, "tp1": c.tp1, "tp2": c.tp2,
                               "features": sorted(c.features), "score": c.score, "regime": c.regime, "dvol": c.dvol,
                               "risk_usd": risk_usd, "notional": notional, "group": group})
        self.save()

    async def _check(self, clients, s, tf_ms, sem):
        ex = clients.get(s["ex"])
        if ex is None:
            return None
        async with sem:
            for i in range(3):
                try:
                    candles = await ex.fetch_ohlcv(s["sym"], s["tf"], since=s["ts"], limit=200)
                    break
                except (ccxt.OperationFailed, ccxt.NetworkError):
                    await asyncio.sleep(1.5 * (i + 1))
            else:
                return None
        now = time.time() * 1000
        fut = [x for x in candles if x[0] > s["ts"] and x[0] + tf_ms <= now]
        for k in fut:
            hi, lo = k[2], k[3]
            if s["side"] == "long":
                sl_hit, tp_hit = lo <= s["sl"], hi >= s["tp1"]
            else:
                sl_hit, tp_hit = hi >= s["sl"], lo <= s["tp1"]
            if sl_hit:                    # conservador: si toca ambos en la misma vela, cuenta SL
                return "sl"
            if tp_hit:
                return "tp1"
        if now - s["ts"] > cfg.expire_candles * tf_ms:
            return "exp"
        return None

    async def resolve(self, clients, tf_ms):
        sem = asyncio.Semaphore(4)
        results = await asyncio.gather(*[self._check(clients, s, tf_ms, sem) for s in self.d["open"]])
        still = []
        for s, res in zip(self.d["open"], results):
            if res is None and time.time() * 1000 - s["ts"] > 3 * cfg.expire_candles * tf_ms:
                res = "exp"               # exchange no responde desde hace mucho: descartar
            if res:
                s["res"] = res
                s["closed_at"] = int(time.time())
                self.d["closed"].append(s)
                if res in ("tp1", "sl"):
                    self._learn(s)
                if res == "sl":      # tras un SL, cooldown doble en ese par/lado
                    self.d["sent"][f"{s['base']}:{s['side']}"] = time.time() + cfg.cooldown_min * 60
            else:
                still.append(s)
        self.d["open"] = still
        self.d["closed"] = self.d["closed"][-1000:]
        self.save()

    def summary(self):
        w, l = self.d["overall"]
        if w + l == 0:
            return f"📊 <b>Memoria del bot</b>\nAún no hay señales resueltas. Abiertas: {len(self.d['open'])}"
        r = w * cfg.rr1 - l
        wr30, k30 = self.recent_wr(30)
        lines = ["📊 <b>Memoria del bot</b>",
                 f"Resueltas: {w + l} · WR (TP1): {w / (w + l) * 100:.0f}% · Resultado: {r:+.1f}R "
                 f"(breakeven WR {100 / (1 + cfg.rr1):.0f}%)",
                 f"Últimas {k30}: {wr30 * 100:.0f}% · Abiertas: {len(self.d['open'])}",
                 f"Score mínimo dinámico: {self.dynamic_min_score():.1f}"]
        if self.d["regime"]:
            lines.append("\n<b>Por régimen (WR · n):</b>")
            for rg, (a, b) in sorted(self.d["regime"].items()):
                if a + b:
                    lines.append(f"• {rg}: {a / (a + b) * 100:.0f}% · {a + b}")
        dv = {k: v for k, v in self.d.get("dvol", {}).items() if sum(v)}
        if dv:
            lines.append("\n<b>Por régimen DVOL (WR · n):</b>")
            for rg, (a, b) in sorted(dv.items()):
                lines.append(f"• {rg}: {a / (a + b) * 100:.0f}% · {a + b}")
        wt = self.weights()
        rows = []
        for f, lab in LABELS.items():
            fw, fl = self.d["feat"].get(f, [0, 0])
            if fw + fl >= 5:
                rows.append(f"• {lab}: {fw / (fw + fl) * 100:.0f}% · n={fw + fl} · peso {wt[f]}")
        if rows:
            lines.append("\n<b>Confluencias (WR con la feature):</b>")
            lines += rows
        return "\n".join(lines)
