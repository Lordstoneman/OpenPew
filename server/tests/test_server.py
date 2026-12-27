"""Run in the server folder: pip install pytest && python -m pytest"""
import asyncio
import hashlib
import hmac
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.main import create_app
from app.sentences import SentenceBuffer
from app.translation import Translator

KEY = "test-schluessel-mit-mindestens-32-zeichen"


class FakeTranslator:
	available = None

	async def warm_up(self, language):
		pass

	async def available_languages(self):
		return self.available

	async def close(self):
		pass

	def __init__(self):
		self.calls = []

	async def translate(self, text, language):
		self.calls.append((language, text))
		return f"[{language}] {text}" if language != "ro" else None


@pytest.fixture
def make_client(tmp_path):
	clients = []

	def make(**settings):
		translator = FakeTranslator()
		app = create_app(Settings(_env_file=None, freeshow_key=KEY, **{"require_tls": False, "data_dir": tmp_path, **settings}), translator)
		client = TestClient(app).__enter__()
		client.translator = translator
		clients.append(client)
		return client

	yield make
	for client in clients:
		client.__exit__(None, None, None)


def login(ws, key=KEY):
	nonce = ws.receive_json()["nonce"]
	ws.send_json({"proof": hmac.new(key.encode(), nonce.encode(), hashlib.sha256).hexdigest()})


def expect_close(ws, code):
	with pytest.raises(WebSocketDisconnect) as e:
		ws.receive_json()
	assert e.value.code == code


def test_text_reaches_viewers(make_client):
	client = make_client()
	with client.websocket_connect("/ws/viewer/en") as en, client.websocket_connect("/ws/viewer/ro") as ro:
		history = en.receive_json()
		assert (history["type"], history["live"], history["entries"]) == ("history", False, [])
		ro.receive_json()
		with client.websocket_connect("/ws/freeshow") as freeshow:
			login(freeshow)
			assert freeshow.receive_json() == {"type": "ready"}
			freeshow.send_json({"type": "text", "text": "Hallo"})
			freeshow.send_json({"type": "text", "text": "Welt. Und"})
			assert en.receive_json() == {"type": "status", "live": True}
			assert en.receive_json()["entry"] == {"id": 1, "original": "Hallo Welt.", "translated": "[en] Hallo Welt.", "pause": True}
			ro.receive_json()
			assert ro.receive_json()["entry"]["translated"] is None
			freeshow.send_json({"type": "text", "text": "", "end": True})  # a short pause does not split the sentence
			freeshow.send_json({"type": "text", "text": "weiter. Rest"})
			assert en.receive_json()["entry"]["original"] == "Und weiter."
			freeshow.send_json({"type": "status", "listening": False})
			assert en.receive_json() == {"type": "status", "live": False}
			assert en.receive_json()["entry"]["original"] == "Rest"
	with client.websocket_connect("/ws/viewer/en") as late:
		assert len(late.receive_json()["entries"]) == 3


def test_wrong_key_is_rejected(make_client):
	with make_client().websocket_connect("/ws/freeshow") as ws:
		login(ws, "falsch")
		expect_close(ws, 4401)


def test_text_without_login_is_rejected(make_client):
	with make_client().websocket_connect("/ws/freeshow") as ws:
		ws.receive_json()
		ws.send_json({"type": "text", "text": "Eingeschleust."})
		expect_close(ws, 4400)


def test_unencrypted_freeshow_is_rejected_before_login(make_client):
	client = make_client(require_tls=True)
	with client.websocket_connect("/ws/freeshow") as ws:
		expect_close(ws, 4403)
	with client.websocket_connect("wss://testserver/ws/freeshow") as ws:
		assert ws.receive_json()["type"] == "login"


@pytest.mark.parametrize("message", ["kein json", '{"type":"quatsch"}', '{"type":"text","text":"' + "a" * 2001 + '"}', "[]"])
def test_invalid_messages_close_the_connection(make_client, message):
	with make_client().websocket_connect("/ws/freeshow") as ws:
		login(ws)
		ws.receive_json()
		ws.send_text(message)
		expect_close(ws, 4400)


def test_viewers_cannot_send_and_are_limited(make_client):
	client = make_client(max_viewers=1)
	with client.websocket_connect("/ws/viewer/en") as ws:
		ws.receive_json()
		with pytest.raises(WebSocketDisconnect), client.websocket_connect("/ws/viewer/en"):
			pass
		ws.send_text("Hallo")
		expect_close(ws, 1000)
	with client.websocket_connect("/ws/viewer/xx") as ws:
		expect_close(ws, 4404)


def test_pages(make_client):
	client = make_client()
	for path in ("/", "/en", "/static/viewer.js", "/api/languages"):
		response = client.get(path)
		assert response.status_code == 200
		assert "script-src 'self'" in response.headers["content-security-policy"]
	for path in ("/xx", "/openapi.json", "/docs", "/static/../.env", "/static/%2e%2e/.env"):
		assert client.get(path).status_code == 404


