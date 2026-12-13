import asyncio
import time
from collections import Counter

import ccxt.async_support as ccxt
import numpy as np
from ccxt.base.decimal_to_precision import TICK_SIZE

from orderflow import fetch_trade_delta
from regime import detect_regime
from risk_manager import RiskManager, group_of
from settings import cfg
from regime import Regime
from signals import Candidate, add_flow, analyze, htf_trend, quality_gate
from tg import Telegram
from tracker import LABELS, Tracker

NAMES = {"bingx": "BingX", "mexc": "MEXC"}
EMOJI = {"trending_up": "📈", "trending_down": "📉", "ranging": "↔️", "high_volatility": "⚡"}
tg = Telegram()
tracker = Tracker()
risk_mgr = RiskManager()
htf_cache = {}      # (ex,symbol) -> (ts, trend)
regime_state = {}   # (ex,symbol) -> Regime
rej = Counter()     # motivos de descarte del ciclo


async def retry(fn, *a, **k):
    for i in range(4):
        try:
            return await fn(*a, **k)
        except (ccxt.OperationFailed, ccxt.NetworkError):
            if i == 3:
                raise
            await asyncio.sleep(1.5 * (i + 1))


def fp(p):
    return f"{p:.6g}"


def tick_size(ex, m, ref):
    p = (m.get("precision") or {}).get("price")
    try:
        if p is None:
            return ref * 1e-6
        p = float(p)
        if ex.precisionMode == TICK_SIZE:
            return p if p > 0 else ref * 1e-6
        return 10 ** -int(p)                      # DECIMAL_PLACES / SIGNIFICANT_DIGITS
    except Exception:
        return ref * 1e-6


async def make_clients():
    clients = {}
    for name in cfg.exchanges:
        try:
            ex = getattr(ccxt, name)({"enableRateLimit": True, "options": {"defaultType": "swap"}})
            await retry(ex.load_markets)
            clients[name] = ex
            print(f"{name}: {len(ex.markets)} mercados cargados")
        except Exception as e:
            print(f"[{name}] no disponible, se omite: {e}")
    if not clients:
        raise RuntimeError("Ningún exchange disponible")
    return clients


async def universe(ex):
    syms = [s for s, m in ex.markets.items()
            if m.get("swap") and m.get("linear") and m.get("quote") == "USDT" and m.get("active") is not False]
    try:
        tk = await retry(ex.fetch_tickers, syms)
    except Exception:
        tk = await retry(ex.fetch_tickers)
    rows = [((tk[s].get("quoteVolume") or 0), s) for s in syms if tk.get(s)]
    rows = [r for r in rows if r[0] >= cfg.min_vol]
    rows.sort(reverse=True)
    return [s for _, s in rows[:cfg.top_n]]


async def get_funding(ex):
    try:
        fr = await ex.fetch_funding_rates()
        return {s: v.get("fundingRate") for s, v in fr.items()}
    except Exception:
        return {}


def closed_only(raw, tf_ms, now):
    return raw[:-1] if raw and raw[-1][0] + tf_ms > now else raw


async def scan_symbol(name, ex, sym, funding, tf_ms, htf_ms, sem):
    async with sem:
        try:
            now = time.time() * 1000
            raw = closed_only(await retry(ex.fetch_ohlcv, sym, cfg.timeframe, limit=cfg.candles), tf_ms, now)
            if len(raw) < 120:
                return None
            regime = detect_regime(np.array(raw, dtype=float))
            regime_state[(name, sym)] = regime
            m = ex.markets[sym]
            cand = analyze(name, sym, m["base"], raw, tick_size(ex, m, raw[-1][4]), funding.get(sym), regime)
            if not cand:
                return None
            try:   # delta real de trades, solo para candidatos
                add_flow(cand, await retry(fetch_trade_delta, ex, sym, raw[-1][0], raw[-1][0] + tf_ms))
            except Exception:
                pass
            key = (name, sym)
            cached = htf_cache.get(key)
            if cached and time.time() - cached[0] < 900:
                tr = cached[1]
            else:
                h = closed_only(await retry(ex.fetch_ohlcv, sym, cfg.htf, limit=120), htf_ms, now)
                tr = htf_trend(h)
                htf_cache[key] = (time.time(), tr)
            cand.htf = tr
            if (tr == -1 and cand.side == "long") or (tr == 1 and cand.side == "short"):
                if cfg.htf_block_counter:
                    rej["contra_htf"] += 1
                    return None
            else:
                if tr != 0:
                    cand.features.add("trend_htf")
            return cand
        except Exception as e:
            print(f"[{name}] {sym}: {type(e).__name__}: {str(e)[:80]}")
            return None


