"""Settings changed on the admin page, and statistics. Stored in a small SQLite database.

The statistics only contain numbers per minute, nothing that identifies a viewer.
"""
import json
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

FILE_NAME = "speechtranslator.db"
KEEP_DAYS = 400
EVENT_GAP = 45  # minutes without speech after which a new event starts
MIN_EVENT = 5  # shorter ones are most likely technical tests

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS viewers (
	minute INTEGER NOT NULL, language TEXT NOT NULL, viewers INTEGER NOT NULL, PRIMARY KEY (minute, language)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS activity (
	minute INTEGER PRIMARY KEY, sentences INTEGER NOT NULL, translations INTEGER NOT NULL,
	failures INTEGER NOT NULL, translate_ms INTEGER NOT NULL
);
"""


@dataclass
class Minute:
	"""What happened since the last recording."""
	viewers: dict[str, int] = field(default_factory=dict)  # highest number per language
	live: bool = False
	sentences: int = 0
	translations: int = 0
	failures: int = 0
	translate_seconds: float = 0.0


class Store:
	def __init__(self, directory: Path, default_languages: list[str]):
		directory.mkdir(parents=True, exist_ok=True)
		# only ever used from the event loop, but the tests create the app in a different thread
		self.db = sqlite3.connect(directory / FILE_NAME, check_same_thread=False)
		self.db.executescript(SCHEMA)
		self.languages: list[str] = self._get("languages", default_languages)
		self.enabled: bool = self._get("enabled", True)

	def close(self):
		self.db.close()

	def set_languages(self, languages: list[str]):
		self._set("languages", languages)
		self.languages = languages

	def set_enabled(self, enabled: bool):
		self._set("enabled", enabled)
		self.enabled = enabled

	def record(self, data: Minute, minute: int | None = None):
		minute = int(time.time() // 60) if minute is None else minute
		with self.db:
			self.db.executemany(
				"INSERT INTO viewers VALUES (?, ?, ?) ON CONFLICT DO UPDATE SET viewers = max(viewers, excluded.viewers)",
				[(minute, language, count) for language, count in data.viewers.items() if count],
			)
			if data.live or data.sentences:
				self.db.execute(
					"INSERT INTO activity VALUES (?, ?, ?, ?, ?) ON CONFLICT DO UPDATE SET "
					"sentences = sentences + excluded.sentences, translations = translations + excluded.translations, "
					"failures = failures + excluded.failures, translate_ms = translate_ms + excluded.translate_ms",
					(minute, data.sentences, data.translations, data.failures, round(data.translate_seconds * 1000)),
				)
			if minute % 1440 == 0:
				for table in ("viewers", "activity"):
					self.db.execute(f"DELETE FROM {table} WHERE minute < ?", (minute - KEEP_DAYS * 1440,))

	def events(self, days: int) -> list[dict]:
		"""Stretches of time with speech, such as services. Newest first."""
		since = int(time.time() // 60) - days * 1440
		groups: list[list[tuple]] = []
		for row in self.db.execute("SELECT * FROM activity WHERE minute >= ? ORDER BY minute", (since,)):
			if not groups or row[0] - groups[-1][-1][0] > EVENT_GAP:
				groups.append([])
			groups[-1].append(row)

		events = []
		for rows in groups:
			start, end = rows[0][0], rows[-1][0]
			_, sentences, translations, failures, translate_ms = (sum(column) for column in zip(*rows))
			if not sentences or end - start + 1 < MIN_EVENT:
				continue
			peaks, minutes, totals = {}, {}, {}
			for minute, language, count in self._viewers(start, end):
				peaks[language] = max(peaks.get(language, 0), count)
				minutes[language] = minutes.get(language, 0) + count
				totals[minute] = totals.get(minute, 0) + count
			events.append({
				"start": start, "end": end, "sentences": sentences, "translations": translations, "failures": failures,
				"translate_ms": round(translate_ms / translations) if translations else None,
				"peak": max(totals.values(), default=0),
				"average": round(sum(totals.values()) / (end - start + 1), 1),
				"languages": [
					{"code": code, "peak": peaks[code], "minutes": minutes[code]}
					for code in sorted(minutes, key=minutes.get, reverse=True)
				],
			})
		return events[::-1]

	def timeline(self, start: int, end: int) -> list[dict]:
		"""Viewers per language for every minute."""
		timeline = [{"minute": minute, "viewers": {}} for minute in range(start, end + 1)]
		for minute, language, count in self._viewers(start, end):
			timeline[minute - start]["viewers"][language] = count
		return timeline

	def _viewers(self, start: int, end: int):
		return self.db.execute("SELECT minute, language, viewers FROM viewers WHERE minute BETWEEN ? AND ?", (start, end))

	def _get(self, key: str, default):
		row = self.db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
		return json.loads(row[0]) if row else default

	def _set(self, key: str, value):
		with self.db:
			self.db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, json.dumps(value)))


def read_languages(directory: Path) -> list[str] | None:
	"""The languages from the admin page without changing the database. For setup.sh and --test."""
	try:
		db = sqlite3.connect(f"{(directory / FILE_NAME).resolve().as_uri()}?mode=ro", uri=True)
		row = db.execute("SELECT value FROM settings WHERE key = 'languages'").fetchone()
		db.close()
	except sqlite3.OperationalError:  # not created yet
		return None
	return json.loads(row[0]) if row else None
