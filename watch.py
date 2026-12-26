"""Records which app and site are in front, only while someone is at the computer.

Pauses come straight from the compositor (ext-idle-notify-v1), so nothing that keeps
the screen awake (caffeine, systemd-inhibit, a browser tab) can hide them.
Only the app and the site's domain are stored: never titles, addresses or keys.
"""
import fcntl, glob, json, os, re, select, shutil, signal, socket, sqlite3, struct, sys, tempfile, time
from urllib.parse import quote, urlsplit

DATA = os.path.join(os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'), 'atdesk')
LOCK = os.path.join(DATA, 'watch.lock')
IDLE = 300   # seconds without input that count as a pause
BEAT = 60    # seconds between saves

# A word of the window class -> profile folders. All of them use Chromium's or Firefox's format.
BROWSERS = {
    'brave': ['.config/BraveSoftware/Brave-Browser'],
    'chrome': ['.config/google-chrome'],
    'chromium': ['.config/chromium'],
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


def query(path, page, ending):
    """(time, address) of the last visit with that title, or else with that ending."""
    firefox = path.endswith('places.sqlite')
    table, when = ('moz_places', 'last_visit_date') if firefox else ('urls', 'last_visit_time')
    with tempfile.TemporaryDirectory(dir=os.environ.get('XDG_RUNTIME_DIR')) as tmp:
        if os.path.exists(path + '-wal'):      # recent visits are in the side file: read a copy of both
            for suffix in ('', '-wal'):
                shutil.copy(path + suffix, os.path.join(tmp, 'h' + suffix))
            db = sqlite3.connect(os.path.join(tmp, 'h'))
        else:                                  # the browser keeps it locked
            db = sqlite3.connect(f'file:{quote(path)}?immutable=1', uri=True)
        try:
            for test, text in (('title = ?', page), ('substr(title, -length(?1)) = ?1', ending)):
                row = text and db.execute(f"SELECT {when}, url FROM {table} WHERE {test} AND {when} IS NOT NULL "
                                          f"AND url LIKE 'http%' ORDER BY {when} DESC LIMIT 1", (text,)).fetchone()
                if row:
                    return row
        finally:
            db.close()


def find_site(app, title, home=os.path.expanduser('~')):
    """The domain behind a window title, from the browser's own history. None if it is not there."""
    page, _, name = re.sub(r'^\(\d+\+?\) ', '', title).rpartition(' - ')
    if ' — ' in title:                         # Firefox and its family
        page, _, name = title.rpartition(' — ')
    if not page or re.search(r'private|incognito', name, re.I):
        return None
    ending = re.split(r'\s[-–—|·]\s', page)[-1]
    found = []
    for folder in BROWSERS[browser(app)]:
        for pattern in ('History', '*/History', '*/places.sqlite'):
            for path in glob.glob(os.path.join(home, folder, pattern)):
                try:
                    found.append(query(path, page, ending if ending != page and len(ending) > 2 else None))
                except (sqlite3.Error, OSError):
                    pass                       # half-written: the next beat tries again
    found = [f for f in found if f]
    return (urlsplit(max(found)[1]).hostname or '').removeprefix('www.') or None if found else None


# --- recording -----------------------------------------------------------

class Recorder:
    def __init__(self, db, find=find_site):
        self.db, self.find = db, find
        self.app, self.title, self.row, self.beat = None, '', None, None
        self.off, self.pending = set(), {}     # why nobody counts as present; rows whose site is unknown yet

    def open(self, t):
        if self.off or self.row:
            return
        site = web_app(self.app)
        self.row = self.db.execute('INSERT INTO spans (start, stop, app, site) VALUES (?, ?, ?, ?)',
                                   (int(t), int(t), self.app, site)).lastrowid
        if browser(self.app) and not site:
            self.pending[self.row] = (int(t), self.app, self.title)

    def close(self, t):
        """Ends the current span at t, which may be in the past."""
        if not self.row:
            return
        row, self.row, t = self.row, None, int(t)
        recent = t - 7 * 86400                 # lets the index skip the old rows
        self.db.execute('UPDATE spans SET stop = ? WHERE start > ? AND (stop > ? OR id = ?)', (t, recent, t, row))
        self.db.execute('DELETE FROM spans WHERE start > ? AND stop <= start', (recent,))

    def focus(self, t, app, title):
        title = title if browser(app) and not web_app(app) else ''  # the rest are noise, and private
        if (app, title) != (self.app, self.title):
            self.close(t)
            self.app, self.title = app, title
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
        for row, (start, app, title) in list(self.pending.items()):
            if t - start < 15:                 # browsers take some seconds to write their history
                continue
            site = self.find(app, title)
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

class Wayland:
    """The few messages needed to be told about pauses and locks."""
    EVENTS = {(6, 0): 'idle', (6, 1): 'active', (8, 0): 'locked', (8, 1): 'unlocked'}

    def __init__(self):
        self.sock, self.data = socket.socket(socket.AF_UNIX), b''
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

    def bind(self, names, kind, obj):
        text = kind.encode() + b'\0'
        self.send(2, 0, names[kind], struct.pack('=I', len(text)) + text + b'\0' * (-len(text) % 4), 1, obj)

    def send(self, obj, op, *args):
        body = b''.join(a if isinstance(a, bytes) else struct.pack('=I', a) for a in args)
        self.sock.sendall(struct.pack('=II', obj, (len(body) + 8) << 16 | op) + body)

    def read(self):
        chunk = self.sock.recv(65536)
        if not chunk:
            sys.exit('atdesk: the desktop session ended')
        self.data += chunk
        while len(self.data) >= 8:
            obj, head = struct.unpack_from('=II', self.data)
            if len(self.data) < head >> 16:
                break
            body, self.data = self.data[8:head >> 16], self.data[head >> 16:]
            if (obj, head & 0xffff) == (1, 0):
                sys.exit(f'atdesk: Wayland error {body!r}')
            yield obj, head & 0xffff, body

    def events(self):
        return [self.EVENTS[obj, op] for obj, op, _ in self.read() if (obj, op) in self.EVENTS]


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

    def changes(self):
        chunk = self.sock.recv(65536)
        if not chunk:
            sys.exit('atdesk: the desktop session ended')
        *lines, self.data = (self.data + chunk).split(b'\n')
        for line in lines:
            kind, _, value = line.decode(errors='replace').partition('>>')
            first, _, rest = value.partition(',')
            if kind == 'activewindow':
                self.app, self.title = first, rest
            elif kind == 'activewindowv2':
                self.window = first
                continue
            elif kind == 'windowtitlev2' and first == self.window:
                self.title = rest
            else:
                continue
            yield self.app, self.title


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
    wayland, recorder = Wayland(), Recorder(db)
    # shortcut: apps only on Hyprland, elsewhere just the time; add a class like Hyprland per desktop
    windows = Hyprland() if 'HYPRLAND_INSTANCE_SIGNATURE' in os.environ else None
    if windows:
        recorder.focus(time.time(), windows.app, windows.title)
    recorder.open(time.time())
    recorder.tick(time.time())
    try:
        while True:
            wait = max(0, recorder.beat + BEAT - time.time())
            ready = select.select([s.sock for s in (wayland, windows) if s], [], [], min(wait, BEAT))[0]
            now = time.time()
            if not 0 <= now - recorder.beat < BEAT:
                recorder.tick(now)
            if wayland.sock in ready:
                for event in wayland.events():
                    if event == 'idle':
                        recorder.leave('idle', now - IDLE)
                    elif event == 'locked':
                        recorder.leave('locked', now)
                    else:
                        recorder.back('idle' if event == 'active' else 'locked', now)
            if windows and windows.sock in ready:
                for app, title in windows.changes():
                    recorder.focus(now, app, title)
    finally:
        recorder.close(time.time())
