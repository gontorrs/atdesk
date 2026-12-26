# atdesk

How long you are really at the computer, by day, week and month, and in which apps and
sites. In your terminal, with the colours of your theme and in your system's language
(English or Spanish).

Time with the machine on but nobody there does not count: a long build, a download or an
AI agent working overnight are not your hours.

    atdesk                  this week
    atdesk day|week|month   start in that view
    atdesk --settings       change the settings below
    atdesk --help           all of this, short

`usage` is the same command, with the same options.

The most used apps and sites, in order, are under the charts of every view.

| Key | |
|---|---|
| `←` `→` or `h` `l` | previous / next |
| `↑` `↓` or `j` `k` | choose a browser or a site in the lists |
| `enter` | open it: a browser shows its sites, a site goes to your default browser |
| `d` `w` `m` | day, week, month |
| `t` | today |
| `a` | only apps and sites |
| `b` | open every browser |
| `/` | search apps and sites |
| `q` | quit |

The mouse opens the same things with a click. To select text, hold Shift.

## Settings

| | |
|---|---|
| Day starts at | 0:00 to 6:00. 5:00 at first, so a late night counts on its own day |
| Clock | 24 hours, AM / PM |
| Date format | 26 Dec 2026, Dec 26, 2026, 26/12/2026, 12/26/2026, 2026-12-26 |
| Apps and sites that count | what you switch off is left out of the totals and the lists. It is still recorded, so switching it on again brings its time back. `/` searches |

## Pauses are real pauses

Five minutes without touching the keyboard or the mouse is a pause, and it is taken off
from your last input. So is the time the screen is locked or the computer suspended.

Pauses are asked for directly to the compositor (`ext-idle-notify-v1`). This matters if you
use a "caffeine" mode or anything that keeps the screen awake with `systemd-inhibit`:
trackers that rely on hypridle's `on-timeout` command, such as
[hyprhours](https://github.com/aliabuzarov/hyprhours) (as of December 2026), never hear
about the pause, because hypridle skips the command while something inhibits it. On the
machine `atdesk` was written on, hypridle had skipped 1065 of 1081.

A video playing in front of you is not a pause, if the player tells the compositor.

## Sites

The browser only gives the title of the tab, so the site is looked up in the browser's own
history. A title that is not there counts as "Other".

In a private window only the browser is recorded, never the page. Chromium and Brave give
those windows the same title as the others, so the title is not trusted: a window gives
sites only after a page opened in it reaches the history at that very moment, which private
windows never do. The price is that a browser that has just been opened counts as "Other"
until you open the first page in it.

| Browser | |
|---|---|
| Brave, Chromium, Firefox, Zen | tested with the real browser |
| Chrome, Opera | tested with a history in their format |
| Vivaldi, Edge, LibreWolf | same formats, not tested |
| Browsers from Flatpak or Snap | not yet |
| DuckDuckGo | has no Linux browser |

Installed web apps (WhatsApp, ChatGPT...) are recognised by their window.

## Privacy

Everything stays in `~/.local/share/atdesk/atdesk.db`, readable only by you. It holds times,
app names and site domains. Titles and full addresses are never stored, and nothing is
sent anywhere.

## Where it works

Python 3.9 or later, nothing else to install.

| Desktop | Time | Apps and sites |
|---|---|---|
| Hyprland | yes | yes |
| Other Wayland desktops with `ext-idle-notify-v1` | should, not tested | not yet |
| GNOME (Ubuntu, Debian), X11 | not yet | not yet |

## Files

- `atdesk.py`: the screen. `watch.py`: the recorder. `test_atdesk.py`: `python3 test_atdesk.py`.
- `atdesk.service`: goes in `~/.config/systemd/user/`, then
  `systemctl --user enable --now atdesk`. It expects the command at `~/.local/bin/atdesk`.
