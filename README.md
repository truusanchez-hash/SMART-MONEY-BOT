# VOB Scanner Bot — BingX + MEXC → Telegram

Escanea todos los perpetuos USDT líquidos de **BingX** y **MEXC**, detecta cuando el precio **toca una zona de compra/venta**
(Order Blocks por rotura de estructura, igual que tu indicador de TradingView), espera la **confirmación de rechazo**
en la vela y te manda por Telegram: dirección, entrada, SL, TP1, TP2 y las confluencias.

## Lógica (port de tu Pine)
- **Order Blocks**: pivotes (lookback 7) → rotura de estructura → vela extrema entre pivote y rotura, posición "Preciso", mitigación "Absoluto", sin solapamiento.
- **FVG** (filtro mínimo 0.4×ATR, mitigación "Medio"), **Premium/Descuento** (rango 60), **Delta/CVD** estimado por forma de vela, divergencia CVD, tendencia EMA 21/55 y 4H.
- Solo vela **cerrada** (sin repintado). Entrada = cierre de la vela de confirmación.

## ⭐ Edge Engine (lo diferencial)
1. **Confirmación de absorción**: no avisa por el simple toque; exige mecha de rechazo/cierre a favor dentro de la zona.
2. **Crowding por Funding**: suma puntos si el funding está extremo en contra de tu lado (combustible de squeeze).
3. **Confirmación cruzada BingX↔MEXC**: si la misma moneda toca zona en ambos exchanges, sube el score.
4. **Auto-aprendizaje**: el bot guarda cada señal, comprueba si llegó antes a TP1 o a SL y **reajusta el peso de cada confluencia**
   según lo que realmente funciona, y sube/baja el score mínimo según su win rate reciente. `/stats` te muestra qué factores aportan ventaja.

## Instalación
```bash
git init && git add . && git commit -m "vob bot"
git branch -M main
git remote add origin https://github.com/TU_USUARIO/vob-bot.git
git push -u origin main
```

### Telegram
1. @BotFather → `/newbot` → copia el **token**.
2. Escribe `/start` a tu bot. Tu **chat id**: abre `https://api.telegram.org/bot<TOKEN>/getUpdates` y busca `"chat":{"id":...}`.

### Railway
1. New Project → Deploy from GitHub repo → elige el repo.
2. Variables: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (el resto es opcional, ver `.env.example`).
3. (Recomendado) Añade un **Volume** montado en `/data` y pon `DATA_DIR=/data` para que la memoria de aprendizaje sobreviva a los redeploys.
4. Deploy. Debe llegarte el mensaje "Bot iniciado".

### Local
```bash
pip install -r requirements.txt
cp .env.example .env   # y exporta las variables
python -m bot.main
```

## Notas importantes
- Empieza con `TOP_N=150`; si ves límites de rate (429), baja `CONCURRENCY` o `TOP_N`.
- Para 1m cambia `TIMEFRAME=1m` (más ruido y más carga; sube `MIN_SCORE`).
- Las señales son estadísticas, no garantizadas. Haz paper trading 2–4 semanas y revisa `/stats` antes de usar dinero real.
