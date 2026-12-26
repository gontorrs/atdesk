#!/usr/bin/python3
"""Tests: /usr/bin/python3 test_atdesk.py"""
import os, re, socket, sqlite3, tempfile
from datetime import date, datetime, timedelta
from itertools import product
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch
import atdesk as u, watch as w

T = int(datetime(2026, 11, 10, 10).timestamp())


def recorder(find=lambda app, title: (title.split()[0].lower() + '.com', 0)):
    r = w.Recorder(w.prepare(sqlite3.connect(':memory:', isolation_level=None)), find)
    r.rows = lambda: [((a - T) // 60, (z - T) // 60, app, site) for a, z, app, site in
                      r.db.execute('SELECT start, stop, app, site FROM spans ORDER BY start')]
    r.at = lambda m: r.tick(T + m * 60)
    r.normal.add(None)
    return r


# a pause is taken off from the last input, even if other windows came to the front meanwhile
r = recorder()
r.focus(T, 'kitty', 'secret title')
r.at(0)
r.focus(T + 28 * 60, 'code', '')
r.focus(T + 32 * 60, 'kitty', '')
r.leave('idle', T + 30 * 60)
r.focus(T + 50 * 60, 'code', '')
assert r.rows() == [(0, 28, 'kitty', None), (28, 30, 'code', None)]
# locked AND idle: nothing counts until both are over
r.leave('locked', T + 55 * 60)
r.back('idle', T + 60 * 60)
assert len(r.rows()) == 2
r.back('locked', T + 61 * 60)
r.close(T + 70 * 60)
assert r.rows()[2:] == [(61, 70, 'code', None)]

# suspended: the hole does not count
r = recorder()
r.focus(T, 'kitty', '')
for m in (0, 1, 2, 60, 61):
    r.at(m)
r.close(T + 62 * 60)
assert r.rows() == [(0, 2, 'kitty', None), (60, 62, 'kitty', None)]

# sites: pages of one site in a row make one span; a deleted row never lends its site to another app
r = recorder()
r.focus(T, 'brave-browser', 'Github issue - Brave')
r.at(0)
r.focus(T + 60, 'brave-browser', 'Github pull - Brave')
r.at(1), r.at(2)
r.focus(T + 180, 'brave-browser', 'Youtube - Brave')
r.at(3), r.at(4)
r.close(T + 300)
assert r.rows() == [(0, 3, 'brave-browser', 'github.com'), (3, 5, 'brave-browser', 'youtube.com')], r.rows()
r = recorder()
r.focus(T, 'brave-browser', 'Github - Brave')
r.at(0)
r.focus(T, 'kitty', '')
r.at(1), r.at(2)
assert r.rows() == [(0, 2, 'kitty', None)], r.rows()
r = recorder(find=lambda *_: (None, 0))
r.focus(T, 'firefox', 'Private thing — Mozilla Firefox')
for m in range(5):
    r.at(m)
assert r.rows() == [(0, 4, 'firefox', '')]
r = recorder()
r.focus(T, 'brave-web.whatsapp.com__-Default', '(3) WhatsApp')
r.at(0), r.at(1)
assert r.rows() == [(0, 1, 'brave-web.whatsapp.com__-Default', 'web.whatsapp.com')]

# private windows look like the others: a window gives sites only once its own pages reach the history
visits = {'Github': T - 5, 'Youtube': T + 65}
r = recorder(find=lambda app, title: (title.lower() + '.com', visits[title]))
r.focus(T, 'brave-browser', 'Github', 'private')            # visited before, in another window
r.at(0), r.at(1)
r.focus(T + 62, 'brave-browser', 'Github', 'normal')
r.focus(T + 66, 'brave-browser', 'Youtube', 'normal')       # visited here and now: the window is normal
r.focus(T + 120, 'brave-browser', 'Youtube', 'private')     # same title, but not visited from here
for m in range(2, 9):
    r.at(m)
assert r.normal == {None, 'normal'}
assert [(app, site) for *_, app, site in r.rows()] == [('brave-browser', s) for s in ('', 'github.com', 'youtube.com', '')], r.rows()

# GNOME: the extension tells the whole state each time; when it goes quiet, nothing counts
with tempfile.TemporaryDirectory() as run:
    g, r = w.Gnome(run + '/s'), recorder()
    ext = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)

    def tell(minute, **state):
        ext.sendto(w.json.dumps({'app': 'kitty', 'title': '', 'window': 1, 'idle': 0} | state).encode(), run + '/s')
        g.hear(r, T + minute * 60)

    r.leave('silent', T)
    g.check(r, T + 60)
    r.open(T + 60)
    assert r.rows() == []
    tell(2)
    tell(10, app='code')
    tell(14, app='code', idle=299)
    tell(15, app='code', idle=300)             # away since 10:00, so the second window does not count either
    tell(20, app='code', idle=1)
    tell(25, locked=True)
    tell(30)
    g.check(r, T + 30.9 * 60)
    assert r.rows() == [(2, 10, 'kitty', None), (20, 25, 'code', None), (30, 30, 'kitty', None)], r.rows()
    r.at(32)
    g.check(r, T + 32 * 60)                  # the extension is gone
    assert not r.row and 'silent' in r.off, r.rows()
    tell(40)
    tell(46, locked=True, idle=310)            # GNOME locks by itself before saying that nobody is there
    assert r.rows()[-1][0] == 40 and r.rows()[-1][1] < 41, r.rows()
    g.sock.close(), ext.close()