def build_msg(c: Candidate, frac, risk_usd, notional):
    long = c.side == "long"
    head = "🟢 <b>LONG</b>" if long else "🔴 <b>SHORT</b>"
    grade = "A+" if c.score >= 11 else "A" if c.score >= 9.5 else "B"
    exs = " + ".join(NAMES.get(e, e) for e in c.exchanges)
    risk = abs(c.entry - c.sl) / c.entry * 100
    zone_lbl = "Zona de COMPRA" if long else "Zona de VENTA"
    feats = ", ".join(LABELS[f] for f in sorted(c.features) if f in LABELS) or "—"
    wr, k = tracker.recent_wr(30)
    hist = f"\n📈 Win rate reciente (TP1): {wr * 100:.0f}% ({k} señales)" if k >= 5 else ""
    fund = f"\n💸 Funding: {c.funding * 100:+.4f}%" if c.funding else ""
    if risk_usd > 0:
        src = "Kelly/2" if tracker.n_resolved() >= 30 else "fijo, <30 señales de muestra"
        size = (f"\n💰 Riesgo {frac * 100:.2f}% (${risk_usd:,.0f}) · Posición ≈ ${notional:,.0f} "
                f"({notional / risk_mgr.capital:.1f}x) [{src}]")
    else:
        size = "\n⛔ Sin ventaja estadística reciente: tamaño 0 (solo seguimiento)"
    return (f"{head} · <b>{c.base}/USDT</b> · {exs}\n"
            f"Score <b>{c.score}</b> ({grade}) · TF {cfg.timeframe} · {EMOJI.get(c.regime, '')} {c.regime}\n\n"
            f"{zone_lbl}: {fp(c.zone_btm)} – {fp(c.zone_top)}\n"
            f"➡️ Entrada: <code>{fp(c.entry)}</code>\n"
            f"🛑 SL: <code>{fp(c.sl)}</code> ({risk:.2f}%)\n"
            f"🎯 TP1: <code>{fp(c.tp1)}</code> ({cfg.rr1}R)\n"
            f"🎯 TP2: <code>{fp(c.tp2)}</code> ({cfg.rr2}R)\n\n"
            f"✅ Confluencias: {feats}\n"
            f"📊 Vol rel: {c.rel_vol:.1f}x{fund}{hist}{size}\n"
            f"⚠️ No es consejo financiero.")


