#!/usr/bin/env bash
# Removes everything setup.sh has set up, including an earlier installation in /opt.
# The folder you originally installed from is kept, you can delete it yourself afterwards.
#
#   sudo bash uninstall.sh          asks whether Ollama and Caddy should be removed too
#   sudo bash uninstall.sh --all    also removes Ollama with all models and Caddy, without asking
#   sudo bash uninstall.sh --yes    without asking, keeps Ollama and Caddy installed
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
MODE=ask

step() { printf '\n\033[1;35m== %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33mWarning: %s\033[0m\n' "$*"; }
die() { printf '\033[1;31mError: %s\033[0m\n' "$*" >&2; exit 1; }
confirm() {
	case "$MODE" in all) return 0 ;; yes) return 1 ;; esac
	local answer
	read -rp "$1 [y/N] " answer
	[[ "$answer" =~ ^[yYjJ] ]]
}

case "${1:-}" in
	"") ;;
	--all) MODE=all ;;
	--yes) MODE=yes ;;
	*) die "Unknown option: $1" ;;
esac
[ "$(id -u)" = 0 ] || die "Please run with sudo: sudo bash uninstall.sh"

# The service knows which folder was actually used for the installation
# ("speechtranslator" is the name from before the project was renamed)
INSTALL_DIR="$(sed -n 's/^WorkingDirectory=//p' /etc/systemd/system/openpew.service /etc/systemd/system/speechtranslator.service 2>/dev/null | head -1 || true)"
if [ -z "$INSTALL_DIR" ] || [ ! -f "$INSTALL_DIR/app/main.py" ]; then INSTALL_DIR="$DIR"; fi
# Protection against wrong paths: only continue if our program is really there
[ -f "$INSTALL_DIR/app/freeshow.py" ] || die "No installation found. Please run uninstall.sh in the server folder."

STATE="$INSTALL_DIR/.installed"
installed_by_setup() { grep -qxF "$1" "$STATE" 2>/dev/null; }
get_env() { sed -n "s/^$1=//p" "$INSTALL_DIR/.env" 2>/dev/null | tail -1 | tr -d ' \r' || true; }
MODEL="$(get_env OLLAMA_MODEL)"
USES_OLLAMA=false
if [ "$(get_env TRANSLATOR)" = ollama ] || installed_by_setup ollama; then USES_OLLAMA=true; fi

# If setup.sh only copied the code there, the copy is deleted as well
COPIED=false
if installed_by_setup copied || { [ "$INSTALL_DIR" = /opt/speechtranslator ] && [ "$DIR" != "$INSTALL_DIR" ]; }; then COPIED=true; fi

step "This will be removed"
echo "  - the services openpew and libretranslate"
echo "  - settings and the key for FreeShow ($INSTALL_DIR/.env)"
echo "  - languages chosen on the admin page and all statistics (/var/lib/openpew)"
echo "  - installed packages and language models in $INSTALL_DIR (.venv, .libretranslate)"
if $COPIED; then echo "  - the program itself in $INSTALL_DIR"; fi
echo "  - leftovers of an earlier installation in /opt"
[ "$(ls /etc/caddy/openpew.caddy /etc/caddy/speechtranslator.caddy 2>/dev/null)" = "" ] || echo "  - the domain entry in Caddy"
case "$MODE" in
	all) echo "  - Ollama with ALL models and Caddy, even if other programs use them" ;;
	ask) confirm "Continue?" || exit 0 ;;
esac

step "Removing services"
systemctl disable -q --now openpew 2>/dev/null || true
systemctl disable -q --now speechtranslator 2>/dev/null || true
systemctl disable -q --now libretranslate 2>/dev/null || true
rm -f /etc/systemd/system/openpew.service /etc/systemd/system/speechtranslator.service /etc/systemd/system/libretranslate.service
systemctl daemon-reload

