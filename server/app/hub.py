"""History, on-demand translation and distribution to the open web pages.

Only languages that someone is watching get translated. Each of them has its own task,
so sentences stay in order and a slow language does not hold up the others.
"""
import asyncio
import logging
import secrets
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from .sentences import is_complete
from .store import Minute

log = logging.getLogger("uvicorn.error")

HISTORY_SIZE = 200
NEW_SESSION_AFTER = 2 * 60 * 60  # the history starts over after a break this long
PARAGRAPH_AFTER = 20  # seconds of silence after which a new paragraph starts
MAX_BEHIND = 8  # how many sentences to catch up on when someone joins or the translation is too slow
KEEP_TRANSLATING = 120  # seconds, in case the last viewer is only reloading or briefly locked their phone
MAX_PENDING = 50


@dataclass
class Entry:
	id: int
	original: str
	pause: bool
	translations: dict[str, str | None] = field(default_factory=dict)  # None = failed


class Viewer:
	def __init__(self, language: str):
		self.language = language
		self.queue: asyncio.Queue[dict | None] = asyncio.Queue(MAX_PENDING)

	def send(self, message: dict) -> bool:
		try:
			self.queue.put_nowait(message)
			return True
		except asyncio.QueueFull:
			return False

	def disconnect(self):
		while not self.queue.empty():
			self.queue.get_nowait()
		self.queue.put_nowait(None)


class Channel:
	"""A language that is currently needed."""

	def __init__(self):
		self.viewers: set[Viewer] = set()
		self.new_sentence = asyncio.Event()
		self.task: asyncio.Task | None = None
		self.stop_timer: asyncio.TimerHandle | None = None


