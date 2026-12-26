<div align="center">

<img src="images/icon.svg" width="180" alt="An old computer in pixel art, with a clock on its screen">

# atdesk

How long you are really at the computer, and in which apps and sites.

<img src="images/week.png" width="800" alt="A week in atdesk">

</div>

The machine being on is not you being there. A long build, a download or an AI agent working
overnight are not your hours, so `atdesk` leaves them out: it only counts while someone is
using the keyboard or the mouse.

- By day, week and month, with the hours you use it most.
- The most used apps and sites, in order, under every chart.
- With the colours of your theme or its own, in English or Spanish as your system.
- Everything stays on your computer.

## Install

Python 3.9 or later, on Hyprland, GNOME, KDE, XFCE and others. [Where it works](#where-it-works).

```sh
git clone https://github.com/gontorrs/atdesk
cd atdesk
./install.sh
```

It is only for your user, without `sudo`, and it runs from that folder, so keep it. It starts
recording at once and every time you log in. `usage` is the same command, unless you already
have a program with that name.

On GNOME it also adds a small extension, because GNOME only tells its extensions which window
is in front. Log out and in once so that it loads.

Sway, labwc and Wayfire only start what you tell them, so there the installer gives you a line to add
to what yours runs at the start: after `exec` in Sway's `config`, in labwc's `autostart`, or in
`[autostart]` in `wayfire.ini`.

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
| `←` `→` or `h` `l` | Previous / next |
| `↑` `↓` or `j` `k` | Choose a browser or a site in the lists |
| `enter` | Open it: a browser shows its sites, a site goes to your default browser |
| `d` `w` `m` | Day, week, month |
| `t` | Today |
| `a` | Only apps and sites |
| `b` | Open every browser |
| `/` | Search apps and sites |
| `q` | Quit |

The mouse opens the same things with a click. To select text, hold Shift.

## Settings

`atdesk --settings`

<img src="images/settings.png" width="640" alt="The settings screen">

| | |
|---|---|
| Day starts at | 0:00 to 6:00. 5:00 at first, so a late night counts on its own day |
| Clock | 24 hours, AM / PM |
| Date format | 26 Dec 2026, Dec 26, 2026, 26/12/2026, 12/26/2026, 2026-12-26 |
| Style | Smooth or pixel |
| Colours | The ones of your theme, or the ones of the logo |
| Big title | Off or on: `atdesk` and `Settings` in big pixel letters |
| Apps and sites that count | What you switch off is left out of the totals and the lists. It is still recorded, so switching it on again brings its time back. `/` searches |

### Colours and style

<img src="images/day.png" width="800" alt="A day in atdesk">

The style changes only the shapes: in pixel, as in these pictures, the bars, the charts and the
switches are little squares, and in smooth they are plain bars and circles. The words and their
place are the same.

With `Colours` in `Theme`, as it comes, atdesk asks your terminal for the colours it is using, so it
matches your theme and follows it when you change it. If the terminal does not answer, it uses
its basic palette. With `Logo`, also as in the pictures, it ignores your theme while it is open, and your
terminal gets its colours back when you quit.

## Pauses are real pauses

Five minutes without touching the keyboard or the mouse is a pause, and it is taken off
from your last input. So is the time the screen is locked or the computer suspended.

Pauses are asked for directly to the compositor (`ext-idle-notify-v1`) on Wayland, to the X
server on X11, and on GNOME to its own idle monitor through the extension. This matters if you
use a "caffeine" mode or anything that keeps the screen awake with `systemd-inhibit`:
trackers that rely on hypridle's `on-timeout` command, such as
[hyprhours](https://github.com/aliabuzarov/hyprhours) (as of December 2026), never hear
about the pause, because hypridle skips the command while something inhibits it. On the
machine `atdesk` was written on, hypridle had skipped 1065 of 1081.

On Wayland a video playing in front of you is not a pause, if the player tells the compositor.
On GNOME and on X11 it is: five minutes of film without touching anything do not count.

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
| Brave | Tested |
| Chrome | Tested |
| Chromium | Tested |
| Edge | Tested |
| Firefox | Tested |
| LibreWolf | Tested |
| Opera | Tested |
| Vivaldi | Tested |
| Zen | Tested |
| From Snap: Chromium, Firefox | Tested |
| From Flatpak: Brave, Firefox, LibreWolf | Tested |

Installed web apps (WhatsApp, ChatGPT...) are recognised by their window.

## Privacy

Everything stays in `~/.local/share/atdesk/atdesk.db`, readable only by you. It holds times,
app names and site domains. Titles and full addresses are never stored, and nothing is
sent anywhere.

## Where it works

Python 3.9 or later, nothing else to install. On GNOME, version 46 to 50 (from Ubuntu 24.04 and
Debian 13 on). The window in front comes from the compositor itself on Hyprland, Sway and its
like, from a small script inside KWin on KDE, from the extension on GNOME and from the X server on X11.

| Desktop | Time | Apps and sites |
|---|---|---|
| Hyprland (Arch, Omarchy 4.6) | Tested | Tested |
| KDE Plasma 6 on Wayland and X11 (Debian 13) | Tested | Tested |
| Sway (Debian 13) | Tested | Tested |
| labwc (Debian 13) | Tested | Tested |
| Wayfire (Debian 13) | Tested | Tested |
| GNOME 50 on Wayland (Ubuntu 26.04) | Tested | Tested |
| GNOME 49 on Wayland (Fedora 43) | Tested | Tested |
| GNOME 48 on X11 (Debian 13) | Tested | Tested |
| GNOME 47 on Wayland (Fedora 41) | Tested | Tested |
| GNOME 46 on Wayland (Ubuntu 24.04) | Tested | Tested |
| XFCE on X11 (Debian 13) | Tested | Tested |
| Cinnamon on X11 (Debian 13) | Tested | Tested |
| MATE on X11 (Debian 13) | Tested | Tested |
| LXQt on X11 (Debian 13) | Tested | Tested |
| i3 on X11 (Debian 13) | Tested | Tested |

## Files

- `atdesk.py`: the screen. `watch.py`: the recorder, which `atdesk.service` keeps running.
- `gnome`: the extension for GNOME. It sends the window in front and the idle time to the recorder
  through a socket that only you can open, and nothing else.
- `install.sh`: installs, updates and removes.
- `test_atdesk.py`: the tests, `python3 test_atdesk.py`.
- `images`: for this page. The hours in the screenshots are made up.

## Compared with others

There are other good programs for this. This is what each one says of itself in December 2026; only
atdesk has been tested here.

| | Atdesk | [ActivityWatch](https://github.com/ActivityWatch/activitywatch) | [Hyprhours](https://github.com/aliabuzarov/hyprhours) | [Mono](https://github.com/xonoxc/mono) | [GNOME's Screen Time](https://help.gnome.org/gnome-help/shell-wellbeing.html) |
|---|---|---|---|---|---|
| Runs on | Hyprland, GNOME, KDE, Sway, XFCE and others | Linux, Windows, macOS, Android | Hyprland | Hyprland, Sway, KDE | GNOME |
| You see it in | The terminal | A web page | The terminal, a web page, Waybar | The terminal | The system settings |
| Apps | Yes | Yes | Yes | Yes | No |
| Sites | Yes, with nothing to install in the browser | Yes, with an extension in each browser | Yes, by the title of the window | Not mentioned | No |
| Pauses | Asked directly to the desktop | Yes | Through hypridle | Not mentioned | Not mentioned |
| Window titles | Never stored | Stored | Stored, except for the apps you list | Stored | Not stored |
| Categories | No | Yes | Yes | No | No |
| Limits or breaks | No | No | Focus sessions | No | Daily limit and break reminders |
| Needs | Python | Its own package | Uv and Python 3.13 | Rust, to build it | Nothing, it comes with GNOME |

What you get here:

- Hours in front of the computer, not hours switched on, even with a "caffeine" mode.
- The sites of nine browsers without an extension, and never the page of a private window.
- No titles or addresses stored, no server and no open port.
- Day, week and month in one command, and nothing to install but Python.

What you give up, and where to find it:

- Several computers and phones, categories or editor plugins: ActivityWatch. On Wayland, with
  [awatcher](https://github.com/2e3s/awatcher).
- Categories, a Waybar icon and focus sessions on Hyprland: hyprhours.
- A daily limit or reminders to take a break: GNOME's own.

## License

[MIT](LICENSE). Questions, ideas or something wrong: [open an issue](https://github.com/gontorrs/atdesk/issues).
