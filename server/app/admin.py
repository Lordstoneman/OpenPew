"""The admin page. Everything except the login needs a valid session."""
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .auth import SESSION_SECONDS, Auth, TooManyAttempts
from .config import SERVER_DIR, Settings
from .freeshow import FreeShowEndpoint
from .hub import Hub
from .languages import KNOWN_LANGUAGES, Languages, english_name, own_name
from .store import Store

log = logging.getLogger("uvicorn.error")

ADMIN_DIR = SERVER_DIR / "admin"
COOKIE = "admin_session"
MAX_BODY = 10_000


class LoginData(BaseModel):
	password: str = Field(max_length=200)


class LanguagesData(BaseModel):
	languages: list[str] = Field(min_length=1, max_length=len(KNOWN_LANGUAGES))


class EnabledData(BaseModel):
	enabled: bool


def create_admin_router(settings: Settings, store: Store, hub: Hub, languages: Languages, freeshow: FreeShowEndpoint) -> APIRouter:
	auth = Auth(settings.admin_password_hash)

	async def check_request(request: Request):
		if settings.require_tls and request.url.scheme != "https":
			raise HTTPException(403, "The admin page is only available over HTTPS")
		if request.method != "GET":
			# Browsers do not let other websites send this header, which prevents forged requests
			if request.headers.get("x-requested-with") != "admin":
				raise HTTPException(403, "Missing header")
			length = request.headers.get("content-length", "")
			if not length.isdigit() or int(length) > MAX_BODY:
				raise HTTPException(413, "Request too large")

	async def check_session(request: Request):
		if not auth.is_valid(request.cookies.get(COOKIE)):
			raise HTTPException(401, "Not logged in")

	public = APIRouter(prefix="/admin", dependencies=[Depends(check_request)])
	private = APIRouter(prefix="/admin", dependencies=[Depends(check_request), Depends(check_session)])

	# ---------- Login ----------

	@public.get("")
	async def page(request: Request):
		logged_in = auth.is_valid(request.cookies.get(COOKIE))
		return FileResponse(ADMIN_DIR / ("panel.html" if logged_in else "login.html"))

	@public.get("/login.js")
	async def login_script():
		return FileResponse(ADMIN_DIR / "login.js")

	@public.get("/admin.css")
	async def style():
		return FileResponse(ADMIN_DIR / "admin.css")

	@public.post("/login", status_code=204)
	async def login(data: LoginData, request: Request, response: Response):
		address = request.client.host if request.client else "?"
		try:
			token = await auth.login(data.password, address)
		except TooManyAttempts:
			log.warning("Admin login blocked, too many attempts (%s)", address)
			raise HTTPException(429, "Too many attempts")
		if not token:
			log.warning("Admin login failed (%s)", address)
			raise HTTPException(401, "Wrong password")
		log.info("Admin logged in (%s)", address)
		response.set_cookie(
			COOKIE, token, max_age=SESSION_SECONDS, path="/admin", httponly=True, samesite="strict",
			secure=request.url.scheme == "https",
		)

	# ---------- Only with a session ----------

	@private.get("/panel.js")
	async def panel_script():
		return FileResponse(ADMIN_DIR / "panel.js")

	@private.post("/logout", status_code=204)
	async def logout(request: Request, response: Response):
		auth.logout(request.cookies.get(COOKIE))
		response.delete_cookie(COOKIE, path="/admin")

	@private.get("/api/state")
	async def state():
		await languages.refresh()
		counts = hub.viewer_counts()
		return {
			"enabled": store.enabled,
			"live": hub.live,
			"freeshow": freeshow.logged_in > 0,
			"viewers": sum(counts.values()),
			"last_sentence": hub.history[-1].original if hub.history else None,
			"translator": settings.ollama_model if settings.translator == "ollama" else "LibreTranslate",
			"languages": [
				{
					"code": code, "name": own_name(code), "viewers": counts.get(code, 0),
					"available": languages.is_available(code), "seconds": hub.average_seconds(code),
				}
				for code in store.languages
			],
			"addable": [
				{"code": code, "name": own_name(code), "available": languages.is_available(code)}
				for code in sorted(KNOWN_LANGUAGES, key=english_name)
				if code not in store.languages and code != settings.source_language
			],
		}

	@private.put("/api/languages", status_code=204)
	async def set_languages(data: LanguagesData):
		allowed = (set(KNOWN_LANGUAGES) | set(store.languages)) - {settings.source_language}
		if len(set(data.languages)) != len(data.languages) or not set(data.languages) <= allowed:
			raise HTTPException(422, "Invalid languages")
		removed = set(store.languages) - set(data.languages)
		store.set_languages(data.languages)
		for language in removed:
			hub.close_language(language)
		log.info("Languages changed on the admin page: %s", ",".join(data.languages))

	@private.put("/api/enabled", status_code=204)
	async def set_enabled(data: EnabledData):
		store.set_enabled(data.enabled)
		hub.set_enabled(data.enabled)
		log.info("Translation turned %s on the admin page", "on" if data.enabled else "off")

	@private.post("/api/clear", status_code=204)
	async def clear():
		hub.start_new_session()

	@private.get("/api/events")
	async def events(days: int = 90):
		return store.events(max(1, min(days, 400)))

	@private.get("/api/timeline")
	async def timeline(start: int, end: int):
		if not 0 <= end - start <= 1440:
			raise HTTPException(422, "Invalid range")
		return store.timeline(start, end)

	router = APIRouter()
	router.include_router(public)
	router.include_router(private)
	return router
