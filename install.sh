#!/bin/sh
# Installs atdesk from this folder, for this user only. Run it again to update.
#   ./install.sh               install
#   ./install.sh --uninstall   remove it, keeping your hours
set -eu

here=$(cd "$(dirname "$0")" && pwd)
bin="$HOME/.local/bin"
unit="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/atdesk.service"
data="${XDG_DATA_HOME:-$HOME/.local/share}/atdesk"
login="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/atdesk.desktop"
extension=atdesk@gontorrs.github.com
extensions="${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions"
case ${XDG_CURRENT_DESKTOP:-} in *GNOME*) gnome=yes ;; *) gnome= ;; esac
fail() { echo "atdesk: $*" >&2; exit 1; }
ours() { case $(readlink "$1" 2>/dev/null) in */atdesk.py) true ;; *) false ;; esac; }

[ "$(id -u)" != 0 ] || fail "run it as your user, without sudo"
command -v systemctl >/dev/null || fail "it needs systemd to start with your session"

if [ "${1:-}" = --uninstall ]; then
    systemctl --user disable --now atdesk.service 2>/dev/null || true
    for name in atdesk usage; do
        if ours "$bin/$name"; then rm "$bin/$name"; fi
    done
    rm -f "$unit" "$login"
    if [ -L "$extensions/$extension" ]; then
        gnome-extensions disable "$extension" 2>/dev/null || true
        rm "$extensions/$extension"
    fi
    systemctl --user daemon-reload
    echo "Removed. Your hours are still in $data"
    exit
fi
[ $# = 0 ] || fail "unknown option: $1"

python3 -c 'import sys, sqlite3; sys.exit(sys.version_info < (3, 9))' 2>/dev/null || fail "it needs Python 3.9 or later, with sqlite3"
if [ "$gnome" ]; then
    version=$(gnome-shell --version 2>/dev/null | grep -oE '[0-9]+' | head -n 1)
    [ "${version:-0}" -ge 46 ] || fail "on GNOME it needs version 46 or later (Ubuntu 24.04, Debian 13)"
fi

mkdir -p "$bin" "$(dirname "$unit")"
if [ -e "$bin/atdesk" ] && ! ours "$bin/atdesk"; then fail "$bin/atdesk already exists and is something else"; fi
ln -sf "$here/atdesk.py" "$bin/atdesk"
# the short name, only if no other program has it
if ours "$bin/usage" || { ! command -v usage >/dev/null && [ ! -e "$bin/usage" ]; }; then
    ln -sf "$here/atdesk.py" "$bin/usage"
    names="atdesk (or usage)"
else
    names="atdesk"
fi
cp "$here/atdesk.service" "$unit"
if [ "$gnome" ]; then
    # GNOME only tells its extensions which window is in front
    mkdir -p "$extensions"
    ln -sfn "$here/gnome" "$extensions/$extension"
    # it does not know the new one until the next login, so gnome-extensions enable would fail
    python3 - "$extension" <<'PY'
import ast, subprocess, sys
key = ['org.gnome.shell', 'enabled-extensions']
now = subprocess.run(['gsettings', 'get', *key], capture_output=True, text=True, check=True).stdout.strip()
names = ast.literal_eval(now.removeprefix('@as '))
if sys.argv[1] not in names:
    subprocess.run(['gsettings', 'set', *key, str(names + [sys.argv[1]])], check=True)
PY
fi
systemctl --user daemon-reload
screen="WAYLAND_DISPLAY DISPLAY XAUTHORITY XDG_CURRENT_DESKTOP"
if ! systemctl --user show-environment | grep -qE '^(WAYLAND_)?DISPLAY='; then
    # shellcheck disable=SC2086 # a list
    systemctl --user import-environment $screen 2>/dev/null || true      # some desktops, like Wayfire, leave it to you
fi
systemctl --user enable atdesk.service 2>/dev/null
systemctl --user restart atdesk.service || true

sleep 2
if ! systemctl --user -q is-active atdesk.service; then
    echo "Installed, but the recorder could not start:" >&2
    journalctl --user -u atdesk.service -n 3 -o cat --no-pager >&2 || true
    exit 1
fi
if ! systemctl --user -q is-active graphical-session.target; then
    # this desktop does not tell systemd when the session starts, but most of them open what is in this folder
    mkdir -p "$(dirname "$login")"
    cat > "$login" <<'EOF'
[Desktop Entry]
Type=Application
Name=atdesk
Exec=systemctl --user start atdesk.service
NoDisplay=true
EOF
    case ${XDG_CURRENT_DESKTOP:-} in
        *XFCE* | *MATE* | *Cinnamon* | *LXQt*) ;;
        *) echo "Careful: if it does not start at login, add this to what your desktop runs at the start:"
           echo "  systemctl --user import-environment $screen && systemctl --user start atdesk" ;;
    esac
fi
case ":$PATH:" in
    *":$bin:"*) ;;
    *) if grep -qs '\.local/bin' "$HOME/.profile"; then     # Ubuntu and Debian add it at login, once it exists
           echo "The command will be there the next time you log in. Until then: $bin/atdesk"
       else
           echo "Careful: $bin is not in your PATH, so add it or open it as $bin/atdesk"
       fi ;;
esac
if [ "$gnome" ] && ! gnome-extensions info "$extension" 2>/dev/null | grep -qE 'State: (ACTIVE|ENABLED)'; then
    echo "Almost there: log out and in again, so that GNOME loads the extension. Then it records."
    echo "After a few minutes, run: $names"
else
    echo "Recording. Give it a few minutes and run: $names"
fi
