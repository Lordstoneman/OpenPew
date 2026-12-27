"""Joins the word fragments from FreeShow into whole sentences."""
import re

SENTENCE_END = re.compile(r"[.!?…][\"'“”»«)]*(?=\s|$)")
# German abbreviations whose period does not end a sentence
ABBREVIATIONS = {"bzw", "ca", "dr", "etc", "evtl", "ggf", "hl", "kap", "nr", "prof", "st", "usw", "vgl"}
CLAUSE_END = re.compile(r"[,;:–](?=\s)")
MIN_CLAUSE_WORDS = 8


class SentenceBuffer:
	"""Very long sentences are split at a comma from soft_limit words on, and anywhere at hard_limit."""

	def __init__(self, soft_limit: int = 25, hard_limit: int = 45):
		self.soft_limit = soft_limit
		self.hard_limit = hard_limit
		self.text = ""

	def add(self, text: str, glue: bool = False) -> list[str]:
		"""Takes a piece of text and returns all sentences it completes.

		glue: belongs to the previous word without a space, e.g. a comma that arrives late.
		"""
		text = text.strip()
		if not text:
			return []
		self.text += text if glue or not self.text else " " + text

		sentences = []
		start = 0
		for match in SENTENCE_END.finditer(self.text):
			if match.group()[0] == "." and not _is_sentence_end(self.text[start:match.start()]):
				continue
			sentences.append(self.text[start:match.end()])
			start = match.end()
		self.text = self.text[start:].strip()

		words = len(self.text.split())
		if words >= self.soft_limit and (end := self._last_clause_end()):
			sentences.append(self.text[:end])
			self.text = self.text[end:].strip()
		elif words >= self.hard_limit:
			return _clean(sentences) + self.flush()
		return _clean(sentences)

	def flush(self) -> list[str]:
		"""Returns the unfinished rest, e.g. after a long pause in speech."""
		text, self.text = self.text, ""
		return _clean([text])

	def _last_clause_end(self) -> int | None:
		"""Last comma that has enough text before it for a usable translation."""
		ends = [match.end() for match in CLAUSE_END.finditer(self.text)]
		return next((end for end in reversed(ends) if len(self.text[:end].split()) >= MIN_CLAUSE_WORDS), None)


def is_complete(text: str) -> bool:
	return bool(re.search(r"[.!?…][\"'“”»«)]*$", text))


def _is_sentence_end(before: str) -> bool:
	"""The period in "3. Oktober", "z. B." or "Dr. Müller" does not end a sentence."""
	words = before.split()
	if not words:
		return False
	word = words[-1].strip("\"'“”„»«(").lower()
	return not (word.isdigit() or len(word.split(".")[-1]) <= 1 or word in ABBREVIATIONS)


def _clean(sentences: list[str]) -> list[str]:
	"""Removes punctuation that only arrived after the previous sentence had ended."""
	cleaned = (sentence.strip().lstrip(",.;:!?… ") for sentence in sentences)
	return [sentence for sentence in cleaned if re.search(r"\w", sentence)]