class Hub:
	def __init__(self, translate: Callable[[str, str], Awaitable[str | None]], enabled: bool = True):
		self.translate = translate
		self.enabled = enabled  # manual switch on the admin page
		self.listening = False  # FreeShow is transcribing
		self.channels: dict[str, Channel] = {}
		self.history: deque[Entry] = deque(maxlen=HISTORY_SIZE)
		self.session = secrets.token_hex(8)
		self.minute = Minute()  # statistics since the last recording
		self.durations: dict[str, deque[float]] = {}
		self.last_id = 0
		self.last_time = 0.0

	@property
	def live(self) -> bool:
		return self.listening and self.enabled

	def viewer_counts(self) -> dict[str, int]:
		return {language: len(channel.viewers) for language, channel in self.channels.items()}

	def average_seconds(self, language: str) -> float | None:
		"""How long the latest translations took."""
		durations = self.durations.get(language)
		return round(sum(durations) / len(durations), 1) if durations else None

	def take_minute(self) -> Minute:
		"""Returns the statistics since the last call and starts over."""
		minute, self.minute = self.minute, Minute(viewers=self.viewer_counts(), live=self.live)
		return minute

	def join(self, language: str) -> Viewer:
		channel = self.channels.get(language)
		if not channel:
			channel = self.channels[language] = Channel()
			channel.task = asyncio.create_task(self._translate_channel(language, channel))
			log.info("Translation to %s started", language)
		if channel.stop_timer:
			channel.stop_timer.cancel()
			channel.stop_timer = None

		viewer = Viewer(language)
		viewer.send(self._snapshot(language))
		channel.viewers.add(viewer)
		self.minute.viewers[language] = max(self.minute.viewers.get(language, 0), len(channel.viewers))
		return viewer

	def leave(self, viewer: Viewer):
		channel = self.channels.get(viewer.language)
		if not channel:
			return
		channel.viewers.discard(viewer)
		if not channel.viewers and not channel.stop_timer:
			channel.stop_timer = asyncio.get_running_loop().call_later(KEEP_TRANSLATING, self._stop_channel, viewer.language)

	def close(self):
		for language in list(self.channels):
			self._stop_channel(language)

	def close_language(self, language: str):
		"""Stops a language that was removed. Its viewers are sent back to the language selection."""
		if channel := self.channels.get(language):
			self._stop_channel(language)
			for viewer in channel.viewers:
				viewer.disconnect()

	def set_listening(self, listening: bool):
		was_live = self.live
		self.listening = listening
		self._announce_live(was_live)

	def set_enabled(self, enabled: bool):
		was_live = self.live
		self.enabled = enabled
		self._announce_live(was_live)

	def _announce_live(self, was_live: bool):
		self.minute.live = self.minute.live or self.live
		if self.live != was_live:
			for channel in self.channels.values():
				self._broadcast(channel, {"type": "status", "live": self.live})

	def start_new_session(self):
		"""Empties the text on all pages."""
		self.history.clear()
		self.session = secrets.token_hex(8)
		for language, channel in self.channels.items():
			self._broadcast(channel, self._snapshot(language))

	def add_sentence(self, original: str):
		if not self.enabled:
			return
		self.minute.sentences += 1
		now = time.monotonic()
		if self.history and now - self.last_time > NEW_SESSION_AFTER:
			self.start_new_session()

		self.last_id += 1
		self.history.append(Entry(self.last_id, original, pause=now - self.last_time > PARAGRAPH_AFTER))
		self.last_time = now
		for channel in self.channels.values():
			channel.new_sentence.set()

	async def _translate_channel(self, language: str, channel: Channel):
		last_id = 0
		while True:
			entry = self._next_entry(language)
			if not entry:
				channel.new_sentence.clear()
				await channel.new_sentence.wait()
				continue
			if last_id and entry.id > last_id + 1:
				log.warning("Translation to %s is too slow, skipped %d sentences", language, entry.id - last_id - 1)
			last_id = entry.id

			start = time.monotonic()
			try:
				translated = await self.translate(entry.original, language)
			except Exception:
				log.exception("Unexpected error while translating to %s", language)
				translated = None
			self._count_translation(language, translated is not None, time.monotonic() - start)
			if translated and not is_complete(entry.original):
				translated = translated.removesuffix(".")  # the sentence continues: drop the period added by the translator

			entry.translations[language] = translated
			if self.history and entry.id >= self.history[0].id:
				self._broadcast(channel, {"type": "entry", "entry": self._for_language(entry, language)})

	def _count_translation(self, language: str, success: bool, seconds: float):
		if success:
			self.minute.translations += 1
			self.minute.translate_seconds += seconds
			self.durations.setdefault(language, deque(maxlen=20)).append(seconds)
		else:
			self.minute.failures += 1

	def _next_entry(self, language: str) -> Entry | None:
		"""The first sentence after the last translated one, at most MAX_BEHIND sentences back."""
		result = None
		for entry in list(self.history)[:-MAX_BEHIND - 1:-1]:
			if language in entry.translations:
				break
			result = entry
		return result

	def _stop_channel(self, language: str):
		channel = self.channels.pop(language)
		if channel.stop_timer:
			channel.stop_timer.cancel()
		channel.task.cancel()
		log.info("Translation to %s stopped", language)

	def _snapshot(self, language: str) -> dict:
		entries = [self._for_language(entry, language) for entry in self.history if language in entry.translations]
		return {"type": "history", "session": self.session, "live": self.live, "entries": entries}

	def _for_language(self, entry: Entry, language: str) -> dict:
		index = entry.id - self.history[0].id
		# gap because nobody was watching this language in between: new paragraph
		gap = index > 0 and language not in self.history[index - 1].translations
		return {
			"id": entry.id,
			"original": entry.original,
			"translated": entry.translations[language],
			"pause": entry.pause or gap,
		}

	def _broadcast(self, channel: Channel, message: dict):
		for viewer in list(channel.viewers):
			if not viewer.send(message):
				# too slow: disconnect, the page reconnects and receives the history
				viewer.disconnect()
				self.leave(viewer)
