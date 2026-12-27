"""The web application: website, connections to viewers and to FreeShow."""
import asyncio
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .admin import create_admin_router
from .config import SERVER_DIR, Settings
from .freeshow import FreeShowEndpoint
from .hub import Hub, Viewer
from .languages import KNOWN_LANGUAGES, Languages, own_name
from .store import Store
from .translation import Translator

log = logging.getLogger("uvicorn.error")

STATIC_DIR = SERVER_DIR / "static"
PING_INTERVAL = 25  # seconds. Lets the web page detect dead connections.
CLOSE_NO_LANGUAGE = 4404  # viewer.js returns to the language selection
SECURITY_HEADERS = {
	"Content-Security-Policy": (
		"default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
		"connect-src 'self' ws: wss:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
	),
	"X-Content-Type-Options": "nosniff",
	"Referrer-Policy": "no-referrer",
	"Cache-Control": "no-cache",
}


def create_app(settings: Settings, translator: Translator | None = None) -> FastAPI:
	translator = translator or Translator(settings)
	store = Store(settings.data_dir, settings.languages)
	hub = Hub(translator.translate, store.enabled)
	languages = Languages(store, translator)

	async def record_statistics():
		while True:
			await languages.refresh()
			await asyncio.sleep(60 - time.time() % 60)
			store.record(hub.take_minute(), int(time.time() // 60) - 1)

	@asynccontextmanager
	async def lifespan(_app: FastAPI):
		if not store.enabled:
			log.warning("Translation is turned off on the admin page")
		statistics = asyncio.create_task(record_statistics())
		yield
		statistics.cancel()
		store.record(hub.take_minute())
		hub.close()
		store.close()
		await translator.close()

	async def warm_up():
		if visible := languages.visible():
			await translator.warm_up(visible[0])

	app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
	freeshow = FreeShowEndpoint(settings, hub, on_connect=warm_up)

	@app.middleware("http")
	async def add_security_headers(request, call_next):
		response = await call_next(request)
		response.headers.update(SECURITY_HEADERS)
		if request.url.path.startswith("/admin"):
			response.headers.update({"Cache-Control": "no-store", "X-Robots-Tag": "noindex"})
		return response

	@app.websocket("/ws/freeshow")
	async def freeshow_socket(ws: WebSocket):
		await freeshow.handle(ws)

	@app.websocket("/ws/viewer/{language}")
	async def viewer_socket(ws: WebSocket, language: str):
		if sum(hub.viewer_counts().values()) >= settings.max_viewers:
			return await ws.close()  # before accept(): rejected with HTTP 403
		await ws.accept()
		if language not in languages.visible():
			return await ws.close(CLOSE_NO_LANGUAGE)
		viewer = hub.join(language)
		try:
			await serve_viewer(ws, viewer)
		finally:
			hub.leave(viewer)

	@app.get("/api/languages")
	async def visible_languages():
		return [{"code": code, "name": own_name(code)} for code in languages.visible()]

	if settings.admin_password_hash:
		app.include_router(create_admin_router(settings, store, hub, languages, freeshow))

	app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

	@app.get("/")
	async def index():
		return FileResponse(STATIC_DIR / "index.html")

	@app.get("/{language}")
	async def viewer_page(language: str):
		if language not in languages.visible():
			if language in KNOWN_LANGUAGES:
				return RedirectResponse("/", 302)  # removed, but someone may still have the link
			raise HTTPException(404, "Unknown language")
		return FileResponse(STATIC_DIR / "viewer.html")

	return app


async def serve_viewer(ws: WebSocket, viewer: Viewer):
	async def send():
		while True:
			try:
				message = await asyncio.wait_for(viewer.queue.get(), PING_INTERVAL)
			except asyncio.TimeoutError:
				message = {"type": "ping"}
			if message is None:
				return
			await ws.send_json(message)

	async def wait_for_disconnect():
		await ws.receive()  # Viewers never send anything. If something arrives anyway, the connection is closed.

	tasks = [asyncio.create_task(send()), asyncio.create_task(wait_for_disconnect())]
	try:
		await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
	finally:
		for task in tasks:
			task.cancel()
		await asyncio.gather(*tasks, return_exceptions=True)
	try:
		await ws.close()
	except (RuntimeError, WebSocketDisconnect):
		pass  # was already disconnected
