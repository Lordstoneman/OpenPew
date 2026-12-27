"""Settings. They are stored in the .env file next to the app folder, which is created on first start."""
import os
import secrets
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

SERVER_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = SERVER_DIR / ".env"

ENV_TEMPLATE = """\
# Secret key for FreeShow. Do not share it and do not commit it to Git.
FREESHOW_KEY={key}

# Password for the admin page (/admin), stored as a hash. Set it with: sudo bash setup.sh --admin-password
ADMIN_PASSWORD_HASH=

# Spoken language and target languages (codes such as en, ro, fr).
# LANGUAGES only applies until you change the languages on the admin page.
SOURCE_LANGUAGE=de
LANGUAGES=en,ro

# ollama = better quality, needs a graphics card. libretranslate = runs without one.
TRANSLATOR=ollama
OLLAMA_MODEL=translategemma:4b

# 127.0.0.1 = only reachable through the HTTPS proxy, 0.0.0.0 = directly from the network
HOST=127.0.0.1
PORT=8000

# true = FreeShow may only connect over an encrypted connection (wss://)
REQUIRE_TLS=true
"""


class Settings(BaseSettings):
	model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

	freeshow_key: SecretStr = Field(min_length=32)
	admin_password_hash: str = Field(default="", pattern=r"^(scrypt:[\w=-]+:[\w=-]+)?$")
	source_language: str = "de"
	languages: Annotated[list[str], NoDecode] = ["en", "ro"]
	translator: Literal["ollama", "libretranslate"] = "ollama"
	ollama_url: str = "http://127.0.0.1:11434"
	ollama_model: str = "translategemma:4b"
	libretranslate_url: str = "http://127.0.0.1:5055"
	host: str = "127.0.0.1"
	port: int = 8000
	require_tls: bool = True
	trusted_proxies: str = "127.0.0.1"  # X-Forwarded headers are accepted from these addresses
	max_viewers: int = 500
	# systemd sets STATE_DIRECTORY to the only folder the service may write to
	data_dir: Path = Field(default_factory=lambda: Path(os.environ.get("STATE_DIRECTORY") or SERVER_DIR / "data"))

	@field_validator("languages", mode="before")
	@classmethod
	def split_languages(cls, value):
		if isinstance(value, str):
			value = [code.strip() for code in value.split(",") if code.strip()]
		if not value:
			raise ValueError("specify at least one language")
		return value


def create_env_file() -> bool:
	"""Creates .env with a random key if it does not exist yet."""
	if ENV_FILE.exists():
		return False
	ENV_FILE.touch(mode=0o600)
	ENV_FILE.write_text(ENV_TEMPLATE.format(key=secrets.token_urlsafe(32)), encoding="utf-8")
	return True
