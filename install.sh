#!/bin/sh
# Installs atdesk from this folder, for this user only. Run it again to update.
#   ./install.sh               install
#   ./install.sh --uninstall   remove it, keeping your hours
set -eu

here=$(cd "$(dirname "$0")" && pwd)
bin="$HOME/.local/bin"
unit="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/atdesk.service"
data="${XDG_DATA_HOME:-$HOME/.local/share}/atdesk"
fail() { echo "atdesk: $*" >&2; exit 1; }
ours() { case $(readlink "$1" 2>/dev/null) in */atdesk.py) true ;; *) false ;; esac; }

[ "$(id -u)" != 0 ] || fail "run it as your user, without sudo"
command -v systemctl >/dev/null || fail "it needs systemd to start with your session"

if [ "${1:-}" = --uninstall ]; then
    systemctl --user disable --now atdesk.service 2>/dev/null || true
    for name in atdesk usage; do
        if ours "$bin/$name"; then rm "$bin/$name"; fi
    done
    rm -f "$unit"
    systemctl --user daemon-reload
    echo "Removed. Your hours are still in $data"
    exit
fi
[ $# = 0 ] || fail "unknown option: $1"

python3 -c 'import sys, sqlite3; sys.exit(sys.version_info < (3, 9))' 2>/dev/null || fail "it needs Python 3.9 or later, with sqlite3"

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
systemctl --user daemon-reload
systemctl --user enable atdesk.service 2>/dev/null
systemctl --user restart atdesk.service || true

sleep 2
if ! systemctl --user -q is-active atdesk.service; then
    echo "Installed, but the recorder could not start:" >&2
    journalctl --user -u atdesk.service -n 3 -o cat --no-pager >&2 || true
    exit 1
fi
systemctl --user -q is-active graphical-session.target ||
    echo "Careful: this desktop does not tell systemd when the session starts, so start it at login with: systemctl --user start atdesk"
case ":$PATH:" in
    *":$bin:"*) ;;
    *) echo "Careful: $bin is not in your PATH, so add it or open it as $bin/atdesk" ;;
esac
echo "Recording. Give it a few minutes and run: $names"
