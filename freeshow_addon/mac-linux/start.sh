#!/usr/bin/env bash
# Starts FreeShow on macOS or Linux and connects it to the OpenPew server.
# If FreeShow is not found, pass its path once: bash start.sh /path/to/FreeShow.AppImage
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

# Keeps the terminal window open after an error so the message can be read
trap '[ $? -eq 0 ] || [ ! -t 0 ] || read -rp "Press Enter to close"' EXIT

saved=""
[ ! -f config.json ] || saved="$(sed -n 's/^.*"freeshow_path": "\(.*\)".*$/\1/p' config.json)"

if [ "$(uname)" = Darwin ]; then
	name=FreeShow
	candidates=("${1:-}" "$saved" /Applications/FreeShow.app "$HOME/Applications/FreeShow.app")
else
	name=freeshow
	candidates=("${1:-}" "$saved" "$(command -v freeshow || true)" /opt/FreeShow/freeshow)
	# newest AppImage in the usual folders
	while IFS= read -r file; do candidates+=("$file"); done < <(
		find "$HOME" "$HOME/Applications" "$HOME/Downloads" "$HOME/Desktop" -maxdepth 1 -iname "freeshow*.AppImage" 2>/dev/null | sort -rV)
fi

app=""
for path in "${candidates[@]}"; do
	if [ -n "$path" ] && [ -e "$path" ]; then app="$path"; break; fi
done
if [ -z "$app" ] || { [ -n "${1:-}" ] && [ "$app" != "$1" ]; }; then
	echo "FreeShow not found. Pass its path: bash start.sh /path/to/FreeShow" >&2
	exit 1
fi

program="$app"
if [ -d "$app" ]; then program="$app/Contents/MacOS/FreeShow"; fi
if [ ! -x "$program" ]; then
	echo "$program is not executable. Allow it with: chmod +x \"$program\"" >&2
	exit 1
fi

running=no
if pgrep -u "$(id -u)" -x "$name" >/dev/null; then running=yes; fi

# FreeShow contains Node.js and runs the script itself, so nothing else has to be installed.
# --no-sandbox has no effect on the script. Without it, the AppImage puts it first on some systems, which Node.js rejects.
ELECTRON_RUN_AS_NODE=1 "$program" "$PWD/connect.js" "$app" "$running" --no-sandbox
