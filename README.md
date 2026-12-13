# VOB Scanner Bot v2 — BingX + MEXC → Telegram

Escanea perpetuos USDT de BingX y MEXC, detecta toque de Order Block (rotura de estructura) con rechazo confirmado en vela cerrada y envía por Telegram: dirección, entrada, SL, TP1, TP2, confluencias, régimen y tamaño de riesgo.

## Capas
1. **Régimen** (trending_up/down, ranging, high_volatility): bloquea counter-trend en tendencia, ajusta buffer del SL y el score mínimo.
2. **Liquidez**: pools sin barrer (equal highs/lows, swings), *liquidity grab* y pool objetivo entre 1R y 5R.
3. **Order flow**: delta real de trades de la vela de señal (si los últimos 1000 trades la cubren) + absorción por delta estimado.
4. **Multi-exchange**: misma moneda/lado en ambos exchanges → confluencia `xex`.
5. **Aprendizaje bayesiano**: cada confluencia tiene un posterior Beta (wins/losses a TP1 vs SL). Peso = base × (1 + 4·lift·shrink), acotado 0.3x–1.6x. El score mínimo sube/baja con el win rate reciente.
6. **Riesgo**: <30 señales resueltas → riesgo fijo (0.5%); después half-Kelly con techo 1%. Límites de heat total, por grupo correlacionado, sin posiciones contrarias en el mismo grupo y apalancamiento máximo.

## Comandos Telegram
`/stats` · `/regime` · `/export` · `/start` (solo responde al `TELEGRAM_CHAT_ID`).

## Despliegue
1. Telegram: @BotFather → `/newbot` → token. Escribe `/start` al bot y saca tu chat id en `https://api.telegram.org/bot<TOKEN>/getUpdates`.
2. GitHub: `git init && git add . && git commit -m "vob bot v2" && git push`.
3. Railway: New Project → Deploy from GitHub. Variables: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (resto en `.env.example`).
4. **Volume montado en `/data`** y `DATA_DIR=/data`: sin él el aprendizaje se borra en cada redeploy.
5. Una sola instancia: dos réplicas se pisan en `getUpdates` y duplican señales.

## Notas
- Win rate medido a TP1 (2R por defecto): breakeven ≈ 33%. Si `/stats` muestra WR por debajo, el bot sube solo el score mínimo; con Kelly ≤ 0 el tamaño sale 0 (solo seguimiento).
- Sin red las pruebas: `python tests/smoke_test.py` y `python tests/scan_test.py`.
- Haz paper trading 2–4 semanas antes de usar dinero real. No es consejo financiero.