def test_short_key_is_refused():
	with pytest.raises(ValueError):
		Settings(_env_file=None, freeshow_key="kurz")


def test_sentences():
	buffer = SentenceBuffer()
	assert buffer.add("Am 3. Oktober kommt") == []
	assert buffer.add("Dr. Müller, z. B. hierher") == []
	assert buffer.flush() == ["Am 3. Oktober kommt Dr. Müller, z. B. hierher"]
	assert buffer.add("Ja") == []
	assert buffer.add("!", glue=True) == ["Ja!"]
	assert buffer.add(",", glue=True) == []
	assert buffer.add("Rest") == []
	assert buffer.flush() == ["Rest"]
	assert buffer.flush() == []


@pytest.mark.parametrize("engine", ["ollama", "libretranslate"])
def test_translators(engine):
	def answer(request):
		body = json.loads(request.content)
		if engine == "ollama":
			prompt = body["messages"][0]["content"]
			assert prompt.endswith(":\n\n\nHallo Welt")
			return httpx.Response(200, json={"message": {"content": "Hello world\n"}} if "to English (en) translator" in prompt else {"message": {"content": ""}})
		assert (body["q"], body["source"]) == ("Hallo Welt", "de")
		return httpx.Response(200, json={"translatedText": "Hello world"}) if body["target"] == "en" else httpx.Response(500)

	translator = Translator(Settings(_env_file=None, freeshow_key=KEY, translator=engine), httpx.MockTransport(answer))
	assert [asyncio.run(translator.translate("Hallo Welt", code)) for code in ("en", "ro")] == ["Hello world", None]


def test_unreachable_translator_does_not_crash():
	settings = Settings(_env_file=None, freeshow_key=KEY, ollama_url="http://127.0.0.1:9")
	assert asyncio.run(Translator(settings).translate("Hallo", "en")) is None


def test_long_sentences_are_split_at_commas():
	buffer = SentenceBuffer(soft_limit=12, hard_limit=20)
	assert buffer.add("Als er an diesem Morgen aus dem Haus ging, dachte er") == []
	assert buffer.add("noch lange nach") == ["Als er an diesem Morgen aus dem Haus ging,"]
	assert buffer.text == "dachte er noch lange nach"
	assert len(buffer.add("wort " * 15)) == 1
	assert buffer.text == ""


def test_only_watched_languages_are_translated(make_client, monkeypatch):
	monkeypatch.setattr("app.hub.KEEP_TRANSLATING", 0.1)
	client = make_client(languages=["en", "fr", "uk"])
	calls = client.translator.calls
	with client.websocket_connect("/ws/freeshow") as freeshow:
		login(freeshow)
		freeshow.receive_json()
		for i in range(12):
			freeshow.send_json({"type": "text", "text": f"Satz {i}a."})
		freeshow.send_json({"type": "ping"})
		freeshow.receive_json()
		assert calls == []  # nobody is watching

		with client.websocket_connect("/ws/viewer/fr") as fr:
			assert fr.receive_json()["entries"] == []
			caught_up = [fr.receive_json()["entry"] for _ in range(8)]  # the latest sentences are caught up on
			assert [entry["original"] for entry in caught_up] == [f"Satz {i}a." for i in range(4, 12)]
			assert [entry["pause"] for entry in caught_up] == [True] + [False] * 7
			with client.websocket_connect("/ws/viewer/fr") as second:
				assert len(second.receive_json()["entries"]) == 8
				freeshow.send_json({"type": "text", "text": "Neu."})
				assert fr.receive_json()["entry"] == second.receive_json()["entry"]
		assert {language for language, _ in calls} == {"fr"}
		assert len(calls) == 9  # two viewers, but only one translation per sentence

		time.sleep(0.3)
		freeshow.send_json({"type": "text", "text": "Keiner mehr da."})
		freeshow.send_json({"type": "ping"})
		freeshow.receive_json()
		assert len(calls) == 9


def test_reload_does_not_interrupt_the_translation(make_client):
	client = make_client()
	with client.websocket_connect("/ws/freeshow") as freeshow:
		login(freeshow)
		freeshow.receive_json()
		with client.websocket_connect("/ws/viewer/en") as ws:
			session = ws.receive_json()["session"]
		freeshow.send_json({"type": "text", "text": "Zwischendurch."})
		freeshow.send_json({"type": "ping"})
		freeshow.receive_json()
		with client.websocket_connect("/ws/viewer/en") as ws:
			history = ws.receive_json()
			assert history["session"] == session
			assert [entry["original"] for entry in history["entries"]] == ["Zwischendurch."]
