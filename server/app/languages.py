"""Known languages and the ones viewers can currently choose."""
import time

from .store import Store

# code: (own name, English name)
KNOWN_LANGUAGES = {
	"ar": ("العربية", "Arabic"), "bg": ("Български", "Bulgarian"), "cs": ("Čeština", "Czech"), "da": ("Dansk", "Danish"),
	"de": ("Deutsch", "German"), "el": ("Ελληνικά", "Greek"), "en": ("English", "English"), "es": ("Español", "Spanish"),
	"fa": ("فارسی", "Persian"), "fr": ("Français", "French"), "he": ("עברית", "Hebrew"), "hi": ("हिन्दी", "Hindi"),
	"hr": ("Hrvatski", "Croatian"), "hu": ("Magyar", "Hungarian"), "it": ("Italiano", "Italian"), "ja": ("日本語", "Japanese"),
	"ko": ("한국어", "Korean"), "nl": ("Nederlands", "Dutch"), "pl": ("Polski", "Polish"), "pt": ("Português", "Portuguese"),
	"ro": ("Română", "Romanian"), "ru": ("Русский", "Russian"), "sk": ("Slovenčina", "Slovak"), "sq": ("Shqip", "Albanian"),
	"sr": ("Српски", "Serbian"), "sv": ("Svenska", "Swedish"), "sw": ("Kiswahili", "Swahili"), "ta": ("தமிழ்", "Tamil"),
	"th": ("ไทย", "Thai"), "tr": ("Türkçe", "Turkish"), "uk": ("Українська", "Ukrainian"), "ur": ("اردو", "Urdu"),
	"vi": ("Tiếng Việt", "Vietnamese"), "zh": ("中文", "Chinese"), "zh-Hans": ("简体中文", "Simplified Chinese"),
	"zh-Hant": ("繁體中文", "Traditional Chinese"),
}


def own_name(code: str) -> str:
	return KNOWN_LANGUAGES.get(code, (code, code))[0]


def english_name(code: str) -> str:
	return KNOWN_LANGUAGES.get(code, (code, code))[1]


class Languages:
	"""The chosen languages, minus those the translator has no model for."""

	REFRESH_AFTER = 10

	def __init__(self, store: Store, translator):
		self.store = store
		self.translator = translator
		self._available: set[str] | None = None  # None = no restriction known
		self._refreshed = float("-inf")

	async def refresh(self):
		if time.monotonic() - self._refreshed > self.REFRESH_AFTER:
			self._refreshed = time.monotonic()
			self._available = await self.translator.available_languages() or self._available

	def is_available(self, code: str) -> bool:
		return self._available is None or code in self._available

	def visible(self) -> list[str]:
		return [code for code in self.store.languages if self.is_available(code)]
