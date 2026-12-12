"""Memoria del bot: registra señales, resuelve TP/SL y AJUSTA los pesos (auto-aprendizaje)."""
import json
import os
import time

from settings import cfg

BASE_SCORE = 2.0  # toque de zona + rechazo confirmado
DEFAULT_W = {"fresh": 1.0, "vol": 1.0, "delta": 1.0, "zone_pd": 1.0, "fvg": 1.0, "trend_ltf": 0.5,
             "trend_htf": 1.0, "funding": 1.0, "xex": 1.0, "div": 1.5}
LABELS = {"fresh": "Zona fresca", "vol": "Volumen", "delta": "Delta/CVD", "zone_pd": "Prem/Desc",
          "fvg": "FVG", "trend_ltf": "Tend. TF", "trend_htf": "Tend. 4H", "funding": "Funding extremo",
          "xex": "2 exchanges", "div": "Div. CVD"}


class Tracker:
    def __init__(self):
        os.makedirs(cfg.data_dir, exist_ok=True)
        self.path = os.path.join(cfg.data_dir, "memory.json")
        self.d = {"open": [], "closed": [], "sent": {}}
        if os.path.exists(self.path):
            try:
                self.d = json.load(open(self.path))
            except Exception:
                pass

    def save(self):
        tmp = self.path + ".tmp"
        json.dump(self.d, open(tmp, "w"))
        os.replace(tmp, self.path)

    # ---------- anti-duplicados ----------
    def already_sent(self, key):
        t = self.d["sent"].get(key)
        return t is not None and time.time() - t < cfg.cooldown_min * 60

    def mark_sent(self, key):
        now = time.time()
        self.d["sent"][key] = now
        self.d["sent"] = {k: t for k, t in self.d["sent"].items() if now - t < 86400}

    # ---------- auto-aprendizaje ----------
    def _valid(self):
        return [x for x in self.d["closed"] if x["res"] in ("tp1", "sl")]

    def weights(self):
        w = dict(DEFAULT_W)
        if not cfg.adaptive:
            return w
        hist = self._valid()[-300:]
        if len(hist) < 30:
            return w
        for f in w:
            a = [x["res"] == "tp1" for x in hist if f in x["features"]]
            b = [x["res"] == "tp1" for x in hist if f not in x["features"]]
            if len(a) >= 12 and len(b) >= 12:
                lift = sum(a) / len(a) - sum(b) / len(b)
                w[f] = round(min(1.6 * DEFAULT_W[f], max(0.3 * DEFAULT_W[f], DEFAULT_W[f] * (1 + 2.5 * lift))), 2)
        return w

    def score(self, features):
        w = self.weights()
        return round(BASE_SCORE + sum(w.get(f, 0) for f in features), 2)

    def recent_wr(self, n=30):
        h = self._valid()[-n:]
        return (sum(x["res"] == "tp1" for x in h) / len(h), len(h)) if h else (None, 0)

    def dynamic_min_score(self):
        m = cfg.min_score
        if cfg.adaptive:
            wr, k = self.recent_wr(30)
            if k >= 15 and wr < 0.40:
                m += 1.0          # el mercado no está respondiendo: más exigente
            elif k >= 15 and wr > 0.62:
                m -= 0.5
        return m

    def add_signal(self, c, tf):
        self.d["open"].append({"ex": c.exchange, "sym": c.symbol, "side": c.side, "tf": tf, "ts": c.ts,
                               "entry": c.entry, "sl": c.sl, "tp1": c.tp1, "tp2": c.tp2,
                               "features": sorted(c.features), "score": c.score})
        self.save()

    async def resolve(self, clients, tf_ms):
        still = []
        for s in self.d["open"]:
            ex = clients.get(s["ex"])
            res = None
            try:
                candles = await ex.fetch_ohlcv(s["sym"], s["tf"], since=s["ts"], limit=200)
                fut = [x for x in candles if x[0] > s["ts"] and x[0] + tf_ms <= time.time() * 1000]
                for k in fut:
                    hi, lo = k[2], k[3]
                    if s["side"] == "long":
                        sl_hit, tp_hit = lo <= s["sl"], hi >= s["tp1"]
                    else:
                        sl_hit, tp_hit = hi >= s["sl"], lo <= s["tp1"]
                    if sl_hit:           # conservador: si toca ambos en la misma vela, cuenta SL
                        res = "sl"
                        break
                    if tp_hit:
                        res = "tp1"
                        break
                if res is None and len(fut) >= 96:
                    res = "exp"
            except Exception:
                pass
            if res:
                s["res"] = res
                s["closed_at"] = int(time.time())
                self.d["closed"].append(s)
            else:
                still.append(s)
        self.d["open"] = still
        self.d["closed"] = self.d["closed"][-1000:]
        self.save()

    def summary(self):
        h = self._valid()
        if not h:
            return "📊 <b>Memoria del bot</b>\nAún no hay señales resueltas."
        wins = sum(x["res"] == "tp1" for x in h)
        r = wins * cfg.rr1 - (len(h) - wins)
        wr30, k30 = self.recent_wr(30)
        lines = [f"📊 <b>Memoria del bot</b>",
                 f"Señales resueltas: {len(h)} · Win rate: {wins / len(h) * 100:.0f}% · Resultado: {r:+.1f}R",
                 f"Últimas {k30}: {wr30 * 100:.0f}% · Abiertas: {len(self.d['open'])}",
                 f"Score mínimo dinámico: {self.dynamic_min_score():.1f}"]
        if len(h) >= 20:
            lines.append("\n<b>Qué factores funcionan (WR con / sin):</b>")
            for f, lab in LABELS.items():
                a = [x["res"] == "tp1" for x in h if f in x["features"]]
                b = [x["res"] == "tp1" for x in h if f not in x["features"]]
                if len(a) >= 5 and len(b) >= 5:
                    lines.append(f"• {lab}: {sum(a) / len(a) * 100:.0f}% / {sum(b) / len(b) * 100:.0f}%  (peso {self.weights()[f]})")
        return "\n".join(lines)