# a window with the address of a closed one is another window
h, (h.sock, far) = object.__new__(w.Hyprland), socket.socketpair()
h.data, h.app, h.title, h.window, h.closed = b'', '', '', '', w.collections.Counter()
far.sendall(b'activewindow>>brave-browser,One, two\nactivewindowv2>>a1\nwindowtitlev2>>b2,Other\nwindowtitlev2>>a1,Three\n'
            b'closewindow>>a1\nactivewindow>>brave-browser,Four\nactivewindowv2>>a1\n')
assert list(h.changes()) == [('brave-browser', 'One, two', ('a1', 0)), ('brave-browser', 'Three', ('a1', 0)),
                             ('brave-browser', 'Four', ('a1', 1))]

# Sway and its like: the window in front among all of them, also when a number is used again
def told(source):
    seen = []
    source.hear(SimpleNamespace(focus=lambda t, *window: seen.append(window)), T)
    return seen


pack = w.struct.pack
wl, (wl.sock, far) = object.__new__(w.Wayland), socket.socketpair()
wl.data, wl.windows, wl.count = b'', {}, 0


def event(obj, op, body):
    far.sendall(pack('=II', obj, len(body) + 8 << 16 | op) + body)


def text(t):
    return pack('=I', len(t.encode()) + 1) + w.pad(t.encode() + b'\0')


A, B, front, behind = 0xff000000, 0xff000001, pack('=III', 8, 0, 2), pack('=II', 4, 0)
for x, app in (A, 'firefox'), (B, 'foot'):
    event(7, 0, pack('=I', x)), event(x, 0, text(app + ' título')), event(x, 1, text(app)), event(x, 5, b'')
event(A, 4, front)
assert told(wl) == [('firefox', 'firefox título', 1)]
event(A, 4, behind), event(B, 4, front)
assert told(wl) == [('foot', 'foot título', 2)]
event(B, 6, b'')
assert told(wl) == [('', '', None)] and far.recv(99) == pack('=II', B, 8 << 16 | 7)
event(7, 0, pack('=I', B)), event(B, 1, text('foot')), event(B, 4, front)
assert told(wl) == [('foot', '', 3)]

