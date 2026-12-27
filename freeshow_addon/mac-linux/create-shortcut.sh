#!/usr/bin/env bash
# Creates "FreeShow mit Übersetzung", which runs start.sh in a terminal window:
# as an app in ~/Applications on macOS, as an entry in the application menu on Linux.
# Run it again if you move the folder.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
name="FreeShow mit Übersetzung"
start="$PWD/start.sh"
chmod +x start.sh

if [ "$(uname)" = Darwin ]; then
	mkdir -p "$HOME/Applications"
	osacompile -o "$HOME/Applications/$name.app" \
		-e "do shell script \"open -a Terminal \" & quoted form of \"$start\""
	echo "Created: $HOME/Applications/$name.app"
	echo "Drag it to the Dock to keep it there."
	exit
fi

case "$start" in
	*[\"\$\`\\%]*) echo "Please move the folder to a path without the characters \" \$ \` \\ %" >&2; exit 1 ;;
esac
folder="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$folder"
cat >"$folder/openpew-freeshow.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=$name
Exec=bash "$start"
Icon=$PWD/icon.png
Terminal=true
Categories=AudioVideo;
DESKTOP
echo "Created: \"$name\" in the application menu. Right-click it there to pin it."
