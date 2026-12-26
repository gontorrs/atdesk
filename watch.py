"""Records which app and site are in front, only while someone is at the computer.

Pauses come straight from the compositor or the X server, so nothing that keeps
the screen awake (caffeine, systemd-inhibit, a browser tab) can hide them.
Only the app and the site's domain are stored: never titles, addresses or keys.
"""
import collections, fcntl, glob, itertools, json, os, re, select, shutil, signal, socket, sqlite3, struct, sys, tempfile, time
from urllib.parse import quote, urlsplit

DATA = os.path.join(os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'), 'atdesk')
LOCK = os.path.join(DATA, 'watch.lock')
IDLE = 300   # seconds without input that count as a pause
BEAT = 60    # seconds between saves

# A word of the window class -> profile folders. All of them use Chromium's or Firefox's format.
BROWSERS = {
    'brave': ['.config/BraveSoftware/Brave-Browser'],
    'chrome': ['.config/google-chrome'],
    'chromium': ['.config/chromium', 'snap/chromium/common/chromium'],
    'opera': ['.config/opera'],
    'vivaldi': ['.config/vivaldi'],
    'edge': ['.config/microsoft-edge'],
    'firefox': ['.mozilla/firefox', '.config/mozilla/firefox'],
    'librewolf': ['.librewolf', '.config/librewolf/librewolf'],
    'zen': ['.zen', '.config/zen'],
}


def connect():
    os.makedirs(DATA, mode=0o700, exist_ok=True)
    os.chmod(DATA, 0o700)                      # what you use and visit is only yours to read
    return prepare(sqlite3.connect(os.path.join(DATA, 'atdesk.db'), isolation_level=None))


def prepare(db):
    db.execute('CREATE TABLE IF NOT EXISTS spans (id INTEGER PRIMARY KEY AUTOINCREMENT, '
               'start INTEGER NOT NULL, stop INTEGER NOT NULL, app TEXT, site TEXT)')
    db.execute('CREATE INDEX IF NOT EXISTS spans_start ON spans (start)')
    return db


# --- sites ---------------------------------------------------------------

def browser(app):
    return next((w for w in re.split(r'[._-]', (app or '').lower()) if w in BROWSERS), None)


def web_app(app):
    """The site of an installed web app: its window class is like chrome-web.whatsapp.com__-Default."""
    m = re.match(r'(?:brave|chrome|chromium|opera|vivaldi|msedge)-([a-z0-9.-]+\.[a-z]+)__', app or '')
    return m and m[1].removeprefix('www.')


def query(path, page, ending, start=False):
    """(same title, time, address) of the last visit with that title, or else with that ending. With start,
    of the longest title it starts with."""
    firefox = path.endswith('places.sqlite')
    table, when, epoch = ('moz_places', 'last_visit_date', 0) if firefox else ('urls', 'last_visit_time', 11644473600)
    with tempfile.TemporaryDirectory(dir=os.environ.get('XDG_RUNTIME_DIR')) as tmp:
        if os.path.exists(path + '-wal'):      # recent visits are in the side file: read a copy of both
            for suffix in ('', '-wal'):
                shutil.copy(path + suffix, os.path.join(tmp, 'h' + suffix))
            db = sqlite3.connect(os.path.join(tmp, 'h'))
        else:                                  # the browser keeps it locked
            db = sqlite3.connect(f'file:{quote(path)}?immutable=1', uri=True)
        try:
            tests = [('title = ?1', page), ('substr(title, -length(?1)) = ?1', ending)]
            longest = ''
            if start:
                tests, longest = [("title > '' AND substr(?1, 1, length(title)) = title", page)], 'length(title) DESC, '
            for test, text in tests:
                row = text and db.execute(f"SELECT {when}, url FROM {table} WHERE {test} AND {when} IS NOT NULL "
                                          f"AND url LIKE 'http%' ORDER BY {longest}{when} DESC LIMIT 1", (text,)).fetchone()
                if row:
                    return text is page, row[0] / 1e6 - epoch, row[1]
        finally:
            db.close()


def find_site(app, title, home=os.path.expanduser('~')):
    """The domain behind a window title, from the browser's own history, and when that very page was visited."""
    page = re.sub(r'^\(\d+\+?\) ', '', title).rpartition(' - ')[0]
    if ' — ' in title:                         # Firefox and its family
        page = title.rpartition(' — ')[0]
    if not page:
        return None, 0
    edge = browser(app) == 'edge'              # Page and 2 more pages - Profile 1 - Microsoft Edge, in your language
    ending = re.split(r'\s[-–—|·]\s', page)[-1]
    found = []
    for folder in BROWSERS[browser(app)]:
        flatpak = folder.replace('.config', 'config')
        for place, pattern in itertools.product(
                (folder, f'snap/*/common/{folder}', f'snap/*/current/{folder}', f'.var/app/*/{flatpak}'),
                ('History', '*/History', '*/places.sqlite')):
            for path in glob.glob(os.path.join(home, place, pattern)):
                try:
                    found.append(query(path, page, ending if ending != page and len(ending) > 2 else None, edge))
                except (sqlite3.Error, OSError):
                    pass                       # half-written: the next beat tries again
    found = [f for f in found if f]
    same, visited, url = max(found, default=(False, 0, ''))
    return (urlsplit(url).hostname or '').removeprefix('www.') or None, visited if same else 0


# --- recording -----------------------------------------------------------

class Recorder:
    def __init__(self, db, find=find_site):
        self.db, self.find = db, find
        self.app, self.title, self.row, self.beat = None, '', None, None
        self.window, self.since, self.shown = None, 0, 0   # since when that window is in front, and that title
        self.normal = set()                    # windows known not to be private
        self.off, self.pending = set(), {}     # why nobody counts as present; rows whose site is unknown yet

    def open(self, t):
        if self.off or self.row:
            return
        site = web_app(self.app)
        self.row = self.db.execute('INSERT INTO spans (start, stop, app, site) VALUES (?, ?, ?, ?)',
                                   (int(t), int(t), self.app, site)).lastrowid
        if browser(self.app) and not site:
            self.pending[self.row] = (int(t), self.app, self.title, self.window, max(self.since, self.shown - 10), self.shown + 2)

    def close(self, t):
        """Ends the current span at t, which may be in the past."""
        if not self.row:
            return
        row, self.row, t = self.row, None, int(t)
        recent = t - 7 * 86400                 # lets the index skip the old rows
        self.db.execute('UPDATE spans SET stop = ? WHERE start > ? AND (stop > ? OR id = ?)', (t, recent, t, row))
        self.db.execute('DELETE FROM spans WHERE start > ? AND stop <= start', (recent,))

    def focus(self, t, app, title, window=None):
        if not browser(app) or web_app(app):
            title, window = '', None           # the rest are noise, and private
        if (app, title, window) != (self.app, self.title, self.window):
            self.close(t)
            self.since = self.since if window == self.window else t
            self.app, self.title, self.window, self.shown = app, title, window, t
            self.open(t)

    def leave(self, why, t):
        self.close(t)
        self.off.add(why)

    def back(self, why, t):
        self.off.discard(why)
        self.open(t)

    def tick(self, t):
        if self.beat and not 0 <= t - self.beat <= 3 * BEAT:   # it was suspended
            self.close(self.beat)
            self.open(t)
        elif self.row:
            self.db.execute('UPDATE spans SET stop = ? WHERE id = ?', (int(t), self.row))
        self.beat = t
        self.name_sites(t)

    def name_sites(self, t):
        """A private window can look just like the others, but its pages never reach the history. So a window
        gives no sites until a page opened in it, while it was in front, is in the history at that moment."""
        for row, (start, app, title, window, early, late) in list(self.pending.items()):
            if t - start < 15:                 # browsers take some seconds to write their history
                continue
            site, visited = self.find(app, title)
            if early <= visited <= late:
                self.normal.add(window)
            if window not in self.normal:
                site = None
            if site is None and t - start < 3 * BEAT:
                continue
            del self.pending[row]
            self.db.execute('UPDATE spans SET site = ? WHERE id = ?', (site or '', row))
            before = self.db.execute('SELECT id FROM spans WHERE stop = ? AND start > ? AND app = ? AND site = ?',
                                     (start, start - 86400, app, site or '')).fetchone()
            if before:                         # another page of the same site: one span
                self.db.execute('UPDATE spans SET stop = max(stop, coalesce((SELECT stop FROM spans WHERE id = ?), 0)) '
                                'WHERE id = ?', (row, before[0]))
                self.db.execute('DELETE FROM spans WHERE id = ?', (row,))
                self.row = before[0] if self.row == row else self.row


# --- desktop -------------------------------------------------------------

def pad(data, size=4):
    return data + b'\0' * (-len(data) % size)


def ended():
    sys.exit('atdesk: the desktop session ended')


class Wayland:
    """The few messages needed to be told about pauses and locks, and on Sway and its like, about the windows."""
    EVENTS = {(6, 0): 'idle', (6, 1): 'active', (8, 0): 'locked', (8, 1): 'unlocked'}

    def __init__(self):
        self.sock, self.data = socket.socket(socket.AF_UNIX), b''
        self.windows, self.count = {}, 0
        self.sock.connect(os.path.join(os.environ['XDG_RUNTIME_DIR'], os.environ.get('WAYLAND_DISPLAY', 'wayland-0')))
        self.send(1, 1, 2)                     # object 2: the registry, which lists what the compositor offers
        self.send(1, 0, 3)                     # object 3: called back when the list ends
        names, done = {}, False
        while not done:
            for obj, op, body in self.read():
                if (obj, op) == (2, 0):
                    name, size = struct.unpack_from('=II', body)
                    names[body[8:7 + size].decode()] = name
                done = done or obj == 3
        if 'ext_idle_notifier_v1' not in names:
            sys.exit('atdesk: this desktop does not offer ext-idle-notify-v1, needed to detect pauses')
        self.bind(names, 'wl_seat', 4)
        self.bind(names, 'ext_idle_notifier_v1', 5)
        self.send(5, 1, 6, IDLE * 1000, 4)
        if 'hyprland_lock_notifier_v1' in names:
            self.bind(names, 'hyprland_lock_notifier_v1', 7)
            self.send(7, 1, 8)
        elif 'zwlr_foreign_toplevel_manager_v1' in names:
            self.bind(names, 'zwlr_foreign_toplevel_manager_v1', 7)        # the next number free: it cannot skip any
            self.front = '', '', None          # until it says which one is

    def bind(self, names, kind, obj):
        text = kind.encode() + b'\0'
        self.send(2, 0, names[kind], struct.pack('=I', len(text)) + pad(text), 1, obj)

    def send(self, obj, op, *args):
        body = b''.join(a if isinstance(a, bytes) else struct.pack('=I', a) for a in args)
        self.sock.sendall(struct.pack('=II', obj, (len(body) + 8) << 16 | op) + body)

    def read(self):
        chunk = self.sock.recv(65536)
        if not chunk:
            ended()
        self.data += chunk
        while len(self.data) >= 8:
            obj, head = struct.unpack_from('=II', self.data)
            if len(self.data) < head >> 16:
                break
            body, self.data = self.data[8:head >> 16], self.data[head >> 16:]
            if (obj, head & 0xffff) == (1, 0):
                sys.exit(f'atdesk: Wayland error {body!r}')
            yield obj, head & 0xffff, body

    def window(self, obj, op, body):
        """One of the windows changed. Its number is used again when it closes, so each one gets its own."""
        if obj == 7:
            self.count += 1
            self.windows[struct.unpack('=I', body)[0]] = {'app': '', 'title': '', 'front': False, 'id': self.count}
        elif op in (0, 1):
            text = body[4:3 + struct.unpack_from('=I', body)[0]].decode(errors='replace')
            self.windows[obj]['app' if op else 'title'] = text
        elif op == 4:                          # its state: a list where 2 is being in front
            self.windows[obj]['front'] = 2 in struct.unpack(f'={len(body) // 4}I', body)[1:]
        elif op == 6:
            del self.windows[obj]
            self.send(obj, 7)

    def hear(self, recorder, now):
        windows = False
        for obj, op, body in self.read():
            if obj in self.windows or (obj, op) == (7, 0):
                self.window(obj, op, body)
                windows = True
                continue
            event = self.EVENTS.get((obj, op))
            if event == 'idle':
                recorder.leave('idle', now - IDLE)
            elif event == 'locked':
                recorder.leave('locked', now)
            elif event:
                recorder.back('idle' if event == 'active' else 'locked', now)
        if windows:
            front = next((w for w in self.windows.values() if w['front']), {'app': '', 'title': '', 'id': None})
            recorder.focus(now, front['app'], front['title'], front['id'])


class Hyprland:
    """The window in front."""
    def __init__(self):
        base = os.path.join(os.environ['XDG_RUNTIME_DIR'], 'hypr', os.environ['HYPRLAND_INSTANCE_SIGNATURE'])
        self.sock, self.data = socket.socket(socket.AF_UNIX), b''
        self.sock.connect(os.path.join(base, '.socket2.sock'))
        with socket.socket(socket.AF_UNIX) as ask:
            ask.connect(os.path.join(base, '.socket.sock'))
            ask.sendall(b'j/activewindow')
            now = json.loads(b''.join(iter(lambda: ask.recv(65536), b'')) or b'{}')
        self.app, self.title = now.get('class', ''), now.get('title', '')
        self.window = now.get('address', '').removeprefix('0x')
        self.closed = collections.Counter()    # a new window can get the address of a closed one

    def changes(self):
        chunk = self.sock.recv(65536)
        if not chunk:
            ended()
        *lines, self.data = (self.data + chunk).split(b'\n')
        for line in lines:
            kind, _, value = line.decode(errors='replace').partition('>>')
            first, _, rest = value.partition(',')
            if kind == 'activewindow':         # activewindowv2 comes right behind, with the address
                self.app, self.title = first, rest
                continue
            elif kind == 'activewindowv2':
                self.window = first
            elif kind == 'closewindow':
                self.closed[first] += 1
                continue
            elif kind == 'windowtitlev2' and first == self.window:
                self.title = rest
            else:
                continue
            yield self.front

    @property
    def front(self):
        return self.app, self.title, (self.window, self.closed[self.window])

    def hear(self, recorder, now):
        for window in self.changes():
            recorder.focus(now, *window)


class KWin:
    """The window in front on KDE: KWin runs a small script that tells it here, through D-Bus."""
    SCRIPT = '''function tell() {
    const w = workspace.activeWindow;
    const about = w ? [w.resourceClass, w.caption, w.internalId].map(String) : ["", "", ""];
    callDBus("%s", "/", "org.atdesk", "Window", ...about);
}
function follow(w) { w.captionChanged.connect(() => { if (w === workspace.activeWindow) tell(); }); }
workspace.windowList().forEach(follow);
workspace.windowAdded.connect(follow);
workspace.windowActivated.connect(tell);
tell();
'''

    def __init__(self):
        run = os.environ['XDG_RUNTIME_DIR']
        self.sock, self.data, self.count, self.front = socket.socket(socket.AF_UNIX), b'', 0, ('', '', None)
        self.sock.connect(os.path.join(run, 'bus'))
        self.sock.sendall(b'\0AUTH EXTERNAL ' + str(os.getuid()).encode().hex().encode() + b'\r\n')
        if not self.sock.recv(4096).startswith(b'OK'):
            sys.exit('atdesk: D-Bus did not let it in')
        self.sock.sendall(b'BEGIN\r\n')
        bus = 'org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus'
        kwin = 'org.kde.KWin', '/Scripting', 'org.kde.kwin.Scripting'
        me, = self.texts(self.ask(*bus, 'Hello'))
        self.kwin, = self.texts(self.ask(*bus, 'GetNameOwner', kwin[0]))
        path = os.path.join(run, 'atdesk.js')
        with open(path, 'w') as f:
            f.write(self.SCRIPT % me)
        self.ask(*kwin, 'unloadScript', 'atdesk')          # the one of the run before
        self.ask(*kwin, 'loadScript', path, 'atdesk')
        self.ask(*kwin, 'start')

    @staticmethod
    def texts(body):
        found, at = [], 0
        while at < len(body):
            at += -at % 4
            size = struct.unpack_from('<I', body, at)[0]
            found.append(body[at + 4:at + 4 + size].decode())
            at += size + 5
        return found

    def send(self, kind, fields, *texts):
        def text(t):
            return struct.pack('<I', len(t.encode())) + t.encode() + b'\0'
        head = body = b''
        for t in texts:
            body = pad(body) + text(t)
        if texts:
            fields = [*fields, (8, 'g', len(texts))]       # how many texts it carries
        for code, form, value in fields:
            head = pad(head, 8) + bytes([code, 1]) + form.encode() + b'\0'
            head += (text(value) if form in 'os' else struct.pack('<I', value) if form == 'u'
                     else bytes([value]) + b's' * value + b'\0')
        self.count += 1
        self.sock.sendall(pad(struct.pack('<cBBBIII', b'l', kind, 0, 1, len(body), self.count, len(head)) + head, 8) + body)

    def read(self):
        chunk = self.sock.recv(65536)
        if not chunk:
            ended()
        self.data += chunk
        while len(self.data) >= 16:
            _, kind, _, _, size, count, fields = struct.unpack_from('<cBBBIII', self.data)
            start = 16 + fields + -fields % 8
            if len(self.data) < start + size:
                break
            head, body, self.data = self.data[16:start], self.data[start:start + size], self.data[start + size:]
            if kind == 1 and b'org.atdesk\0' in head:
                self.send(2, [(5, 'u', count), (6, 's', self.kwin)])
                app, title, window = self.texts(body)
                self.front = app, title, window or None
            yield kind, body

    def ask(self, to, path, interface, member, *texts):
        self.send(1, [(1, 'o', path), (2, 's', interface), (3, 's', member), (6, 's', to)], *texts)
        answer = None
        while answer is None:
            for kind, body in self.read():
                if kind == 3:
                    sys.exit(f'atdesk: KWin does not know {member}')
                if kind == 2:
                    answer = body
        return answer

    def hear(self, recorder, now):
        for _ in self.read():
            pass
        recorder.focus(now, *self.front)


class X11:
    """The window in front and the pauses, asked to the X server. It tells the changes of window, but not the pauses."""
    EVERY = 5

    def __init__(self):
        self.sock, self.data, self.count, self.stale = socket.socket(socket.AF_UNIX), b'', 0, False
        self.front = '', '', None
        number = re.search(r':(\d+)', os.environ['DISPLAY'])[1]
        self.sock.connect('/tmp/.X11-unix/X' + number)
        kind, key = self.cookie(number.encode())
        order = b'l\0' if sys.byteorder == 'little' else b'B\0'
        self.sock.sendall(struct.pack('=2s5H', order, 11, 0, len(kind), len(key), 0) + pad(pad(kind) + pad(key)))
        welcome, _, _, _, size = struct.unpack('=BBHHH', self.take(8))
        about = self.take(size * 4)
        if welcome != 1:
            sys.exit('atdesk: the X server did not let it in')
        vendor, formats = struct.unpack_from('=H', about, 16)[0], about[21]
        self.root = struct.unpack_from('=I', about, 32 + vendor + -vendor % 4 + 8 * formats)[0]
        self.active, self.name = (struct.unpack('=I', self.named(16, name)[8:12])[0]
                                  for name in (b'_NET_ACTIVE_WINDOW', b'_NET_WM_NAME'))
        there, self.saver = self.named(98, b'MIT-SCREEN-SAVER')[8:10]
        if not there:
            sys.exit('atdesk: this X server does not offer MIT-SCREEN-SAVER, needed to detect pauses')
        self.follow(self.root)
        self.look()

    @staticmethod
    def cookie(number):
        """What the X server asks for to let someone in: its kind and its value."""
        try:
            with open(os.environ.get('XAUTHORITY') or os.path.expanduser('~/.Xauthority'), 'rb') as f:
                data = f.read()
        except OSError:
            return b'', b''
        at = 0
        while at < len(data):
            parts, at = [], at + 2
            for _ in range(4):                 # address, display, kind, value
                size = struct.unpack_from('>H', data, at)[0]
                parts.append(data[at + 2:at + 2 + size])
                at += 2 + size
            if parts[1] in (number, b'') and parts[2] == b'MIT-MAGIC-COOKIE-1':
                return parts[2:]
        return b'', b''

    def take(self, size):
        while len(self.data) < size:
            chunk = self.sock.recv(65536)
            if not chunk:
                ended()
            self.data += chunk
        taken, self.data = self.data[:size], self.data[size:]
        return taken

    def packet(self):
        head = self.take(32)
        self.stale = self.stale or head[0] > 1             # not an answer or an error: something changed
        return head + self.take(struct.unpack_from('=I', head, 4)[0] * 4 if head[0] in (1, 35) else 0)

    def send(self, op, extra, body):
        self.sock.sendall(struct.pack('=BBH', op, extra, 1 + len(body) // 4) + body)
        self.count = self.count + 1 & 0xffff

    def ask(self, op, extra, body):
        self.send(op, extra, body)
        while True:
            answer = self.packet()
            if answer[0] < 2 and struct.unpack_from('=H', answer, 2)[0] == self.count:
                return answer if answer[0] else None       # an error: that window is gone

    def named(self, op, name):
        return self.ask(op, 0, struct.pack('=HH', len(name), 0) + pad(name))

    def follow(self, window):
        self.send(2, 0, struct.pack('=3I', window, 0x800, 0x400000))       # tell me when its properties change

    def about(self, window, prop):
        answer = self.ask(20, 0, struct.pack('=5I', window, prop, 0, 0, 1024))
        return answer[32:32 + struct.unpack_from('=I', answer, 16)[0] * answer[1] // 8] if answer else b''

    def look(self):
        self.stale = True
        while self.stale:
            self.stale = False
            window = struct.unpack('=I', self.about(self.root, self.active)[:4] or bytes(4))[0]
            if window and window != self.front[2]:
                self.follow(window)
            app = self.about(window, 67).split(b'\0')[1:2] if window else []        # 67: WM_CLASS
            title = self.about(window, self.name) if window else b''
            self.front = b''.join(app).decode(errors='replace'), title.decode(errors='replace'), window or None
            while self.data:
                self.packet()

    def hear(self, recorder, now):
        self.look()                            # what was waiting is read on the way; check may have read it already
        recorder.focus(now, *self.front)

    def check(self, recorder, now):
        idle = struct.unpack_from('=I', self.ask(self.saver, 1, struct.pack('=I', self.root)), 16)[0] / 1000
        if idle >= IDLE:
            recorder.leave('idle', now - idle)
        else:
            recorder.back('idle', now)
        if self.stale:
            self.look()
            recorder.focus(now, *self.front)


class Gnome:
    """Window, pauses and locks, as told by our extension every few seconds and with each change."""
    def __init__(self, path=None):
        path = path or os.path.join(os.environ['XDG_RUNTIME_DIR'], 'atdesk.sock')
        if os.path.exists(path):
            os.unlink(path)
        self.sock, self.heard = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM), 0
        self.sock.bind(path)
        os.chmod(path, 0o600)

    def hear(self, recorder, now):
        state, self.heard = json.loads(self.sock.recv(65536)), now
        if state['idle'] >= IDLE:
            recorder.leave('idle', now - state['idle'])
        elif not state.get('locked'):
            recorder.back('idle', now)
        if state.get('locked'):
            return recorder.leave('locked', now)
        recorder.focus(now, state['app'], state['title'], state['window'])
        for why in ('locked', 'silent'):
            recorder.back(why, now)

    def check(self, recorder, now):
        """Without the extension nobody would notice a pause, so nothing counts."""
        if now - self.heard > BEAT:
            recorder.leave('silent', self.heard)


def recording():
    """Whether a recorder is running."""
    try:
        with open(LOCK) as f:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except FileNotFoundError:
        pass
    return False


def run():
    db = connect()
    lock = open(LOCK, 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit('atdesk: already recording')
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    recorder = Recorder(db)
    desktop = os.environ.get('XDG_CURRENT_DESKTOP', '')
    if 'GNOME' in desktop:
        sources = [Gnome()]
        recorder.leave('silent', time.time())
    elif 'WAYLAND_DISPLAY' in os.environ or 'DISPLAY' not in os.environ:
        sources = [Wayland()]
        if 'HYPRLAND_INSTANCE_SIGNATURE' in os.environ:
            sources.append(Hyprland())
        elif 'KDE' in desktop:
            sources.append(KWin())
    else:
        sources = [X11()]
    for source in sources:
        if hasattr(source, 'front'):
            recorder.focus(time.time(), *source.front)
    asked = [s for s in sources if hasattr(s, 'check')]
    every = min(getattr(s, 'EVERY', BEAT) for s in sources)
    recorder.open(time.time())
    recorder.tick(time.time())
    try:
        while True:
            wait = max(0, recorder.beat + BEAT - time.time())
            ready = select.select([s.sock for s in sources], [], [], min(wait, every))[0]
            now = time.time()
            for source in asked:
                source.check(recorder, now)
            if not 0 <= now - recorder.beat < BEAT:
                recorder.tick(now)
            for source in sources:
                if source.sock in ready:
                    source.hear(recorder, now)
    finally:
        recorder.close(time.time())