# KDE: its script calls us through D-Bus, and gets an answer
kw, kde = object.__new__(w.KWin), object.__new__(w.KWin)
kw.sock, kde.sock = socket.socketpair()
for k in kw, kde:
    k.data, k.count, k.kwin, k.front = b'', 0, ':1.7', ('', '', None)
kde.send(1, [(1, 'o', '/'), (2, 's', 'org.atdesk'), (3, 's', 'Window'), (6, 's', ':1.9')], 'firefox', 'Añil — Mozilla Firefox', '{a}')
kde.send(4, [(1, 'o', '/'), (2, 's', 'org.other'), (3, 's', 'Noise')], 'x')
assert told(kw) == [('firefox', 'Añil — Mozilla Firefox', '{a}')]
assert [kind for kind, _ in kde.read()] == [2]

# X11: a change in the middle of the answers makes it look again; the pauses have to be asked for
x, (x.sock, far) = object.__new__(w.X11), socket.socketpair()
x.data, x.count, x.stale, x.front, x.root, x.active, x.name, x.saver = b'', 0, False, ('', '', None), 1, 2, 3, 140
titles, idle = ['Uno', 'Añil'], [240, 330, 390, 2]
changed = pack('=BBHIIIB15x', 28, 0, 0, 1, 2, 0, 0)


