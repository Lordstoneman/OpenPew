"""Start with: python -m app

    python -m app --test "Guten Morgen!"     only try out the translation
    python -m app --list-languages           used by setup.sh
    python -m app --hash-password            used by setup.sh, reads the password from standard input
"""
import argparse
import asyncio
import logging
import sys
import time

import uvicorn
from pydantic import ValidationError

from .auth import hash_password
from .config import ENV_FILE, Settings, create_env_file
from .main import create_app
from .store import read_languages
from .translation import WARM_UP_TIMEOUT, Translator


def load_settings() -> Settings:
	if create_env_file():
		print(f"Settings created: {ENV_FILE}\nThis file also contains the key for FreeShow (FREESHOW_KEY).")
	try:
		return Settings()
	except ValidationError as e:
		problems = "\n".join(f"  {'.'.join(map(str, error['loc'])).upper()}: {error['msg']}" for error in e.errors())
		sys.exit(f"Error in {ENV_FILE}:\n{problems}")


def current_languages(settings: Settings) -> list[str]:
	return read_languages(settings.data_dir) or settings.languages


async def test_translation(settings: Settings, text: str) -> bool:
	translator = Translator(settings)
	ok, total = True, 0.0
	for language in current_languages(settings):
		await translator.translate("Guten Morgen!", language, WARM_UP_TIMEOUT)  # load the language model, not counted
		start = time.monotonic()
		translated = await translator.translate(text, language)
		duration = time.monotonic() - start
		total += duration
		ok = ok and translated is not None
		print(f"  {language}: {translated or 'FAILED'}  ({duration:.1f} s)")
	await translator.close()

	print(f"  All languages together: {total:.1f} s. Only languages that someone is watching get translated.")
	if total > 4:
		print("  If all of them are open at once, this may be too slow for live use.")
	return ok


def main():
	parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	parser.add_argument("--test", metavar="TEXT")
	parser.add_argument("--list-languages", action="store_true")
	parser.add_argument("--hash-password", action="store_true")
	args = parser.parse_args()

	if args.hash_password:
		try:
			return print(hash_password(sys.stdin.read().rstrip("\r\n")))
		except ValueError as e:
			sys.exit(str(e))

	settings = load_settings()
	if args.list_languages:
		return print(",".join(current_languages(settings)))

	if args.test:
		sys.exit(0 if asyncio.run(test_translation(settings, args.test)) else 1)

	# The admin page asks for the state every few seconds, which would flood the logs
	logging.getLogger("uvicorn.access").addFilter(lambda record: "/admin/api/state" not in record.getMessage())
	uvicorn.run(
		create_app(settings),
		host=settings.host,
		port=settings.port,
		forwarded_allow_ips=settings.trusted_proxies,
		ws_max_size=16 * 1024,
		server_header=False,
	)


if __name__ == "__main__":
	main()
