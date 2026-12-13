import asyncio
import os

import aiohttp

from settings import cfg


class Telegram:
    def __init__(self):
        self.base = f"https://api.telegram.org/bot{cfg.tg_token}"
        self.session = None
        self.offset = 0

    async def _s(self):
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=40))
        return self.session

    async def send(self, text, chat=None):
        chat = chat or cfg.tg_chat
        if not cfg.tg_token or not chat:
            print("[TELEGRAM no configurado]\n" + text + "\n")
            return
        try:
            s = await self._s()
            async with s.post(f"{self.base}/sendMessage", json={
                "chat_id": chat, "text": text[:4000], "parse_mode": "HTML",
                "disable_web_page_preview": True}) as r:
                if r.status != 200:
                    print("Telegram error", r.status, await r.text())
        except Exception as e:
            print("Telegram excepción:", e)

    async def send_file(self, path, chat=None):
        """Envía un archivo como documento (usado por /export)."""
        chat = chat or cfg.tg_chat
        if not os.path.exists(path):
            await self.send("📂 Aún no existe memory.json (todavía no hay señales guardadas).", chat)
            return
        try:
            with open(path, "rb") as f:
                blob = f.read()
            data = aiohttp.FormData()
            data.add_field("chat_id", str(chat))
            data.add_field("document", blob, filename=os.path.basename(path))
            s = await self._s()
            async with s.post(f"{self.base}/sendDocument", data=data) as r:
                if r.status != 200:
                    print("Telegram error", r.status, await r.text())
        except Exception as e:
            print("Telegram send_file excepción:", e)

    async def poll_commands(self, handler):
        """Escucha /stats /status /start."""
        if not cfg.tg_token:
            return
        while True:
            try:
                s = await self._s()
                async with s.get(f"{self.base}/getUpdates", params={"offset": self.offset, "timeout": 25}) as r:
                    data = await r.json()
                for u in data.get("result", []):
                    self.offset = u["update_id"] + 1
                    m = u.get("message") or {}
                    txt = (m.get("text") or "").strip().lower()
                    chat = str(m.get("chat", {}).get("id", ""))
                    if txt.startswith("/") and chat:
                        await handler(txt.split()[0].split("@")[0], chat)
            except Exception as e:
                print("poll error:", e)
                await asyncio.sleep(5)
