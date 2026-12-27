#!/usr/bin/env bash
# Sets up OpenPew on a Linux server (Debian or Ubuntu with systemd).
# Installs to /opt/openpew or a folder of your choice. If you choose the folder that contains
# setup.sh, nothing is copied and it runs directly from there. To remove it: sudo bash uninstall.sh
# Can be run again at any time, the settings in .env are kept.
# An installation from before the project was renamed (service "speechtranslator") is taken over.
#
#   sudo bash setup.sh                                  asks for everything it needs
#   sudo bash setup.sh --domain translate.example.com
#   sudo bash setup.sh --local                          local network only, without HTTPS
#
# More options: --dir /path/to/folder   --translator ollama|libretranslate   --model translategemma:12b   --port 8000   --yes
#   --admin-password   set a new password for the admin page
set -euo pipefail
umask 022

SOURCE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
DEFAULT_DIR=/opt/openpew
LIBRETRANSLATE_PORT=5055
LIBRETRANSLATE_VERSION=1.11.0
CADDY_SITE=/etc/caddy/openpew.caddy
DATA_DIR=/var/lib/openpew  # changes from the admin page and statistics, created by systemd

DIR="" DOMAIN="" LOCAL=false TRANSLATOR="" MODEL="" PORT="" YES=false NEW_PASSWORD=false

step() { printf '\n\033[1;35m== %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33mWarning: %s\033[0m\n' "$*"; }
die() { printf '\033[1;31mError: %s\033[0m\n' "$*" >&2; exit 1; }
# A broken third-party package source should not abort the setup
update_packages() { apt-get update -qq || warn "A package source is unavailable (see above), continuing anyway."; }
is_active() { systemctl is-active --quiet "$1"; }
port_in_use() { [ -n "$(ss -ltnH "sport = :$1")" ]; }
get_env() { [ ! -f "$ENV_SOURCE" ] || sed -n "s/^$1=//p" "$ENV_SOURCE" | tail -1 | tr -d ' \r'; }
remember() { grep -qxF "$1" "$STATE" 2>/dev/null || echo "$1" >>"$STATE"; }
as_user() { (cd "$DIR" && runuser -u "$1" -- env HOME="$(getent passwd "$1" | cut -d: -f6)" "${@:2}"); }

while [ $# -gt 0 ]; do
	case "$1" in
		--dir) DIR="${2:-}"; shift 2 ;;
		--domain) DOMAIN="${2:-}"; shift 2 ;;
		--local) LOCAL=true; shift ;;
		--translator) TRANSLATOR="${2:-}"; shift 2 ;;
		--model) MODEL="${2:-}"; shift 2 ;;
		--port) PORT="${2:-}"; shift 2 ;;
		--yes) YES=true; shift ;;
		--admin-password) NEW_PASSWORD=true; shift ;;
		*) die "Unknown option: $1" ;;
	esac
done

# ---------- Requirements ----------

[ "$(id -u)" = 0 ] || die "Please run with sudo: sudo bash setup.sh"
command -v apt-get >/dev/null || die "This script needs Debian or Ubuntu."
command -v systemctl >/dev/null || die "This script needs systemd."
[ -f "$SOURCE/app/main.py" ] || die "The app folder is missing next to setup.sh."

# ---------- Folder ----------

# Where does the service run so far? That folder becomes the suggestion.
OLD_NAME=false  # true while the service from before the renaming is still installed
SERVICE_FILE=/etc/systemd/system/openpew.service
if [ -f /etc/systemd/system/speechtranslator.service ]; then
	OLD_NAME=true
	SERVICE_FILE=/etc/systemd/system/speechtranslator.service
fi
OLD_DIR="$(sed -n 's/^WorkingDirectory=//p' "$SERVICE_FILE" 2>/dev/null || true)"
[ -f "$OLD_DIR/app/freeshow.py" ] || OLD_DIR=""
if [ -z "$DIR" ]; then
	DIR="${OLD_DIR:-$DEFAULT_DIR}"
	[ "$DIR" != /opt/speechtranslator ] || DIR="$DEFAULT_DIR"
	if ! $YES; then
		read -rp "Install to which folder? [$DIR]: " answer
		DIR="${answer:-$DIR}"
	fi
