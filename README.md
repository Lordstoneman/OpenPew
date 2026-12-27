# OpenPew

Live translation for church services. OpenPew receives the live transcript from [FreeShow](https://freeshow.app), translates it
on your own server and shows it on a website, so everyone can read along on their phone in their own language.

    FreeShow (your PC) ── wss, key ──►  Server  ── wss ──►  viewers' phones
                                          └── Ollama or LibreTranslate (on the same server)

## Setting up the server

On a server with Debian 12, Ubuntu 22.04 or newer, copy the `server` folder there and run this inside it:

    sudo bash setup.sh

The script asks for the domain, shows what it is going to do and then sets everything up:

- the program as a service that also comes back after a server restart
- the admin page with a password of your choice
- the translator: TranslateGemma via Ollama with an NVIDIA graphics card of 4 GB or more, otherwise LibreTranslate
- HTTPS via [Caddy](https://caddyserver.com), if you enter a domain

An installation from before the project was renamed (service `speechtranslator`) is taken over with its settings, passwords,
languages and statistics.

For HTTPS, the domain must point to the server, and ports 80 and 443 must be open.

### Which folder?

The script asks for it and suggests `/opt/openpew`. Use `--dir` to set it directly:

| | `/opt/openpew` or another folder | the `server` folder itself (`--dir .`) |
|---|---|---|
| Program | is copied there, `server` can be deleted afterwards | runs directly from `server`, do not delete it |
| After changing the code | `sudo bash setup.sh` | `sudo systemctl restart openpew` |

The `.env` that counts is always the one in the chosen folder. The next time you run the script, it suggests the current folder.
If you choose a different one, the installation moves there with its settings and key, and the old one is removed.
The service runs as the user who owns the folder. In `/opt`, it runs as a separate user called `openpew`.

| Option | Meaning |
|---|---|
| `--dir /path` | installation folder |
| `--domain translate.example.com` | set the domain without being asked |
| `--local` | local network only, without HTTPS |
| `--translator ollama` / `libretranslate` | choose the translator yourself |
| `--model translategemma:12b` | use a different Ollama model |
| `--port 8001` | use a different port |
| `--admin-password` | set a new password for the admin page |
| `--yes` | do not ask for confirmation, generates the admin password if there is none yet |

### Admin page

It is at `/admin`, for example `https://translate.example.com/admin`. There you can:

- add and remove languages and change their order, without restarting anything
- turn the translation off and on by hand. While it is off, text from FreeShow is ignored
- clear the text on all pages, for example after a sound check
- see who is watching right now and statistics about past events

With Ollama, new languages work right away. LibreTranslate needs a language model for each one: run `sudo bash setup.sh`
once after adding it. Until then the language is marked on the admin page and hidden from viewers.

The statistics count open pages per minute and language. They contain no names, IP addresses or identifiers, so they show how
many people were watching at the same time, but not how many different people there were. Data is deleted after 400 days.

Forgot the password? Set a new one with `sudo bash setup.sh --admin-password`. This also ends all sessions.

Languages and statistics are stored in `/var/lib/openpew`, the only folder the service may write to.

### Settings

They are in `.env` in the chosen folder, normally `/opt/openpew/.env`. After a change, run
`sudo systemctl restart openpew`. `LANGUAGES` only applies until you change the languages on the admin page.

To try out the translation and measure how long it takes:

    cd /opt/openpew && sudo -u openpew .venv/bin/python -m app --test "Guten Morgen!"

### Many languages

Only languages whose page someone has open get translated, so you can offer many.

- When the first viewer of a language joins, the last 8 sentences are caught up on. Older ones do not appear there.
- When the last one leaves, translation continues for 2 minutes in case they are only reloading or have locked their phone.
- If the page is hidden for more than 30 seconds, it disconnects and reconnects when the viewer returns.
  With read-aloud turned on, it stays connected.
- If a language is too slow, sentences are skipped instead of falling further and further behind. The logs mention this.

What matters for speed is how many languages are open at the same time.

### Stopping and removing

Stop only, it runs again after the machine restarts:

    sudo systemctl stop openpew libretranslate ollama

Turn off permanently without deleting anything (to turn it back on, use `enable` instead of `disable`):

    sudo systemctl disable --now openpew libretranslate ollama

Usually only one of the two translators is installed, so a message about the other one (`not loaded` or `does not exist`)
is normal. Leave out `ollama` if you still need it for something else.

Remove completely, including settings and key:

    sudo bash uninstall.sh

The script first shows what it will delete and asks about Ollama and Caddy separately, because other programs may use them.
With `--all` it removes both without asking, including all Ollama models.

### Your own web server instead of Caddy

If another web server is already running on port 80 or 443, the script leaves it unchanged. Example for nginx:

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 1h;
    }

If the proxy runs on a different machine, add its IP address to `.env` as `TRUSTED_PROXIES=…`.

### Without installation, for development

    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/python -m app

Ollama or LibreTranslate must already be running.

## PC with FreeShow

Copy the `freeshow_addon` folder to the PC. In FreeShow's AI settings, turn on AI, download the transcription model and select
the microphone. Then connect FreeShow to the server:

### Windows

Close FreeShow completely and from now on start it with `FreeShow mit Uebersetzung.bat` in `freeshow_addon/windows`.
The first time, it asks for the server address and the `FREESHOW_KEY`.

To start it from the taskbar, double-click `Create Shortcut.bat` once. This builds a small program called
`FreeShow mit Uebersetzung.exe`, which runs `start.ps1`, and puts shortcuts to it on the desktop and in the start menu.
To pin it (or drop it) on the taskbar, start it and right-click its icon in the taskbar while the small window is open. Run it again if you move the folder.

The window sets up the connection and then closes. If FreeShow does not reconnect after a crash, run the .bat again.
If `FreeShow.exe` is not found, enter its path in `config.json` under `freeshow_path` (write `\` as `\\`).

### macOS and Linux

Close FreeShow completely and from now on start it in a terminal with:

    bash freeshow_addon/mac-linux/start.sh

The first time, it asks for the server address and the `FREESHOW_KEY`. Nothing else has to be installed, but FreeShow must be
up to date. If FreeShow is not found, for example because the AppImage is in an unusual folder, pass its path once:
`bash start.sh /path/to/FreeShow.AppImage`

To start it with a click, run `bash create-shortcut.sh` once. On macOS this creates the app `FreeShow mit Übersetzung` in the
`Applications` folder of your home folder, which you can drag to the Dock. On Linux it creates an entry in the application menu.
Run it again if you move the folder.

## Security

- **Login:** The server sends FreeShow a random number, and FreeShow replies with its HMAC. The key is never sent over the network.
- **Encryption:** With `REQUIRE_TLS=true`, FreeShow is rejected without HTTPS. `--local` turns this off: the key is still
  never sent, but someone on the same network could read or change the text.
- **Key:** On the server it is stored in `.env` (readable only by its owner), on a Windows PC it is stored encrypted,
  on macOS and Linux in `config.json`, readable only by the user.
  To change it, edit the value in `.env`, restart the server and delete `config.json` on the PC.
- **Admin page:** The password is only stored as a scrypt hash. After 5 wrong attempts an address is blocked for 15 minutes.
  The session cookie cannot be read by scripts, is not sent by other websites and expires after 12 hours. With `REQUIRE_TLS=true`
  the page only works over HTTPS. With `--local`, someone on the same network could intercept the password.
- **Website:** Viewers can only receive. Text is never executed as HTML, and the browser blocks third-party scripts.
- **Public:** Anyone who knows the address can view the translation. The text is translated on the server itself.
- **FreeShow PC:** FreeShow runs with an open debugging port. Other programs on the same PC can control it that way,
  but it is not reachable from the network.

## Structure

| File | Purpose |
|---|---|
| `server/app/main.py` | website and viewer connections |
| `server/app/freeshow.py` | login and receiving from FreeShow |
| `server/app/sentences.py` | joins word fragments into sentences |
| `server/app/translation.py` | translation |
| `server/app/hub.py` | history (last 200 sentences), on-demand translation and distribution to viewers |
| `server/app/languages.py` | known languages and which ones viewers can choose |
| `server/app/admin.py`, `server/app/auth.py` | admin page, password and sessions |
| `server/app/store.py` | languages chosen on the admin page and statistics (SQLite) |
| `server/app/config.py` | settings from `.env` |
| `server/static/`, `server/admin/` | website and admin page |
| `freeshow_addon/windows/` | connects FreeShow on Windows to the server |
| `freeshow_addon/windows/freeshow_hook.js` | runs inside FreeShow and sends the transcript, used on all systems |
| `freeshow_addon/mac-linux/` | connects FreeShow on macOS and Linux to the server |

Tests, in the `server` folder: `.venv/bin/pip install pytest && .venv/bin/python -m pytest`

The texts on the website (`server/static/`) and the admin page (`server/admin/`) are not in English on purpose.
