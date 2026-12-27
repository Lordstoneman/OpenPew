"""Tests for the admin page, login and statistics."""
import asyncio
import re
import time

import pytest
from starlette.websockets import WebSocketDisconnect

from app.auth import Auth, TooManyAttempts, check_password, hash_password
from app.store import Minute, Store, read_languages
from test_server import login as freeshow_login
from test_server import make_client  # noqa: F401 (fixture)

PASSWORD = "richtiges passwort 123"
HASH = hash_password(PASSWORD)
HEADERS = {"X-Requested-With": "admin"}


def admin_client(make_client, **settings):  # noqa: F811
	client = make_client(admin_password_hash=HASH, **settings)
	assert client.post("/admin/login", json={"password": PASSWORD}, headers=HEADERS).status_code == 204
	return client


def test_everything_needs_the_password(make_client):  # noqa: F811
	client = make_client(admin_password_hash=HASH)
	paths = client.app.openapi()["paths"]
	checked = 0
	for path, methods in paths.items():
		if not path.startswith("/admin") or path in ("/admin", "/admin/login", "/admin/login.js", "/admin/admin.css"):
			continue
		for method in methods:
			response = client.request(method, path + ("?start=1&end=2" if "timeline" in path else ""), json={}, headers=HEADERS)
			assert response.status_code == 401, (method, path)
			checked += 1
	assert checked == 8
	assert "Passwort" in client.get("/admin").text and "Statistik" not in client.get("/admin").text
	assert client.get("/static/../admin/panel.js").status_code == 401
	assert client.get("/admin/api/state", cookies={"admin_session": "x"}).status_code == 401


def test_login(make_client):  # noqa: F811
	client = make_client(admin_password_hash=HASH)
	assert client.post("/admin/login", json={"password": PASSWORD}).status_code == 403  # header missing
	response = client.post("/admin/login", json={"password": PASSWORD}, headers=HEADERS)
	assert re.search("HttpOnly.*Path=/admin.*SameSite=strict", response.headers["set-cookie"])
	page = client.get("/admin")
	assert "Statistik" in page.text and page.headers["cache-control"] == "no-store"
	cookie = client.cookies["admin_session"]
	assert client.post("/admin/logout", json={}, headers=HEADERS).status_code == 204
	assert client.get("/admin/api/state", cookies={"admin_session": cookie}).status_code == 401


def test_password_guessing_is_blocked(make_client):  # noqa: F811
	client = make_client(admin_password_hash=HASH)
	codes = [client.post("/admin/login", json={"password": "falsch"}, headers=HEADERS).status_code for _ in range(6)]
	assert codes == [401] * 5 + [429]
	assert client.post("/admin/login", json={"password": PASSWORD}, headers=HEADERS).status_code == 429


def test_parallel_guesses_and_ipv6():
	async def run():
		auth = Auth(HASH)
		results = await asyncio.gather(*(auth.login("falsch", f"2001:db8::{i}") for i in range(8)), return_exceptions=True)
		assert sum(isinstance(r, TooManyAttempts) for r in results) == 3
		assert await auth.login(PASSWORD, "2001:db8:1::1")
	asyncio.run(run())


def test_https_is_required(make_client):  # noqa: F811
	client = make_client(admin_password_hash=HASH, require_tls=True)
	assert client.get("/admin").status_code == 403
	response = client.post("https://testserver/admin/login", json={"password": PASSWORD}, headers=HEADERS)
	assert response.status_code == 204 and "Secure" in response.headers["set-cookie"]


def test_no_admin_page_without_a_password(make_client):  # noqa: F811
	assert make_client().get("/admin").status_code == 404


def test_password_hash():
	assert HASH != hash_password(PASSWORD)
	assert check_password(PASSWORD, HASH) and not check_password("falsch", HASH)
	with pytest.raises(ValueError):
		hash_password("kurz")