fi
if [[ "$DIR" == "~"* ]]; then DIR="$(getent passwd "${SUDO_USER:-root}" | cut -d: -f6)${DIR:1}"; fi
[[ "$DIR" == /* ]] || DIR="$PWD/$DIR"
DIR="$(realpath -m "$DIR")"
[[ "$DIR" =~ ^/[a-zA-Z0-9._-]+/[a-zA-Z0-9/._-]+$ ]] || die "Unsuitable folder: $DIR (at least two levels, no spaces or special characters)"
if [ -e "$DIR" ] && [ ! -f "$DIR/app/freeshow.py" ]; then
	[ -d "$DIR" ] || die "$DIR is not a folder."
	[ -z "$(ls -A "$DIR")" ] || die "$DIR is not empty. Please choose a new or empty folder, e.g. $DIR/openpew"
fi

STATE="$DIR/.installed"  # remembers for uninstall.sh what was installed
LIBRETRANSLATE_DIR="$DIR/.libretranslate"

# The service runs as the user who owns the folder (or its parent), but never as root
existing="$DIR"
while [ ! -e "$existing" ]; do existing="$(dirname "$existing")"; done
OWNER="$(stat -c %U "$existing")"
RUN_USER="$OWNER"
[ "$OWNER" != root ] || RUN_USER=openpew

# Settings: from the running installation first, then the target folder, then next to setup.sh
ENV_SOURCE="$DIR/.env"
if [ -n "$OLD_DIR" ] && [ "$OLD_DIR" != "$DIR" ] && [ -f "$OLD_DIR/.env" ]; then
	ENV_SOURCE="$OLD_DIR/.env"
elif [ ! -f "$DIR/.env" ] && [ -f "$SOURCE/.env" ]; then
	ENV_SOURCE="$SOURCE/.env"
fi

# When run again, the previous choices apply unless an option says otherwise
PORT="${PORT:-$(get_env PORT)}"
PORT="${PORT:-8000}"
if [ -z "$TRANSLATOR$MODEL" ]; then
	TRANSLATOR="$(get_env TRANSLATOR)"
	[ "$TRANSLATOR" != ollama ] || MODEL="$(get_env OLLAMA_MODEL)"
fi
for site in "$CADDY_SITE" /etc/caddy/speechtranslator.caddy; do
	if [ -z "$DOMAIN" ] && ! $LOCAL && [ -f "$site" ]; then DOMAIN="$(awk 'NR == 1 { print $1 }' "$site")"; fi
done
[[ "$PORT" =~ ^[0-9]+$ ]] || die "Invalid port: $PORT"

# ---------- Choices ----------

if [ -z "$DOMAIN" ] && ! $LOCAL; then
	echo "Which domain should the translation be available at, e.g. translate.example.com?"
	read -rp "Domain (empty = local network only, without HTTPS): " DOMAIN
fi
if [ -n "$DOMAIN" ]; then
	[[ "$DOMAIN" =~ ^([a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?\.)+[a-zA-Z]{2,}$ ]] || die "Invalid domain: $DOMAIN (enter it without https:// and without a path)"
fi

GPU_MEMORY=0
if command -v nvidia-smi >/dev/null; then
	GPU_MEMORY="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | sort -n | tail -1 || true)"
	[[ "$GPU_MEMORY" =~ ^[0-9]+$ ]] || GPU_MEMORY=0
fi
if [ -z "$TRANSLATOR" ]; then
	if [ "$GPU_MEMORY" -ge 4000 ] || [ -n "$MODEL" ]; then TRANSLATOR=ollama; else TRANSLATOR=libretranslate; fi
fi
case "$TRANSLATOR" in
	ollama)
		if [ -z "$MODEL" ]; then
			if [ "$GPU_MEMORY" -ge 10000 ]; then MODEL=translategemma:12b; else MODEL=translategemma:4b; fi
		fi
		[[ "$MODEL" =~ ^[a-zA-Z0-9._:/-]+$ ]] || die "Invalid model name: $MODEL"
		;;
	libretranslate) ;;
	*) die "--translator must be ollama or libretranslate." ;;
esac

command -v ss >/dev/null || { update_packages; apt-get install -y -qq iproute2 >/dev/null; }
is_active openpew || is_active speechtranslator || ! port_in_use "$PORT" ||
	die "Port $PORT is in use, maybe by the old backend. Please stop it or choose another one with --port."

step "This will be set up"
echo "  Program:      $DIR, service openpew on port $PORT, user $RUN_USER"
[ "$ENV_SOURCE" = "$DIR/.env" ] || echo "  Taken over:   settings and key from $ENV_SOURCE"
if [ "$GPU_MEMORY" -gt 0 ]; then echo "  Graphics:     NVIDIA with $GPU_MEMORY MB"; else echo "  Graphics:     no NVIDIA card found"; fi
if [ "$TRANSLATOR" = ollama ]; then echo "  Translation:  Ollama with $MODEL"; else echo "  Translation:  LibreTranslate"; fi
if [ -n "$DOMAIN" ]; then echo "  Access:       https://$DOMAIN via Caddy"; else echo "  Access:       local network only, unencrypted"; fi
if ! $YES; then
	read -rp "Continue? [y/N] " answer
	[[ "$answer" =~ ^[yYjJ] ]] || exit 0
fi

# ---------- Program ----------

step "Installing the program"
update_packages
apt-get install -y -qq python3 python3-venv curl ca-certificates >/dev/null
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || die "Python 3.10 or newer is required, found: $(python3 --version)"

if [ "$RUN_USER" != "$OWNER" ]; then
	id "$RUN_USER" >/dev/null 2>&1 || useradd --system --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin "$RUN_USER"
fi

if [ "$DIR" != "$SOURCE" ]; then
	[ -d "$DIR" ] || install -d -o "$OWNER" "$DIR"
	rm -rf "${DIR:?}/app" "${DIR:?}/static" "${DIR:?}/admin"
	for item in app static admin requirements.txt setup.sh uninstall.sh; do
		cp -R "$SOURCE/$item" "$DIR/"
		chown -R "$OWNER:" "$DIR/$item"
	done
	remember copied
fi
# When moving, also carry over what uninstall.sh needs to know about Ollama and Caddy
if [ -n "$OLD_DIR" ] && [ "$OLD_DIR" != "$DIR" ] && [ -f "$OLD_DIR/.installed" ]; then
	while read -r line; do [ "$line" = copied ] || remember "$line"; done <"$OLD_DIR/.installed"
fi

# Install packages as the owner of the folder, so that all files belong to them
install_packages() {  # environment, then arguments for pip
	# An environment copied from another machine does not work, --clear recreates it
	if ! as_user "$OWNER" "$1/bin/python" -m pip --version >/dev/null 2>&1; then
		as_user "$OWNER" python3 -m venv --clear "$1"
	fi
	as_user "$OWNER" "$1/bin/python" -m pip install -q --disable-pip-version-check "${@:2}"
}
install_packages "$DIR/.venv" -r "$DIR/requirements.txt"

if [ "$ENV_SOURCE" != "$DIR/.env" ]; then
	if [ -f "$DIR/.env" ]; then
		mv "$DIR/.env" "$DIR/.env.old"
		chmod 600 "$DIR/.env.old"
	fi
	install -m 600 "$ENV_SOURCE" "$DIR/.env"
	ENV_SOURCE="$DIR/.env"
elif [ ! -f "$DIR/.env" ]; then
	(cd "$DIR" && PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -c "from app.config import create_env_file; create_env_file()")
fi

set_env() {
	if grep -q "^$1=" "$DIR/.env"; then
		sed -i "s|^$1=.*|$1=$2|" "$DIR/.env"
	else
		printf '%s=%s\n' "$1" "$2" >>"$DIR/.env"
	fi
}

[ -z "$(tail -c 1 "$DIR/.env")" ] || echo >>"$DIR/.env"  # missing newline at the end
set_env PORT "$PORT"
set_env TRANSLATOR "$TRANSLATOR"
if [ -n "$DOMAIN" ]; then
	set_env HOST 127.0.0.1
	set_env REQUIRE_TLS true
else
	set_env HOST 0.0.0.0
	set_env REQUIRE_TLS false
fi

# Languages and statistics from before the renaming. Copied once more when the old service has stopped.
take_over_data() {
	if $OLD_NAME && [ -f /var/lib/speechtranslator/speechtranslator.db ]; then
		install -d -m 700 "$DATA_DIR"
		cp /var/lib/speechtranslator/speechtranslator.db "$DATA_DIR/openpew.db"
		chown -R "$RUN_USER:" "$DATA_DIR"
	fi
}
take_over_data

# ---------- Admin password ----------

as_program() { (cd "$DIR" && STATE_DIRECTORY="$DATA_DIR" PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m app "$@"); }

GENERATED_PASSWORD=""
if $NEW_PASSWORD || [ -z "$(get_env ADMIN_PASSWORD_HASH)" ]; then
	step "Password for the admin page"
	password_hash=""
	while [ -z "$password_hash" ]; do
		password="" repeated=""
		if ! $YES; then
			read -rsp "New password, at least 10 characters (empty = generate one): " password; echo
		fi
		if [ -z "$password" ]; then
			GENERATED_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(12))')"
			password="$GENERATED_PASSWORD"
		else
			read -rsp "Repeat the password: " repeated; echo
			if [ "$password" != "$repeated" ]; then warn "The passwords do not match."; continue; fi
		fi
		# printf is built into bash, so the password does not show up in the process list
		password_hash="$(printf '%s' "$password" | as_program --hash-password)" || password_hash=""
	done
	set_env ADMIN_PASSWORD_HASH "$password_hash"
	unset password repeated
fi

# ---------- Translator ----------

if [ "$TRANSLATOR" = ollama ]; then
	step "Installing Ollama and $MODEL (download of several GB)"
	if ! command -v ollama >/dev/null; then
		remember ollama
		installer="$(mktemp)"
		curl -fsSL https://ollama.com/install.sh -o "$installer"
		sh "$installer"
		rm -f "${installer:?}"
	fi
	is_active ollama || systemctl enable --now ollama
	for _ in $(seq 30); do ollama list >/dev/null 2>&1 && break; sleep 1; done
	grep -qxF "$MODEL" <<<"$(ollama list | awk '{ print $1 }')" || remember "model $MODEL"
	ollama pull "$MODEL"
	set_env OLLAMA_MODEL "$MODEL"
else
	step "Installing LibreTranslate (download of about 1 GB)"
	is_active libretranslate || ! port_in_use "$LIBRETRANSLATE_PORT" || die "Port $LIBRETRANSLATE_PORT is already in use."
	[ -d "$LIBRETRANSLATE_DIR" ] || install -d -o "$OWNER" "$LIBRETRANSLATE_DIR"
	install_packages "$LIBRETRANSLATE_DIR/venv" "libretranslate==$LIBRETRANSLATE_VERSION"

	# Reuse language models already downloaded by an earlier installation
	if [ ! -d "$LIBRETRANSLATE_DIR/data" ]; then
		systemctl stop libretranslate 2>/dev/null || true
		if [ -d /var/lib/libretranslate ]; then
			mv /var/lib/libretranslate "$LIBRETRANSLATE_DIR/data"
		elif [ -n "$OLD_DIR" ] && [ "$OLD_DIR" != "$DIR" ] && [ -d "$OLD_DIR/.libretranslate/data" ]; then
			cp -R "$OLD_DIR/.libretranslate/data" "$LIBRETRANSLATE_DIR/data"
		else
			mkdir "$LIBRETRANSLATE_DIR/data"
		fi
	fi
	chown -R "$RUN_USER:" "$LIBRETRANSLATE_DIR/data"

	# English is always included because most languages are translated via English
	source_language="$(get_env SOURCE_LANGUAGE)"
	target_languages="$(as_program --list-languages)"  # includes changes from the admin page
	languages="${source_language:-de},${target_languages:-en,ro},en"
	languages="$(tr ',' '\n' <<<"$languages" | sed '/^$/d' | sort -u | paste -sd,)"

	# In home directories, ProtectHome already hides the .env from LibreTranslate
	hide_env="InaccessiblePaths=-$DIR/.env"
	[[ ! "$DIR" =~ ^/(home|root)/ ]] || hide_env=""

	cat >/etc/systemd/system/libretranslate.service <<UNIT
[Unit]
Description=LibreTranslate (local access only)
Wants=network-online.target
After=network-online.target

[Service]
User=$RUN_USER
WorkingDirectory=$LIBRETRANSLATE_DIR/data
Environment=HOME=$LIBRETRANSLATE_DIR/data
ExecStart=$LIBRETRANSLATE_DIR/venv/bin/libretranslate --host 127.0.0.1 --port $LIBRETRANSLATE_PORT --load-only $languages --threads $(nproc) --disable-web-ui --disable-files-translation
Restart=always
RestartSec=5
NoNewPrivileges=true
ProtectSystem=strict
PrivateTmp=true
# Hide home directories, only its own folder stays visible
ProtectHome=tmpfs
BindReadOnlyPaths=$LIBRETRANSLATE_DIR
BindPaths=$LIBRETRANSLATE_DIR/data
$hide_env

[Install]
WantedBy=multi-user.target
UNIT
	set_env LIBRETRANSLATE_URL "http://127.0.0.1:$LIBRETRANSLATE_PORT"
	systemctl daemon-reload
	systemctl enable -q libretranslate
	systemctl restart libretranslate

	echo "Downloading language models, this can take a few minutes ..."
	ready=false
	for _ in $(seq 180); do
		if curl -fs --noproxy '*' "http://127.0.0.1:$LIBRETRANSLATE_PORT/languages" >/dev/null 2>&1; then ready=true; break; fi
		sleep 5
	done
	$ready || die "LibreTranslate does not start. View the logs: journalctl -u libretranslate -n 50"
fi

# ---------- Service ----------

step "Starting the service"
chown "$RUN_USER:" "$DIR/.env"
chmod 600 "$DIR/.env"
cat >/etc/systemd/system/openpew.service <<UNIT
[Unit]
Description=OpenPew
Wants=network-online.target
After=network-online.target ollama.service libretranslate.service

[Service]
User=$RUN_USER
WorkingDirectory=$DIR
StateDirectory=openpew
StateDirectoryMode=0700
ExecStart=$DIR/.venv/bin/python -m app
Environment=PYTHONUNBUFFERED=1
Environment=PYTHONDONTWRITEBYTECODE=1
Restart=always
RestartSec=3
NoNewPrivileges=true
CapabilityBoundingSet=
ProtectSystem=strict
PrivateTmp=true
PrivateDevices=true
# Hide home directories, only this folder stays visible
ProtectHome=tmpfs
BindReadOnlyPaths=$DIR
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable -q openpew
if $OLD_NAME; then
	systemctl disable -q --now speechtranslator || true
	take_over_data
fi
systemctl restart openpew

ready=false
for _ in $(seq 20); do
	if curl -fs --noproxy '*' "http://127.0.0.1:$PORT/api/languages" >/dev/null 2>&1; then ready=true; break; fi
	sleep 1
done
if ! $ready; then
	if $OLD_NAME; then
		systemctl disable -q --now openpew || true
		systemctl enable -q --now speechtranslator || true
		warn "The previous installation is running again."
	fi
	die "The service does not start. View the logs: journalctl -u openpew -n 50"
fi

# After a move, remove the old installation now that the new one is running
if [ -n "$OLD_DIR" ] && [ "$OLD_DIR" != "$DIR" ]; then
	echo "Removing the old installation in $OLD_DIR"
	copied=false
	if [ "$OLD_DIR" = /opt/speechtranslator ] || grep -qxF copied "$OLD_DIR/.installed" 2>/dev/null; then copied=true; fi
	rm -rf "${OLD_DIR:?}/.venv" "${OLD_DIR:?}/.libretranslate"
	rm -f "${OLD_DIR:?}/.env" "${OLD_DIR:?}/.env.old" "${OLD_DIR:?}/.installed"
	# If the folder was only a copy, delete the code as well. Your own files in it are kept.
	if $copied && [ "$OLD_DIR" != "$SOURCE" ]; then
		rm -rf "${OLD_DIR:?}/app" "${OLD_DIR:?}/static" "${OLD_DIR:?}/admin"
		rm -f "${OLD_DIR:?}/requirements.txt" "${OLD_DIR:?}/setup.sh" "${OLD_DIR:?}/uninstall.sh" "${OLD_DIR:?}/README.md"
		rmdir --ignore-fail-on-non-empty "$OLD_DIR"
	fi
fi
if $OLD_NAME; then
	rm -f /etc/systemd/system/speechtranslator.service
	rm -rf /var/lib/speechtranslator
	systemctl daemon-reload
fi
for user in speechtranslator openpew; do
	if [ "$user" != "$RUN_USER" ] && id "$user" >/dev/null 2>&1; then userdel "$user" || true; fi
done
if [ -d /opt/libretranslate ]; then
	if [ "$TRANSLATOR" = ollama ]; then
		systemctl disable -q --now libretranslate 2>/dev/null || true
		rm -f /etc/systemd/system/libretranslate.service
		systemctl daemon-reload
	fi
	rm -rf /opt/libretranslate /var/lib/libretranslate
	userdel libretranslate 2>/dev/null || true
fi

# ---------- HTTPS ----------

setup_caddy() {
	local other site="$CADDY_SITE" caddyfile=/etc/caddy/Caddyfile
	other="$(ss -ltnpH '( sport = :80 or sport = :443 )' | grep -v '"caddy"' || true)"
	if [ -n "$other" ]; then
		warn "Another web server is already running on port 80 or 443, leaving it unchanged."
		echo "Set up a reverse proxy there for $DOMAIN to http://127.0.0.1:$PORT,"
		echo "with WebSockets and the X-Forwarded-Proto header (see the nginx example in the README)."
		return
	fi
	if ! command -v caddy >/dev/null; then
		if ! apt-get install -y -qq caddy >/dev/null; then
			warn "Caddy is not in this system's package sources. Instructions: https://caddyserver.com/docs/install"
			echo "Then run setup.sh again."
			return
		fi
		remember caddy
	fi

	mkdir -p /etc/caddy
	touch "$caddyfile"
	cp "$caddyfile" "$caddyfile.before-openpew"
	sed -i '\|^import /etc/caddy/speechtranslator.caddy$|d' "$caddyfile"  # from before the renaming
	printf '%s {\n\treverse_proxy 127.0.0.1:%s\n}\n' "$DOMAIN" "$PORT" >"$site"
	grep -qxF "import $site" "$caddyfile" || printf '\nimport %s\n' "$site" >>"$caddyfile"
	if ! caddy validate --config "$caddyfile" --adapter caddyfile >/dev/null 2>&1; then
		cp "$caddyfile.before-openpew" "$caddyfile"
		rm -f "${site:?}"
		warn "Caddy rejected the change, $DOMAIN is probably already configured there. The old file has been restored."
		return
	fi
	rm -f /etc/caddy/speechtranslator.caddy /etc/caddy/Caddyfile.before-speechtranslator
	if ! systemctl enable -q --now caddy || ! systemctl reload caddy; then
		warn "Caddy does not start, the site is not reachable over HTTPS yet. View the logs: journalctl -u caddy -n 50"
		return
	fi
	HTTPS_READY=true
}

HTTPS_READY=false
if [ -n "$DOMAIN" ]; then
	step "Setting up HTTPS with Caddy"
	setup_caddy
fi

# ---------- Test ----------

step "Testing the translation"
TRANSLATION_OK=true
as_user "$RUN_USER" env STATE_DIRECTORY="$DATA_DIR" PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m app --test "Am 3. Oktober feiern wir um 10 Uhr Gottesdienst." || TRANSLATION_OK=false

step "Done"
$TRANSLATION_OK || warn "The translation did not work, see the messages above."
if [ -n "$DOMAIN" ]; then ADDRESS="https://$DOMAIN"; else ADDRESS="http://$(hostname -I | awk '{print $1}'):$PORT"; fi
echo "Website and address for FreeShow:  $ADDRESS"
echo "Admin page:                        $ADDRESS/admin"
if [ -n "$GENERATED_PASSWORD" ]; then echo "Admin password (shown only once):  $GENERATED_PASSWORD"; fi
echo "Show the key for FreeShow:         sudo grep FREESHOW_KEY $DIR/.env"
echo "Change settings:                   sudo nano $DIR/.env, then sudo systemctl restart openpew"
if [ "$DIR" = "$SOURCE" ]; then
	echo "After changing the code:           sudo systemctl restart openpew"
else
	echo "After changing the code:           sudo bash setup.sh"
fi
echo "View the logs:                     journalctl -u openpew -f"
if [ "$TRANSLATOR" = libretranslate ]; then
	echo "After adding languages on the admin page, run setup.sh again so their language models get downloaded."
fi
if $HTTPS_READY; then
	echo "For HTTPS to work, $DOMAIN must point to this server, and ports 80 and 443 must be open."
fi
if command -v ufw >/dev/null && grep -q "Status: active" <<<"$(ufw status 2>/dev/null)"; then
	if [ -n "$DOMAIN" ]; then ports="80,443/tcp"; else ports="$PORT/tcp"; fi
	echo "The firewall is on. If needed, allow access with: sudo ufw allow $ports"
fi
