"""Riesgo: half-Kelly acotado + límites de heat total y por grupo correlacionado (en $ de RIESGO)."""
from settings import cfg

GROUPS = {
    "BTC": ["BTC"], "ETH": ["ETH"],
    "L1": ["SOL", "AVAX", "NEAR", "APT", "SUI", "ARB", "OP", "SEI", "TIA", "INJ", "ADA", "DOT", "ATOM", "TON"],
    "MEME": ["DOGE", "SHIB", "PEPE", "WIF", "BONK", "FLOKI", "1000PEPE", "1000SHIB", "1000BONK", "1000FLOKI", "1000SATS", "POPCAT", "MEW"],
    "AI": ["FET", "AGIX", "OCEAN", "RNDR", "RENDER", "TAO", "ARKM", "WLD", "AIXBT", "VIRTUAL"],
    "DEFI": ["AAVE", "UNI", "MKR", "CRV", "SUSHI", "DYDX", "LDO", "PENDLE", "JUP"],
}


def group_of(base):
    b = base.upper()
    for g, members in GROUPS.items():
        if b in members:
            return g
    return "OTHER"


class RiskManager:
    def __init__(self, capital=None):
        self.capital = capital or cfg.capital

    @staticmethod
    def kelly(p, b):
        """f* = (p·b − q)/b ; half-Kelly. 0 si no hay ventaja."""
        if b <= 0:
            return 0.0
        return max(0.0, 0.5 * (p * b - (1 - p)) / b)

    def risk_fraction(self, p, rr, n_resolved):
        """Fracción del capital a arriesgar. Con <30 señales resueltas el win rate no es fiable: riesgo fijo."""
        if n_resolved < 30:
            return cfg.default_risk_pct / 100
        return min(self.kelly(p, rr), cfg.max_risk_pct / 100)

    def size(self, entry, sl, frac):
        """(riesgo_usd, nocional_usd) con nocional limitado por MAX_LEVERAGE."""
        dist = abs(entry - sl) / entry
        if dist <= 0 or frac <= 0:
            return 0.0, 0.0
        risk_usd = self.capital * frac
        notional = risk_usd / dist
        cap = self.capital * cfg.max_leverage
        if notional > cap:
            notional = cap
            risk_usd = notional * dist
        return risk_usd, notional

    def check(self, base, side, risk_usd, open_signals):
        g = group_of(base)
        same = [s for s in open_signals if (s.get("group") == g if g != "OTHER" else s.get("base") == base)]
        if any(s.get("base") == base and s.get("side") == side for s in open_signals):
            return False, f"{base} {side} ya abierta"
        if any(s["side"] != side for s in same):
            return False, f"posición contraria abierta en {g if g != 'OTHER' else base}"
        heat = sum(s.get("risk_usd", 0) for s in open_signals)
        if heat + risk_usd > self.capital * cfg.max_heat_pct / 100:
            return False, f"heat {heat / self.capital * 100:.1f}% excedido"
        gr = sum(s.get("risk_usd", 0) for s in same)
        if g != "OTHER" and gr + risk_usd > self.capital * cfg.max_group_pct / 100:
            return False, f"riesgo del grupo {g} excedido"
        return True, "OK"

    def heat_summary(self, open_signals):
        if not open_signals:
            return "🔥 <b>Heat</b>: 0% (sin señales abiertas)"
        heat = sum(s.get("risk_usd", 0) for s in open_signals)
        by = {}
        for s in open_signals:
            by[s.get("group", "OTHER")] = by.get(s.get("group", "OTHER"), 0) + s.get("risk_usd", 0)
        lines = [f"🔥 <b>Heat</b>: {heat / self.capital * 100:.2f}% (${heat:,.0f}) · límite {cfg.max_heat_pct:.0f}%",
                 f"Señales abiertas: {len(open_signals)}"]
        for g, r in sorted(by.items(), key=lambda x: -x[1]):
            lines.append(f"• {g}: ${r:,.0f} ({r / self.capital * 100:.2f}%)")
        return "\n".join(lines)
