"""Password and sessions for the admin page."""
import asyncio
import base64
import hashlib
import hmac
import ipaddress
import secrets
import time

MIN_PASSWORD_LENGTH = 10
SESSION_SECONDS = 12 * 60 * 60
MAX_FAILURES = 5  # per address
FAILURE_WINDOW = 15 * 60
SCRYPT = {"n": 2**15, "r": 8, "p": 1, "maxmem": 64 * 1024 * 1024}


class TooManyAttempts(Exception):
	pass


def hash_password(password: str) -> str:
	if len(password) < MIN_PASSWORD_LENGTH:
		raise ValueError(f"The password needs at least {MIN_PASSWORD_LENGTH} characters")
	salt = secrets.token_bytes(16)
	digest = hashlib.scrypt(password.encode(), salt=salt, **SCRYPT)
	return ":".join(("scrypt", _encode(salt), _encode(digest)))


def check_password(password: str, stored: str) -> bool:
	_, salt, digest = stored.split(":")
	actual = hashlib.scrypt(password.encode(), salt=_decode(salt), **SCRYPT)
	return hmac.compare_digest(actual, _decode(digest))


class Auth:
	def __init__(self, password_hash: str):
		self.password_hash = password_hash
		self._sessions: dict[str, float] = {}  # hash of the token: expiry
		self._failures: dict[str, list[float]] = {}
		self._slots = asyncio.Semaphore(2)  # checking a password needs 32 MB of memory on purpose

	async def login(self, password: str, address: str) -> str | None:
		"""Returns a session token, or None if the password is wrong."""
		now = time.monotonic()
		self._failures = {
			key: recent for key, times in self._failures.items()
			if (recent := [t for t in times if now - t < FAILURE_WINDOW])
		}
		attempts = self._failures.setdefault(_network(address), [])
		if len(attempts) >= MAX_FAILURES:
			raise TooManyAttempts
		attempts.append(now)  # counted before checking, so parallel attempts cannot slip through

		async with self._slots:
			correct = await asyncio.to_thread(check_password, password, self.password_hash)
		if not correct:
			return None

		self._failures.pop(_network(address), None)
		self._sessions = {key: expiry for key, expiry in self._sessions.items() if expiry > now}
		token = secrets.token_urlsafe(32)
		self._sessions[_fingerprint(token)] = now + SESSION_SECONDS
		return token

	def is_valid(self, token: str | None) -> bool:
		return bool(token) and self._sessions.get(_fingerprint(token), 0) > time.monotonic()

	def logout(self, token: str | None):
		self._sessions.pop(_fingerprint(token or ""), None)


def _fingerprint(token: str) -> str:
	return hashlib.sha256(token.encode()).hexdigest()


def _network(address: str) -> str:
	"""One IPv6 customer has a whole /64 network, so that counts as one address."""
	try:
		ip = ipaddress.ip_address(address)
	except ValueError:
		return address
	return str(ipaddress.ip_network((ip, 64), strict=False)) if ip.version == 6 else address


def _encode(data: bytes) -> str:
	return base64.urlsafe_b64encode(data).decode()


def _decode(text: str) -> bytes:
	return base64.urlsafe_b64decode(text)
