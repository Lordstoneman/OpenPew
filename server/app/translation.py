"""Translation with a model on your own server (Ollama or LibreTranslate)."""
import logging

import httpx

from .config import Settings
from .languages import english_name

log = logging.getLogger("uvicorn.error")

TIMEOUT = 20
WARM_UP_TIMEOUT = 180  # the first time, the model has to be loaded
ATTEMPTS = 2

# Format required by TranslateGemma, including the two blank lines before the text
PROMPT = (
	"You are a professional {source} ({source_code}) to {target} ({target_code}) translator. "
	"Your goal is to accurately convey the meaning and nuances of the original {source} text "
	"while adhering to {target} grammar, vocabulary, and cultural sensitivities.\n"
	"Produce only the {target} translation, without any additional explanations or commentary. "
	"Please translate the following {source} text into {target}:\n\n\n{text}"
)


class Translator:
	def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
		self.settings = settings
		self.source = settings.source_language
		self._request = self._ask_ollama if settings.translator == "ollama" else self._ask_libretranslate
		# trust_env=False: never send local requests through a proxy
		self._http = httpx.AsyncClient(timeout=TIMEOUT, trust_env=False, transport=transport)

	async def warm_up(self, language: str):
		"""Loads the model so the first sentence does not have to wait."""
		await self.translate("Guten Morgen!", language, WARM_UP_TIMEOUT)

	async def available_languages(self) -> set[str] | None:
		"""Languages with an installed model. None if there is no restriction or it cannot be determined."""
		if self.settings.translator == "ollama":
			return None
		try:
			response = await self._http.get(f"{self.settings.libretranslate_url}/languages", timeout=3)
			response.raise_for_status()
			return next((set(entry["targets"]) for entry in response.json() if entry["code"] == self.source), set()) or None
		except (httpx.HTTPError, ValueError, KeyError, TypeError):
			return None

	async def close(self):
		await self._http.aclose()

	async def translate(self, text: str, language: str, timeout: float = TIMEOUT) -> str | None:
		"""Returns None if the translation failed."""
		for _ in range(ATTEMPTS):
			try:
				if translated := (await self._request(text, language, timeout)).strip():
					return translated
				log.warning("Translation to %s was empty", language)
			except httpx.TimeoutException:
				log.warning("Translation to %s took longer than %s s", language, timeout)
				return None  # a second attempt would only add to the delay
			except (httpx.HTTPError, ValueError, KeyError) as e:
				log.warning("Translation to %s failed: %r", language, e)
		return None

	async def _ask_ollama(self, text: str, language: str, timeout: float) -> str:
		prompt = PROMPT.format(
			source=english_name(self.source), source_code=self.source,
			target=english_name(language), target_code=language, text=text,
		)
		data = await self._post(f"{self.settings.ollama_url}/api/chat", timeout, {
			"model": self.settings.ollama_model,
			"messages": [{"role": "user", "content": prompt}],
			"stream": False,
			"keep_alive": "2h",
			"options": {"temperature": 0, "num_predict": 512},
		})
		return data["message"]["content"]

	async def _ask_libretranslate(self, text: str, language: str, timeout: float) -> str:
		data = await self._post(f"{self.settings.libretranslate_url}/translate", timeout, {
			"q": text, "source": self.source, "target": language, "format": "text",
		})
		return data["translatedText"]

	async def _post(self, url: str, timeout: float, body: dict) -> dict:
		response = await self._http.post(url, json=body, timeout=timeout)
		response.raise_for_status()
		return response.json()