async def cycle(clients, sem):
    t0 = time.time()
    rej.clear()
    tf_ms = list(clients.values())[0].parse_timeframe(cfg.timeframe) * 1000
    htf_ms = list(clients.values())[0].parse_timeframe(cfg.htf) * 1000
    await tracker.resolve(clients, tf_ms)

    cands = []
    for name, ex in clients.items():
        try:
            syms = await universe(ex)
            funding = await get_funding(ex)
            res = await asyncio.gather(*[scan_symbol(name, ex, s, funding, tf_ms, htf_ms, sem) for s in syms])
            found = [r for r in res if r]
            print(f"[{name}] {len(syms)} pares escaneados · {len(found)} toques de zona")
            cands += found
        except Exception as e:
            print(f"[{name}] error de ciclo: {e}")

    groups = {}
    for c in cands:
        groups.setdefault((c.base, c.side), []).append(c)
    final = []
    for g in groups.values():
        best = max(g, key=lambda x: tracker.score(x.features))
        if len(g) > 1:
            best.features.add("xex")
            best.exchanges = sorted({x.exchange for x in g})
        best.score = tracker.score(best.features)
        final.append(best)

    min_s = tracker.dynamic_min_score()
    p, n = tracker.p_overall(), tracker.n_resolved()
    frac = risk_mgr.risk_fraction(p, cfg.rr1, n)
    btc = btc_regime() if cfg.btc_filter else None
    sent = 0
    for c in sorted(final, key=lambda x: -x.score):
        if sent >= cfg.max_signals_cycle or tracker.sent_today() >= cfg.max_signals_day:
            rej["tope_envios"] += 1
            continue
        need = min_s + c.thr_adj + (cfg.htf_neutral_penalty if c.htf == 0 else 0.0)
        if c.score < need:
            rej["score"] += 1
            continue
        ok, why = quality_gate(c, btc)
        if not ok:
            rej[why] += 1
            continue
        key = f"{c.base}:{c.side}"
        if tracker.already_sent(key):
            rej["cooldown"] += 1
            continue
        risk_usd, notional = risk_mgr.size(c.entry, c.sl, frac)
        ok, why = risk_mgr.check(c.base, c.side, risk_usd, tracker.d["open"])
        if not ok:
            rej["riesgo"] += 1
            print(f"Riesgo bloquea {c.base} {c.side}: {why}")
            continue
        if risk_usd <= 0 and not cfg.send_no_edge:      # sin ventaja: se sigue en silencio para seguir aprendiendo
            tracker.mark_sent(key)
            tracker.add_signal(c, cfg.timeframe, 0.0, 0.0, group_of(c.base))
            rej["sin_ventaja(seguimiento)"] += 1
            continue
        await tg.send(build_msg(c, frac, risk_usd, notional))
        tracker.mark_sent(key)
        tracker.log_send()
        tracker.add_signal(c, cfg.timeframe, risk_usd, notional, group_of(c.base))
        sent += 1
    tracker.save()
    print(f"Ciclo {time.time() - t0:.0f}s · candidatos {len(final)} · enviadas {sent} · min_score {min_s}")
    if rej:
        print("Descartes: " + " · ".join(f"{k}={v}" for k, v in rej.most_common()))


def btc_regime():
    for (_, s), r in regime_state.items():
        if s.startswith("BTC/USDT"):
            return r
    return None


def regime_report():
    counts = {}
    for r in regime_state.values():
        counts[r.value] = counts.get(r.value, 0) + 1
    if not counts:
        return "🌡️ Aún no hay datos de régimen."
    tot = sum(counts.values())
    return "🌡️ <b>Regímenes (pares escaneados)</b>\n" + "\n".join(
        f"• {EMOJI.get(k, '')} {k}: {v} ({v / tot * 100:.0f}%)" for k, v in sorted(counts.items(), key=lambda x: -x[1]))


async def main():
    clients = await make_clients()
    sem = asyncio.Semaphore(cfg.concurrency)
    tf_s = list(clients.values())[0].parse_timeframe(cfg.timeframe)

    async def on_cmd(cmd, chat):
        if cmd in ("/stats", "/status"):
            await tg.send(tracker.summary() + "\n\n" + risk_mgr.heat_summary(tracker.d["open"]), chat)
        elif cmd == "/regime":
            await tg.send(regime_report(), chat)
        elif cmd == "/export":
            await tg.send_file(tracker.path, chat)
        elif cmd == "/start":
            await tg.send("🤖 Bot activo. Comandos: /stats, /regime, /export", chat)

    asyncio.create_task(tg.poll_commands(on_cmd))
    await tg.send(f"🤖 <b>VOB Bot v2 iniciado</b>\nExchanges: {', '.join(NAMES.get(e, e) for e in clients)} · TF {cfg.timeframe}\n"
                  f"Score mín: {cfg.min_score} · mín. confluencias: {cfg.min_features} · máx/día: {cfg.max_signals_day} · Capital ref: ${cfg.capital:,.0f} · "
                  f"Auto-aprendizaje: {'ON' if cfg.adaptive else 'OFF'}\n"
                  f"Muestra resuelta: {tracker.n_resolved()} señales")
    last_stats = time.time()
    try:
        while True:
            try:
                await cycle(clients, sem)
            except Exception as e:
                print("Error en ciclo:", e)
            if time.time() - last_stats > cfg.stats_hours * 3600:
                await tg.send(tracker.summary() + "\n\n" + risk_mgr.heat_summary(tracker.d["open"]))
                last_stats = time.time()
            now = time.time()
            await asyncio.sleep(max(5, (now // tf_s + 1) * tf_s + 3 - now))
    finally:
        for ex in clients.values():
            await ex.close()


if __name__ == "__main__":
    asyncio.run(main())