def test_change_languages(make_client, tmp_path):  # noqa: F811
	client = admin_client(make_client)
	put = lambda codes: client.put("/admin/api/languages", json={"languages": codes}, headers=HEADERS).status_code
	assert read_languages(tmp_path) is None
	with client.websocket_connect("/ws/viewer/ro") as ro:
		ro.receive_json()
		assert put(["uk", "en"]) == 204
		with pytest.raises(WebSocketDisconnect):
			ro.receive_json()
	assert [entry["code"] for entry in client.get("/api/languages").json()] == ["uk", "en"]
	assert client.get("/ro", follow_redirects=False).headers["location"] == "/"
	assert client.get("/uk").status_code == 200
	for invalid in ([], ["en", "en"], ["xx"], ["de"], ["<script>"]):
		assert put(invalid) == 422
	assert read_languages(tmp_path) == ["uk", "en"]


def test_languages_without_a_model_are_hidden(make_client):  # noqa: F811
	client = admin_client(make_client, languages=["en", "uk"])
	client.app  # the first refresh may already have happened, so wait for the next one
	client.translator.available = {"en"}
	import app.languages
	app.languages.Languages.REFRESH_AFTER, before = -1, app.languages.Languages.REFRESH_AFTER
	try:
		state = client.get("/admin/api/state").json()
	finally:
		app.languages.Languages.REFRESH_AFTER = before
	assert [(entry["code"], entry["available"]) for entry in state["languages"]] == [("en", True), ("uk", False)]
	assert [entry["code"] for entry in client.get("/api/languages").json()] == ["en"]


def test_manual_switch_and_clear(make_client):  # noqa: F811
	client = admin_client(make_client)
	switch = lambda enabled: client.put("/admin/api/enabled", json={"enabled": enabled}, headers=HEADERS)
	with client.websocket_connect("/ws/viewer/en") as en, client.websocket_connect("/ws/freeshow") as freeshow:
		en.receive_json()
		freeshow_login(freeshow)
		freeshow.receive_json()
		freeshow.send_json({"type": "text", "text": "Eins."})
		assert en.receive_json() == {"type": "status", "live": True}
		assert en.receive_json()["entry"]["original"] == "Eins."

		switch(False)
		assert en.receive_json() == {"type": "status", "live": False}
		freeshow.send_json({"type": "text", "text": "Unsichtbar."})
		freeshow.send_json({"type": "ping"})
		freeshow.receive_json()
		state = client.get("/admin/api/state").json()
		assert (state["enabled"], state["live"], state["freeshow"], state["viewers"]) == (False, False, True, 1)

		switch(True)
		assert en.receive_json() == {"type": "status", "live": True}
		freeshow.send_json({"type": "text", "text": "Zwei."})
		assert en.receive_json()["entry"]["original"] == "Zwei."

		client.post("/admin/api/clear", json={}, headers=HEADERS)
		assert en.receive_json()["entries"] == []


def test_statistics(tmp_path):
	store = Store(tmp_path, ["en"])
	now = int(time.time() // 60) // 1440 * 1440 - 1000
	for i in range(10):
		viewers = {"en": 3, "ro": 1 if i < 5 else 0}
		store.record(Minute(viewers=viewers, live=True, sentences=6, translations=8, failures=1, translate_seconds=4), now + i)
	store.record(Minute(viewers={"en": 9}), now + 60)  # nobody is speaking
	store.record(Minute(viewers={"en": 9}, sentences=1), now + 200)  # too short, only a test
	store.record(Minute(viewers={"en": 5}, sentences=1), now + 300)
	store.record(Minute(viewers={"en": 7}, sentences=1), now + 300)  # same minute after a restart
	store.record(Minute(viewers={"en": 2}, sentences=1), now + 305)
	second, first = store.events(30)
	assert (first["start"], first["end"], first["peak"], first["average"]) == (now, now + 9, 4, 3.5)
	assert (first["sentences"], first["failures"], first["translate_ms"]) == (60, 10, 500)
	assert first["languages"] == [{"code": "en", "peak": 3, "minutes": 30}, {"code": "ro", "peak": 1, "minutes": 5}]
	assert (second["peak"], second["sentences"]) == (7, 3)
	assert store.timeline(now + 4, now + 5) == [
		{"minute": now + 4, "viewers": {"en": 3, "ro": 1}}, {"minute": now + 5, "viewers": {"en": 3}}
	]
