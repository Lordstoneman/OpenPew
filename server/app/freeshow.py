"""Connection from FreeShow: checks the login and receives the transcript."""
import asyncio
import hashlib
import hmac
import logging
import secrets
from typing import Awaitable, Callable, Literal

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, ValidationError

from .config import Settings
from .hub import Hub
from .sentences import SentenceBuffer

log = logging.getLogger("uvicorn.error")

LOGIN_TIMEOUT = 10
IDLE_SECONDS = 5.0  # only submit an unfinished sentence after this long without new text

# custom close codes, evaluated by start.ps1 and freeshow_hook.js
CLOSE_INVALID = 4400
CLOSE_WRONG_KEY = 4401
CLOSE_NOT_ENCRYPTED = 4403


class Login(BaseModel):
	proof: str = Field(max_length=128)


class Message(BaseModel):
	type: Literal["text", "status", "ping"]
	text: str = Field(default="", max_length=2000)
	glue: bool = False
	listening: bool = False


class FreeShowEndpoint:
	def __init__(self, settings: Settings, hub: Hub, on_connect: Callable[[], Awaitable]):
		self.settings = settings
		self.hub = hub
		self.on_connect = on_connect
		self.background_task: asyncio.Task | None = None
		self.logged_in = 0

	async def handle(self, ws: WebSocket):
		await ws.accept()
		if self.settings.require_tls and ws.url.scheme != "wss":
			log.warning("FreeShow rejected: connection is not encrypted (REQUIRE_TLS)")
			return await ws.close(CLOSE_NOT_ENCRYPTED)

		try:
			if not await self._login(ws):
				log.warning("FreeShow rejected: wrong key (%s)", _address(ws))
				return await ws.close(CLOSE_WRONG_KEY)
			await self._receive(ws)
		except WebSocketDisconnect:
			pass
		except (ValidationError, KeyError, asyncio.TimeoutError):
			log.warning("Invalid message from %s", _address(ws))
			await ws.close(CLOSE_INVALID)

	async def _login(self, ws: WebSocket) -> bool:
		"""FreeShow proves that it knows the key without ever sending it."""
		nonce = secrets.token_hex(32)
		await ws.send_json({"type": "login", "nonce": nonce})
		login = Login.model_validate_json(await asyncio.wait_for(ws.receive_text(), LOGIN_TIMEOUT))

		key = self.settings.freeshow_key.get_secret_value().encode()
		expected = hmac.new(key, nonce.encode(), hashlib.sha256).hexdigest()
		return hmac.compare_digest(expected.encode(), login.proof.encode())

	async def _receive(self, ws: WebSocket):
		buffer = SentenceBuffer()
		idle_timer: asyncio.TimerHandle | None = None

		def submit(sentences: list[str]):
			for sentence in sentences:
				self.hub.add_sentence(sentence)

		self.logged_in += 1
		log.info("FreeShow connected (%s)", _address(ws))
		try:
			await ws.send_json({"type": "ready"})
			if not self.background_task or self.background_task.done():
				self.background_task = asyncio.create_task(self.on_connect())
			while True:
				message = Message.model_validate_json(await ws.receive_text())
				if message.type == "ping":
					await ws.send_json({"type": "pong"})
				elif message.type == "status":
					self.hub.set_listening(message.listening)
					if not message.listening:
						submit(buffer.flush())
				else:
					self.hub.set_listening(True)
					if not message.text:
						continue  # marks a short pause in speech, the sentence may still continue
					submit(buffer.add(message.text, message.glue))
					if idle_timer:
						idle_timer.cancel()
					idle_timer = asyncio.get_running_loop().call_later(IDLE_SECONDS, lambda: submit(buffer.flush()))
		finally:
			if idle_timer:
				idle_timer.cancel()
			submit(buffer.flush())
			self.logged_in -= 1
			if not self.logged_in:
				self.hub.set_listening(False)
			log.info("FreeShow disconnected (%s)", _address(ws))


def _address(ws: WebSocket) -> str:
	return ws.client.host if ws.client else "?"