if [ -f /etc/caddy/openpew.caddy ] || [ -f /etc/caddy/speechtranslator.caddy ]; then
	step "Removing the domain from Caddy"
	rm -f /etc/caddy/openpew.caddy /etc/caddy/Caddyfile.before-openpew
	rm -f /etc/caddy/speechtranslator.caddy /etc/caddy/Caddyfile.before-speechtranslator /etc/caddy/Caddyfile.vor-speechtranslator
	sed -i -E '\#^import /etc/caddy/(openpew|speechtranslator)\.caddy$#d' /etc/caddy/Caddyfile
	systemctl reload caddy 2>/dev/null || warn "Caddy could not be reloaded."
	if dpkg -s caddy >/dev/null 2>&1; then
		if installed_by_setup caddy; then hint="was installed by setup.sh"; else hint="may have been there before"; fi
		if confirm "Remove Caddy completely? It $hint, other websites may need it."; then
			apt-get purge -y -qq caddy >/dev/null
			echo "Caddy removed"
		fi
	fi
fi

remove_ollama() {
	local binary
	binary="$(command -v ollama)"
	case "$binary" in
		/usr/local/bin/ollama | /usr/bin/ollama | /bin/ollama) ;;
		*) warn "Ollama was installed in a different way ($binary), please remove it yourself."; return ;;
	esac
	if dpkg -S "$binary" >/dev/null 2>&1; then
		warn "Ollama comes from a system package, please remove it with apt."
		return
	fi
	systemctl disable -q --now ollama 2>/dev/null || true
	rm -rf /etc/systemd/system/ollama.service /etc/systemd/system/ollama.service.d
	systemctl daemon-reload
	rm -f /usr/local/bin/ollama /usr/bin/ollama
	rm -rf /usr/local/lib/ollama /usr/lib/ollama /usr/share/ollama
	userdel ollama 2>/dev/null || true
	groupdel ollama 2>/dev/null || true
	echo "Ollama removed"
}

if $USES_OLLAMA && command -v ollama >/dev/null; then
	step "Ollama"
	echo "Installed models:"
	ollama list 2>/dev/null || true
	if installed_by_setup ollama; then hint="was installed by setup.sh"; else hint="may have been there before"; fi
	if confirm "Remove Ollama with ALL of these models? It $hint."; then
		remove_ollama
	elif [ -n "$MODEL" ]; then
		if { [ "$MODE" = yes ] && installed_by_setup "model $MODEL"; } || confirm "Delete only the translation model $MODEL?"; then
			ollama rm "$MODEL" || warn "$MODEL could not be deleted."
		fi
	fi
fi

step "Removing files"
rm -rf "${INSTALL_DIR:?}/.venv" "${INSTALL_DIR:?}/.libretranslate"
rm -f "${INSTALL_DIR:?}/.env" "${INSTALL_DIR:?}/.env.old" "${INSTALL_DIR:?}/.env.alt" "${INSTALL_DIR:?}/.installed"
if $COPIED; then
	rm -rf "${INSTALL_DIR:?}/app" "${INSTALL_DIR:?}/static" "${INSTALL_DIR:?}/admin"
	rm -f "${INSTALL_DIR:?}/requirements.txt" "${INSTALL_DIR:?}/setup.sh" "${INSTALL_DIR:?}/uninstall.sh" "${INSTALL_DIR:?}/README.md"
	cd /
	rmdir --ignore-fail-on-non-empty "$INSTALL_DIR"  # your own files in it are kept
fi
rm -rf /opt/libretranslate /var/lib/libretranslate /var/lib/openpew /var/lib/speechtranslator
for user in openpew speechtranslator libretranslate; do
	if id "$user" >/dev/null 2>&1; then userdel "$user" || true; fi
done

step "Done"
if [ -d "$INSTALL_DIR" ] && $COPIED; then echo "$INSTALL_DIR still contains other files, they were not touched."; fi
if [ -f "$DIR/app/main.py" ]; then echo "Only the source code in $DIR is left. You can delete that folder now."; fi
echo "General packages such as python3-venv and curl were not removed."
echo "On the PC with FreeShow, delete the freeshow_addon folder and start FreeShow normally again."
if command -v ufw >/dev/null; then echo "To find firewall rules you added yourself: sudo ufw status numbered"; fi