def x_server():
    n = 0
    while head := far.recv(4):
        n, (op, _, size) = n + 1, w.struct.unpack('=BBH', head)
        prop = w.struct.unpack_from('=II', far.recv(size * 4 - 4).ljust(8))[1]
        if op == 20:
            value = {2: pack('=I', 77), 67: b'navigator\0Firefox\0'}.get(prop) or titles[0].encode()
            if prop == 3 and len(titles) > 1:
                titles.pop(0)
                far.sendall(changed)
            far.sendall(pack('=BBHIIII12x', 1, 32 if prop == 2 else 8, n, (len(value) + 3) // 4, 0, 0,
                             len(value) // (4 if prop == 2 else 1)) + w.pad(value))
        elif op == 140:
            far.sendall(pack('=BBHIIII12x', 1, 0, n, 0, 0, 0, idle.pop(0) * 1000))


Thread(target=x_server, daemon=True).start()
x.sock.settimeout(5)
far.sendall(changed)
assert told(x) == [('Firefox', 'Añil', 77)]
assert told(x) == [('Firefox', 'Añil', 77)]        # with nothing waiting it does not hang
r = recorder()
r.open(T)
for minute in 4, 6, 7, 8:
    x.check(r, T + minute * 60)
r.close(T + 9 * 60)
assert r.rows() == [(0, 0, None, None), (8, 9, None, None)], r.rows()        # the pause starts 30 seconds after the start
with tempfile.NamedTemporaryFile() as f:
    for number, key in (b'1', b'other'), (b'0', b'good'):
        for part in (b'\1\0', b'pc'), (b'', number), (b'', b'MIT-MAGIC-COOKIE-1'), (b'', key):
            f.write(part[0] + pack('>H', len(part[1])) + part[1])
    f.flush()
    with patch.dict(os.environ, XAUTHORITY=f.name):
        assert x.cookie(b'0') == [b'MIT-MAGIC-COOKIE-1', b'good'] and x.cookie(b'5') == (b'', b'')
for s in (wl, kw, kde, x):
    s.sock.close()
far.close()

# the site behind a title, from each kind of history
assert [w.browser(a) for a in ('brave-browser', 'google-chrome', 'Opera', 'org.mozilla.firefox', 'app.zen_browser.zen',
                               'zenity', 'kitty', '', None)] == ['brave', 'chrome', 'opera', 'firefox', 'zen'] + [None] * 4
with tempfile.TemporaryDirectory() as home:
    keep = []
    for folder, table, when, wal in (
            ('.config/BraveSoftware/Brave-Browser/Default/History', 'urls', 'last_visit_time', False),
            ('.config/google-chrome/Profile 1/History', 'urls', 'last_visit_time', True),
            ('.config/opera/History', 'urls', 'last_visit_time', False),
            ('.var/app/com.vivaldi.Vivaldi/config/vivaldi/Default/History', 'urls', 'last_visit_time', False),
            ('.config/microsoft-edge/Default/History', 'urls', 'last_visit_time', False),
            ('snap/firefox/common/.mozilla/firefox/ab.default/places.sqlite', 'moz_places', 'last_visit_date', True)):
        path = os.path.join(home, folder)
        os.makedirs(os.path.dirname(path))
        db = sqlite3.connect(path, isolation_level=None)
        if wal:
            db.execute('PRAGMA journal_mode=WAL')
            keep.append(db)
        db.execute(f'CREATE TABLE {table} (url TEXT, title TEXT, {when} INTEGER)')
        db.executemany(f'INSERT INTO {table} VALUES (?, ?, ?)', [
            ('https://old.example.org/', 'My notes', 1), ('https://www.notes.example/x', 'My notes', 9),
            ('https://www.youtube.com/watch', 'A song - YouTube', 5), ('chrome://settings', 'Settings', 7),
            ('https://100pc.example/', '100% off', 4), ('https://my.example/', 'My', 12), ('https://none.example/', '', 13)])
        if not wal:
            db.execute('BEGIN EXCLUSIVE')      # like an open browser
            keep.append(db)
    for app, end in (('brave-browser', ' - Brave'), ('google-chrome', ' - Google Chrome'), ('opera', ' - Opera'),
                     ('vivaldi-stable', ' - Vivaldi'),
                     ('firefox', ' — Mozilla Firefox')):
        site = lambda title: w.find_site(app, title + end, home)[0]
        assert site('My notes') == 'notes.example', app
        assert site('(2) A song - YouTube' if app != 'firefox' else 'A song - YouTube') == 'youtube.com', app
        assert site('Never seen before - YouTube') == 'youtube.com', app
        assert site('Settings') is None and site('Unknown') is None and site('100% off') == '100pc.example', app
        # the time of the visit is only given for that very page, in seconds since 1970
        assert w.find_site(app, 'My notes' + end, home)[1] == 9 / 1e6 - (0 if app == 'firefox' else 11644473600)
        assert w.find_site(app, 'Never seen before - YouTube' + end, home)[1] == 0
    for title, site in (('My notes - Profile 1', 'notes.example'), ('My notes y 2 páginas más - Personal', 'notes.example'),
                        ('My - Profile 1', 'my.example'), ('Private - [InPrivate]', None)):
        assert w.find_site('microsoft-edge', title + ' - Microsoft\u200b Edge', home)[0] == site, title
    assert w.find_site('librewolf', 'My notes — LibreWolf', home) == w.find_site('firefox', 'Zen', home) == (None, 0)

# spans of different apps are one stretch of time, and past time without an app is kept
db = w.prepare(sqlite3.connect(':memory:'))
db.executemany('INSERT INTO spans (start, stop, app, site) VALUES (?, ?, ?, ?)', [
    (T - 86400, T - 86000, None, None), (T, T + 600, 'kitty', None), (T + 600, T + 1500, 'brave-browser', 'github.com'),
    (T + 1500, T + 1800, 'firefox', ''), (T + 5000, T + 5030, 'kitty', None)])
assert u.load(db) == [[T - 86400, T - 86000], [T, T + 1800]] and u.START == date(2026, 11, 9)
apps, sites, inside = u.used(db, [date(2026, 11, 10)])
assert apps == [('Brave', 900), ('Kitty', 630), ('Firefox', 300)], apps
assert sites == [('github.com', 900), (u.tr('Other'), 300)], sites
assert inside == {'Brave': [('github.com', 900)], 'Firefox': [(u.tr('Other'), 300)]}, inside

# clicking: a browser row opens its sites, a site row gives its address, anything else nothing
assert [u.address(s) for s in ('github.com', '192.168.1.5', 'localhost', 'Other', 'a.b;rm')] == [
    'https://github.com', 'http://192.168.1.5', '', '', '']
groups = ([('Brave', 900), ('Kitty', 600)], [('github.com', 700)], {'Brave': [('github.com', 700), ('localhost', 20)]})
for opened, found in (((), ['open:Brave', '', '', '']), (('Brave',), ['open:Brave', 'https://github.com', '', ''])):
    text = '\r\n'.join(u.lists(groups, 100, 10, 20, opened))
    assert [u.link_at(text, 12, y) for y in (2, 3, 4, 5)] == found, opened
    assert u.link_at(text, 60, 2) == 'https://github.com' and u.link_at(text, 12, 1) == u.link_at(text, 12, 99) == ''
    assert ('github.com' in u.plain(text.split('\r\n')[2])) == bool(opened)
    rows = u.links(text)       # with the keyboard: the left column first, and choosing one changes no text
    assert [r[2] for r in rows] == [f for f in found if f] + ['https://github.com']
    for row in rows:
        marked = u.highlight(text, row)
        assert marked != text and u.plain(marked) == u.plain(text) and [r[2] for r in u.links(marked)] == [r[2] for r in rows]
assert [u.nice(a) for a in ('com.microsoft.VSCode', 'google-chrome', 'firefox_firefox', 'org.mozilla.Thunderbird', '')] == [
    'VSCode', 'Google Chrome', 'Firefox', 'Thunderbird', u.tr('No window')]

# a late night counts on its own day, and the clock change does not break the split
d = date(2026, 11, 10)
night = [(datetime(2026, 11, 10, 23).timestamp(), datetime(2026, 11, 11, 6).timestamp())]
assert {k: u.total(v) / 3600 for k, v in u.split_days(night).items()} == {d: 6, d + timedelta(1): 1}
dst = [[int(datetime(2026, 10, 25, 0).timestamp()), int(datetime(2026, 10, 25, 5).timestamp())]]
assert sum(u.by_hour(dst)) == u.total(dst)
# the hour a day starts can change without losing time, and a wrong setting falls back to 5
for hour in range(7):
    u.configure({'day_start': hour})
    split = u.split_days(night)
    assert sum(map(u.total, split.values())) == 7 * 3600 and u.total(split[d]) == (1 + hour) * 3600
for wrong in ({'day_start': 'x', 'clock': 7, 'date': None, 'excluded': 'Kitty'}, [], None):
    u.configure(wrong)
    assert u.CONFIG == {'day_start': 5, 'clock': 24, 'date': 'dmy', 'style': 'smooth', 'colors': 'theme', 'big_title': 'off',
                    'excluded': [],
                        'excluded_sites': []}

# clock and date formats
newyear = [date(2026, 12, 28) + timedelta(i) for i in range(7)]
u.SPANISH, months = False, u.MONTHS
u.MONTHS = 'January February March April May June July August September October November December'.split()
for style, day, week, cross in (('dmy', '10 November 2026', '9 – 15 Nov 2026', '28 Dec – 3 Jan 2027'),
                                ('mdy', 'November 10, 2026', 'Nov 9 – 15, 2026', 'Dec 28 – Jan 3, 2027'),
                                ('d/m/y', '10/11/2026', '09/11/2026 – 15/11/2026', '28/12/2026 – 03/01/2027'),
                                ('m/d/y', '11/10/2026', '11/09/2026 – 11/15/2026', '12/28/2026 – 01/03/2027'),
                                ('iso', '2026-11-10', '2026-11-09 – 2026-11-15', '2026-12-28 – 2027-01-03')):
    u.configure({'date': style})
    assert u.title('day', [d])[4:] == day and u.title('week', u.period('week', d)) == week
    assert u.title('week', newyear) == cross
u.MONTHS = months
assert [u.fmt_time(h, 5) for h in (0, 13)] == ['0:05', '13:05']
u.configure({'clock': 12})
assert [u.fmt_time(h, 5) for h in (0, 11, 12, 13)] == ['12:05 AM', '11:05 AM', '12:05 PM', '1:05 PM']

assert [u.peak([0] * h + [9] + [0] * (23 - h)) for h in (9, 11, 13, 23)] == ['9–10 AM', '11 AM–12 PM', '1–2 PM', '11 PM–12 AM']

# an excluded app leaves the totals and the lists, and quick switching around it loses nothing else
db.execute('DELETE FROM spans')
db.executemany('INSERT INTO spans (start, stop, app, site) VALUES (?, ?, ?, ?)',
               [(T + i * 30, T + i * 30 + 30, ('kitty', 'spotify')[i % 2], None) for i in range(20)])
assert u.total(u.load(db)) == 600
u.configure({'excluded': ['Spotify']})
assert u.total(u.load(db)) == 300 and u.used(db, [d])[0] == [('Kitty', 300)]
db.execute('DELETE FROM spans')
db.executemany('INSERT INTO spans (start, stop, app, site) VALUES (?, ?, ?, ?)', [
    (T, T + 600, 'firefox', 'work.org'), (T + 600, T + 900, 'firefox', 'fun.org'), (T + 900, T + 1000, 'firefox', None)])
u.configure({'excluded_sites': ['fun.org']})
assert u.total(u.load(db)) == 700
assert u.used(db, [d]) == ([('Firefox', 700)], [('work.org', 600), (u.tr('Other'), 100)],
                           {'Firefox': [('work.org', 600), (u.tr('Other'), 100)]})

# search: apps by name, browsers also by their sites
found = ([('Brave', 9), ('Kitty', 5), ('Gitk', 3)], [('github.com', 7), ('x.org', 2)], {'Brave': [('github.com', 7), ('x.org', 2)]})
assert u.matching(found, '') == found
assert u.matching(found, 'GIT') == ([('Brave', 9), ('Gitk', 3)], [('github.com', 7)], {'Brave': [('github.com', 7)]})
assert u.matching(found, 'kitty')[0] == [('Kitty', 5)]
assert [u.edit('ab', k) for k in ('c', '\x7f', '\n', 'esc', '\t')] == [
    ('abc', True), ('a', True), ('ab', False), ('', False), ('ab', True)]

# moving around stays within the data
today, u.START = date(2026, 12, 26), date(2026, 10, 2)
assert u.move('month', today, 1, today) == today and u.move('day', u.START, -1, today) == u.START
assert u.move('month', today, -1, today).month == 11 and len(u.period('month', today)) == 31
assert u.move('week', date(2026, 12, 20), 1, today) == today
seen, x = 0, today
while (y := u.move('week', x, -1, today)) != x:
    x, seen = y, seen + 1
assert seen == 12 and u.period('week', x)[0] == date(2026, 9, 28)
full = {d + timedelta(i): [[u.day_start(d + timedelta(i)) + 18000, u.day_start(d + timedelta(i)) + 68000]] for i in range(-39, 47)}
long = 'a-really-long-subdomain.of-a-long-name.example.org'
groups = [[('A very long application name indeed', 50000), ('Kitty', 600)], [(long, 9000)],
          {'A very long application name indeed': [(long, 9000)] * 30}]
for view in ('day', 'week', 'month'):
    for u.SPANISH, cols in ((s, c) for s in (True, False) for c in (80, 100, 220)):
        for x in (today, d, u.START):
            for big, (config, some, only, rows) in product(u.CHOICES['big_title'], (
                    ({'day_start': 0, 'clock': 12, 'date': 'iso'}, groups, False, 24), ({}, groups, False, 50),
                    ({}, groups, True, 24), ({}, ((), (), {}), False, 50))):
                u.configure({**config, 'big_title': big, 'style': 'pixel'})
                lines = u.screen(full, view, x, today, cols, rows, some, d, only, [groups[0][0][0]] * (rows == 50), False).split('\r\n')
                assert all(u.visible(l) <= cols for l in lines) and len(lines) <= rows, [l for l in lines if u.visible(l) > cols] or len(lines)
                shown = any(u.tr('Apps') in l and u.tr('Sites') in l for l in lines)
                assert shown == (some is groups) or (view, rows, only) == ('month', 24, False), (view, cols, rows)
# the colours are the ones the terminal says, mixed with the keys; without them, its palette
assert u.listen('j\x1b]11;rgb:0d0d/2424/2b2b\x1b\\\x1b]10;rgb:ff/ff/ff\x07k') == 'jk'
u.set_colors()
assert u.ACCENT == '\x1b[34m' and u.COLORS == {'11': [13, 36, 43], '10': [255, 255, 255]}
u.listen('\x1b]4;4;rgb:9a9a/d4d4/e6e6\x1b\\')
u.set_colors()
assert u.ACCENT == '\x1b[38;2;154;212;230m' and u.DIM == '\x1b[38;2;194;200;202m'
u.COLORS.clear()
u.set_colors()

# pixel style
u.configure({'style': 'pixel'})
assert u.plain(u.bar(.5, 4)) == '■■■■' and u.bar(0, 4).count('■') == 4
hours = [0] * 24
hours[10], hours[11], hours[12] = 3600, 1200, 60     # 60, 20 and 1 minute, with 5 minutes in each square
assert [u.plain(x)[5 + 5 * 4:5 + 8 * 4] for x in u.chart(hours, 104, 4)[:4]] == [
    '■■■         ', '■■■         ', '■■■ ■       ', '■■■ ■■■ ■   ']
u.configure({})

# the style and the colours change shapes and shades, never the words or their place
words = lambda s: re.sub(r'[■□●○━╸·▁-█]', ' ', u.plain(s))
shots = {'off': [], 'on': []}
for big, style, colors in product(shots, u.CHOICES['style'], u.CHOICES['colors']):
    u.configure({'style': style, 'colors': colors, 'big_title': big})
    u.set_colors()
    shots[big].append(u.heading('atdesk') + [u.tr('Settings')] + u.heading(u.tr('Settings')))
    shots[big].append(words(u.screen(full, 'week', today, today, 100, 50, groups, d)))
    assert ('\x1b[38;2;116;240;173m' in u.bar(1, 4)) == (colors == 'logo')
assert all(len(set(map(str, x))) == 2 for x in shots.values())      # the same title and the same words in all of them
assert shots['on'][0][:3] == ['  ▄▀▄ ▀█▀ █▀▄ █▀▀ █▀▀ █ █ ', '  █▀█  █  █ █ █▀  ▀▀█ █▀▄ ', '  ▀ ▀  ▀  ▀▀  ▀▀▀ ▀▀▀ ▀ ▀ ']
assert all(set(text.upper()) <= set(u.FONT) for text in ('atdesk', 'Settings', u.TEXTS['Settings']))
assert [u.PAINT.count('#%02x%02x%02x' % tuple(u.LOGO[k])) for k in ('10', '11')] == [1, 1]
u.configure({})
u.set_colors()

items = [(k, None) for k in u.CHOICES] + [('excluded', f'App {i}') for i in range(40)] + [('excluded_sites', 'x.org')]
for at in (0, 3, 42, 43):
    for typing in (False, True):
        for big, cols in product(u.CHOICES['big_title'], (80, 100)):
            u.configure({'big_title': big})
            lines = u.settings_screen(items, at, cols, 24, 'x' * typing, typing).split('\r\n')
            assert len(lines) <= 24 and sum('›' in l for l in lines) == 1 and all(u.visible(l) <= cols for l in lines)
assert u.tr('Nothing found') in u.settings_screen([], 0, 80, 24, 'zzz', True)
assert all(len(l) <= 80 for l in (u.HELP + '\n' + u.AYUDA).split('\n'))
print('ok')
