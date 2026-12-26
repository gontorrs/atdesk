<div align="center">

<img src="images/icon.svg" width="180" alt="An old computer in pixel art, with a clock on its screen">

# atdesk

How long you are really at the computer, and in which apps and sites.

<img src="images/pixel.png" width="800" alt="A week in atdesk, in the pixel style">

</div>

The machine being on is not you being there. A long build, a download or an AI agent working
overnight are not your hours, so `atdesk` leaves them out: it only counts while someone is
using the keyboard or the mouse.

- By day, week and month, with the hours you use it most.
- The most used apps and sites, in order, under every chart.
- With the colours of your theme, in English or Spanish as your system.
- Everything stays on your computer.

## Install

Python 3.9 or later and Hyprland, nothing else. [Other desktops](#where-it-works) are on the way.

```sh
git clone https://github.com/gontorrs/atdesk
cd atdesk
./install.sh
```

It is only for your user, without `sudo`, and it runs from that folder, so keep it. It starts
recording at once and every time you log in. `usage` is the same command, unless you already
have a program with that name.

To update, `git pull` and `./install.sh` again. To remove it, `./install.sh --uninstall`: your
hours stay in `~/.local/share/atdesk` until you delete them.

## Use

```
atdesk                  this week
atdesk day|week|month   start in that view
atdesk --settings       change the settings below
atdesk --help           all of this, short
```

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

`atdesk --settings`

<img src="images/settings.png" width="640" alt="The settings screen">

| | |
|---|---|
| Day starts at | 0:00 to 6:00. 5:00 at first, so a late night counts on its own day |
| Clock | 24 hours, AM / PM |
| Date format | 26 Dec 2026, Dec 26, 2026, 26/12/2026, 12/26/2026, 2026-12-26 |
| Style | smooth or pixel |
| Apps and sites that count | what you switch off is left out of the totals and the lists. It is still recorded, so switching it on again brings its time back. `/` searches |

### Colours and style

<img src="images/smooth.png" width="800" alt="A day in atdesk, in the smooth style and with a light theme">

The style changes the shapes, never the colours: atdesk asks your terminal for the ones it is
using, so it matches your theme and follows it when you change it. If the terminal does not
answer, it uses its basic palette.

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

- `atdesk.py`: the screen. `watch.py`: the recorder, which `atdesk.service` keeps running.
- `install.sh`: installs, updates and removes.
- `test_atdesk.py`: the tests, `python3 test_atdesk.py`.
- `images`: for this page. The hours in the screenshots are made up.
