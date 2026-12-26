#!/usr/bin/python3
"""How long you are really at the computer, and in which apps and sites."""
import json, os, re, select, shutil, signal, subprocess, sys, termios, time, tty
from contextlib import contextmanager
from datetime import date, datetime, timedelta, time as clock
from functools import lru_cache

import watch

SETTINGS = os.path.join(watch.DATA, 'settings.json')
START = date.max           # first day with data; load() sets it
CHOICES = {                # the first one of each is the default
    'day_start': (5, 6, 0, 1, 2, 3, 4),  # 5:00, so that a late night counts on its own day
    'clock': (24, 12),
    'date': ('dmy', 'mdy', 'd/m/y', 'm/d/y', 'iso'),
    'style': ('smooth', 'pixel'),
    'colors': ('theme', 'logo'),
    'big_title': ('off', 'on'),
}
CONFIG = {k: v[0] for k, v in CHOICES.items()} | {'excluded': [], 'excluded_sites': []}
SHORT_BREAK = 900          # shorter pauses do not split a stretch
SPANISH = next((v for k in ('LC_ALL', 'LC_MESSAGES', 'LANG') if (v := os.environ.get(k))), '').startswith('es')
DAYS = ('lun mar mié jue vie sáb dom' if SPANISH else 'Mon Tue Wed Thu Fri Sat Sun').split()
MONTHS = ('enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre' if SPANISH else
          'January February March April May June July August September October November December').split()
TEXTS = {
    'Day': 'Día', 'Week': 'Semana', 'Month': 'Mes',
    'today': 'hoy', 'this week': 'esta semana', 'this month': 'este mes', 'Busiest hour': 'Hora con más uso',
    'First and last use': 'Primera y última vez', 'Longest stretch': 'Rato seguido más largo',
    'Daily average': 'Media al día', 'vs. previous day': 'Frente al día anterior',
    'vs. previous week': 'Frente a la semana anterior', 'vs. previous month': 'Frente al mes anterior',
    '{} more': '{} más', '{} less': '{} menos', '{} a day': '{} al día', 'same': 'igual',
    'Minutes in each hour': 'Minutos en cada hora', 'day': 'día', 'week': 'semana', 'month': 'mes',
    'Average day: minutes in each hour': 'Un día medio: minutos en cada hora',
    'Apps': 'Aplicaciones', 'Sites': 'Webs', 'Other': 'Otras', 'No window': 'Sin ventana', 'apps': 'apps', 'sites': 'webs', 'search': 'buscar', 'done': 'listo',
    'clear': 'borrar', 'open': 'abrir', 'Nothing found': 'No hay nada con ese texto', 'Sites that count': 'Webs que cuentan',
    'Nothing recorded here yet': 'Aquí no hay nada apuntado todavía',
    'not recording: systemctl --user start atdesk': 'no está apuntando: systemctl --user start atdesk',
    'move': 'mover', 'quit': 'salir', 'Apps and sites are recorded since {}': 'Las apps y webs se apuntan desde el {}',
    'Style': 'Estilo', 'Smooth': 'Liso', 'Pixel': 'Píxel', 'Colours': 'Colores', 'Theme': 'Los del tema', 'Logo': 'Los del logo',
    'Big title': 'Título grande', 'On': 'Sí', 'Off': 'No', 'Settings': 'Ajustes', 'Day starts at': 'El día empieza a las', 'Clock': 'Reloj', 'Date format': 'Formato de fecha',
    '24 hours': '24 horas', 'Apps that count': 'Aplicaciones que cuentan', 'choose': 'elegir', 'change': 'cambiar',
    'Time in what you switch off is left out of everything. Nothing is deleted.':
        'El tiempo en lo que apagues no cuenta en ningún sitio. No se borra nada.',
}
HELP = '''atdesk: how long you are really at the computer, and in which apps and sites

  atdesk                  this week
  atdesk day|week|month   start in that view
  atdesk --settings       start of the day, clock, dates, what does not count
  atdesk --help           this text
  atdesk watch            record; the atdesk.service unit already does it

`usage` is the same command.

Keys
  ← →  h l   previous, next         d w m   day, week, month
  ↑ ↓  j k   choose in the lists    t       today
  enter      open: a browser's sites, or a site in your default browser
  a          only apps and sites    /       search apps and sites
  b          open every browser     q       quit

The mouse works too: a click opens the same things.'''
AYUDA = '''atdesk: cuánto tiempo pasas de verdad frente al ordenador, y en qué apps y webs

  atdesk                  esta semana
  atdesk day|week|month   empezar por día, semana o mes
  atdesk --settings       inicio del día, reloj, fechas y lo que no cuenta
  atdesk --help           este texto
  atdesk watch            apuntar; ya lo hace el servicio atdesk.service

`usage` es el mismo comando.

Teclas
  ← →  h l   anterior, siguiente    d s m   día, semana, mes
  ↑ ↓  j k   elegir en las listas   t       hoy
  enter      abrir: las webs de un navegador, o una web en el tuyo
  a          solo apps y webs       /       buscar apps y webs
  b          abrir los navegadores  q       salir

También va con el ratón: un clic abre lo mismo.'''
COLORS = {}                # what the terminal says: 10 is the text, 11 the background and 4;4 the main colour
LOGO = {'10': [255, 246, 220], '11': [18, 40, 63], '4;4': [116, 240, 173]}  # its case, its screen and its clock
PAINT = '\x1b]10;#fff6dc\x1b\\\x1b]11;#12283f\x1b\\'     # the same text and background for the whole window
UNPAINT = '\x1b]110\x1b\\\x1b]111\x1b\\'                 # back to the terminal's own
ASK = '\x1b]10;?\x1b\\\x1b]11;?\x1b\\\x1b]4;4;?\x1b\\'
RESET, BOLD = '\x1b[0m', '\x1b[1m'
DIM = ACCENT = TRACK = CHIP = PEAK = ''


# --- data ---------------------------------------------------------------

def day_of(t):
    return (datetime.fromtimestamp(t) - timedelta(hours=CONFIG['day_start'])).date()


def day_start(d):
    return datetime.combine(d, clock(CONFIG['day_start'])).timestamp()


def split_days(spans):
    days = {}
    for a, z in spans:
        while a < z:
            d = day_of(a)
            end = min(z, day_start(d + timedelta(1)))
            days.setdefault(d, []).append([a, end])
            a = end
    return days


def total(spans):
    return sum(z - a for a, z in spans)


def read_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path) as f:
        try:
            return json.load(f)
        except ValueError:
            return default


def write_json(path, data):
    tmp = f'{path}.{os.getpid()}'
    with open(tmp, 'w') as f:
        json.dump(data, f)
    os.replace(tmp, path)


def configure(data):
    """Takes what is valid from settings.json; the rest keeps its default."""
    data = data if isinstance(data, dict) else {}
    for key, options in CHOICES.items():
        CONFIG[key] = data[key] if data.get(key) in options else options[0]
    for key in ('excluded', 'excluded_sites'):
        names = data.get(key)
        CONFIG[key] = [n for n in names if isinstance(n, str)] if isinstance(names, list) else []


def counts(app, site):
    return not app or nice(app) not in CONFIG['excluded'] and site not in CONFIG['excluded_sites']


def load(db):
    """Spans with someone there, whatever the app, except in what does not count."""
    global START
    stretches = []             # start, stop, and the pieces of it that count
    for a, z, app, site in db.execute('SELECT start, stop, app, site FROM spans ORDER BY start'):
        if stretches and a <= stretches[-1][1] + 1:
            stretches[-1][1] = max(z, stretches[-1][1])
        else:
            stretches.append([a, z, []])
        pieces = stretches[-1][2]
        if not counts(app, site):
            continue
        if pieces and a <= pieces[-1][1] + 1:
            pieces[-1][1] = max(z, pieces[-1][1])
        else:
            pieces.append([a, z])
    spans = [p for a, z, pieces in stretches if z - a >= 60 for p in pieces]
    START = day_of(spans[0][0]) if spans else day_of(time.time())
    return spans


def used(db, dates):
    """Seconds per app, per site, and per site in each browser in those days, longest first."""
    a, z = day_start(dates[0]), day_start(dates[-1] + timedelta(1))
    apps, sites, inside = {}, {}, {}
    for app, site, s in db.execute(
            'SELECT app, site, sum(min(stop, ?2) - max(start, ?1)) FROM spans '
            'WHERE start < ?2 AND stop > ?1 AND app IS NOT NULL GROUP BY app, site', (a, z)):
        if not counts(app, site):
            continue
        name, site = nice(app), site or tr('Other')
        apps[name] = apps.get(name, 0) + s
        if watch.browser(app) or watch.web_app(app):
            for group in (sites, inside.setdefault(name, {})):
                group[site] = group.get(site, 0) + s
    rank = lambda group, least: sorted(((n, s) for n, s in group.items() if s >= least), key=lambda x: -x[1])
    return rank(apps, 60), rank(sites, 60), {name: rank(group, 1) for name, group in inside.items()}


def matching(groups, search):
    """What has that text in its name, and the browsers with a site that has it."""
    has = lambda name: search.casefold() in name.casefold()
    apps, sites, inside = groups
    inside = {name: [x for x in group if has(name) or has(x[0])] for name, group in inside.items()}
    return [x for x in apps if has(x[0]) or inside.get(x[0])], [x for x in sites if has(x[0])], inside


def apps_since(db):
    first = db.execute('SELECT min(start) FROM spans WHERE app IS NOT NULL').fetchone()[0]
    return first and day_of(first)


@lru_cache(None)
def nice(app):
    """brave-browser -> Brave, org.mozilla.Thunderbird -> Thunderbird."""
    if watch.web_app(app):
        app = app.split('-')[0]
    app = re.sub(r'^(.+)_\1$', r'\1', app)     # snaps: firefox_firefox
    name = re.sub(r'[-_](browser|stable|desktop)$|[^ -~¡-\uffff]', '', app.rsplit('.', 1)[-1])
    return ' '.join(w[:1].upper() + w[1:] for w in name.split('-')) or tr('No window')


def by_hour(spans):
    hours = [0] * 24
    for a, z in spans:
        while a < z:
            end = min(z, (a // 3600 + 1) * 3600)
            hours[datetime.fromtimestamp(a).hour] += end - a
            a = end
    return hours


# --- periods ------------------------------------------------------------

def period(view, d):
    if view == 'day':
        return [d]
    if view == 'week':
        first = d - timedelta(d.weekday())
        return [first + timedelta(i) for i in range(7)]
    n = (date(d.year + d.month // 12, d.month % 12 + 1, 1) - d.replace(day=1)).days
    return [d.replace(day=i + 1) for i in range(n)]


def counted(dates, today):
    """Days with data; today, still half done, only when there is no other."""
    past = [d for d in dates if START <= d < today]
    return past or [d for d in dates if d == today]


def average(days, dates, today):
    n = counted(dates, today)
    return sum(total(days.get(d, [])) for d in n) / len(n) if n else None


def move(view, d, step, today):
    dates = period(view, d)
    target = dates[-1] + timedelta(1) if step > 0 else dates[0] - timedelta(1)
    if view == 'week':
        target = d + timedelta(7 * step)
    if period(view, target)[-1] < START or period(view, target)[0] > today:
        return d
    return max(START, min(today, target))


# --- drawing --------------------------------------------------------------

def tr(text):
    return TEXTS.get(text, text) if SPANISH else text


def fmt(s):
    if 0 < s < 30:
        return '<1m'
    m = round(s / 60)
    return f'{m // 60}h {m % 60:02}m' if m >= 60 else f'{m}m'


def fmt_time(hour, minute=0):
    if CONFIG['clock'] == 24:
        return f'{hour}:{minute:02}'
    return f'{hour % 12 or 12}:{minute:02} {"AM" if hour < 12 else "PM"}'


def fmt_date(d, long=False):
    month = MONTHS[d.month - 1] if long else MONTHS[d.month - 1][:3]
    return {'dmy': f'{d.day} {month} {d.year}', 'mdy': f'{month} {d.day}, {d.year}', 'd/m/y': f'{d:%d/%m/%Y}',
            'm/d/y': f'{d:%m/%d/%Y}', 'iso': d.isoformat()}[CONFIG['date']]


def set_colors():
    """Shades mixed from the terminal's colours: its own grey (color8) is unreadable in several themes."""
    global DIM, ACCENT, TRACK, CHIP, PEAK
    logo = CONFIG['colors'] == 'logo'
    PEAK = BOLD + '\x1b[38;2;255;226;122m' * logo      # the hands of its clock
    fg, bg, main = ((LOGO if logo else COLORS).get(k) for k in ('10', '11', '4;4'))
    if not (fg and bg and main):               # it does not say: its palette as it is
        DIM, ACCENT, TRACK, CHIP = '\x1b[90m', '\x1b[34m', '\x1b[90m', '\x1b[34;7m'
        return
    code = lambda kind, c: f'\x1b[{kind};2;{c[0]};{c[1]};{c[2]}m'
    mix = lambda share: [round(b + (f - b) * share) for b, f in zip(bg, fg)]
    DIM, TRACK, ACCENT = code(38, mix(.75)), code(38, mix(.25)), code(38, main)
    CHIP = code(48, main) + code(38, bg)


def plain(s):
    return re.sub(r'\x1b\]8;;.*?\x1b\\|\x1b\[[\d;?]*[a-zA-Z]', '', s)


def visible(s):
    return len(plain(s))


def link(target, text):
    """A terminal hyperlink; link_at finds it again under the mouse."""
    return f'\x1b]8;;{target}\x1b\\{text}\x1b]8;;\x1b\\' if target else text


def link_at(drawn, x, y):
    lines, column, target = drawn.split('\r\n'), 0, ''
    for part in re.split(r'(\x1b\]8;;.*?\x1b\\)', lines[y - 1]) if y <= len(lines) else ():
        if part.startswith('\x1b]8;;'):
            target = part[5:-2]
        else:
            column += visible(part)
            if x <= column:
                return target
    return ''


LINK = re.compile(r'\x1b\]8;;([^\x1b]+)\x1b\\(.*?)\x1b\]8;;\x1b\\')


def links(drawn):
    """What can be opened, top to bottom, the left column first: (column, line, target, start, end)."""
    return sorted((visible(line[:m.start()]), y, m[1], *m.span())
                  for y, line in enumerate(drawn.split('\r\n')) for m in LINK.finditer(line))


def highlight(drawn, row):
    _, y, target, start, end = row
    lines = drawn.split('\r\n')
    lines[y] = lines[y][:start] + link(target, CHIP + plain(lines[y][start:end]) + RESET) + lines[y][end:]
    return '\r\n'.join(lines)


def address(site):
    """Sites without a dot (localhost) lost their port, so they cannot be opened."""
    if not re.fullmatch(r'[a-z0-9-]+(\.[a-z0-9-]+)+', site):
        return ''
    return ('http://' if re.fullmatch(r'[\d.]+', site) else 'https://') + site


def pad(s, n, right=False):
    gap = ' ' * max(0, n - visible(s))
    return gap + s if right else s + gap


FONT = dict(zip('ADEGIJKNSTU', zip(*(row.split() for row in (
    '.#. ##. ### ### ### ..# #.# #..# ### ### #.#',
    '#.# #.# #.. #.. .#. ..# #.# ##.# #.. .#. #.#',
    '### #.# ##. #.# .#. ..# ##. #.## ### .#. #.#',
    '#.# #.# #.. #.# .#. #.# #.# #..# ..# .#. #.#',
    '#.# ##. ### ### ### ### #.# #..# ### .#. ###')))))


def heading(text):
    """The name of a screen: one line, or letters three lines high with two pixels in each character."""
    if CONFIG['big_title'] == 'off':
        return ['  ' + BOLD + text + RESET]
    lines = ['  '] * 3
    for c in text.upper():
        rows = [*FONT[c], '....']
        for i in range(3):
            lines[i] += ''.join(' ▄▀█'[(a == '#') * 2 + (b == '#')] for a, b in zip(rows[2 * i], rows[2 * i + 1])) + ' '
    return lines


def bar(share, width):
    if CONFIG['style'] == 'pixel':
        n = min(width, round(share * width)) or (1 if share else 0)
        return ACCENT + '■' * n + TRACK + '■' * (width - n) + RESET
    n = round(min(1, share) * width * 2) or (1 if share else 0)
    body = '━' * (n // 2) + '╸' * (n % 2)
    return ACCENT + body + TRACK + '·' * (width - len(body)) + RESET


def spark(hours, width):
    out = ''
    for i in range(24):
        s = hours[(i + CONFIG['day_start']) % 24]
        level = min(7, round(s / 3600 * 7)) or (1 if s else 0)  # no █: it would touch the row above
        if CONFIG['style'] == 'pixel':
            level = (level + 2) // 3 * 2       # three heights
        out += (ACCENT + ' ▁▂▃▄▅▆▇'[level] if level else TRACK + '·') * width
    return out + RESET


def hour_labels(width):
    line = [' '] * (24 * width + 2)
    for column in range(24):
        hour = (column + CONFIG['day_start']) % 24
        if hour % 3 == 0:
            text = str(hour if CONFIG['clock'] == 24 else hour % 12 or 12)
            if CONFIG['clock'] == 12 and width > 1:
                text += 'a' if hour < 12 else 'p'
            for i, c in enumerate(text):
                line[column * width + i] = c
    return DIM + ''.join(line).rstrip() + RESET


def chart(hours, W, height):
    """Columns of minutes per hour; the busiest one in the text colour."""
    cell = 4 if W >= 101 else 3 if W >= 77 else 2
    top, pixel = max(hours), CONFIG['style'] == 'pixel'
    parts = cell - 1 if pixel else 8           # of each row: small squares, or eighths of its height
    rows = []
    for r in range(height, 0, -1):
        label = {height: '60', (height + 1) // 2: '30'}.get(r, '')
        line = DIM + label.rjust(4) + ' ' + RESET
        for i in range(24):
            s = hours[(i + CONFIG['day_start']) % 24]
            n = min(height * parts, round(s / 3600 * height * parts)) or (1 if s else 0)
            n = max(0, min(parts, n - (r - 1) * parts))
            full = '■' * n if pixel else ' ▁▂▃▄▅▆▇█'[n] * (cell - 1) if n else ''
            color = PEAK if s == top else ACCENT
            line += color + full.ljust(cell - 1) + RESET + ' ' if full else (
                TRACK + ('·' if r == 1 else ' ') * (cell - 1) + RESET + ' ')
        rows.append(line)
    return rows + [' ' * 5 + hour_labels(cell)]


def peak(hours):
    h = max(range(24), key=lambda i: hours[i])
    if not hours[h]:
        return '—'
    first, last = fmt_time(h), fmt_time((h + 1) % 24)
    if CONFIG['clock'] == 12:  # 1–2 PM, 11 AM–12 PM
        first, last = first.replace(':00', ''), last.replace(':00', '')
        first = first[:-3] if first[-2:] == last[-2:] else first
    return f'{first}–{last}'


def stats(items, W):
    out, used = [], W
    for k, v in items:
        w = max(len(k), len(v))
        if used + w > W:       # does not fit: new row
            out += ([''] if out else []) + ['  ', '  ']
            used = 2
        out[-2] += ' ' * (used - visible(out[-2])) + DIM + k + RESET
        out[-1] += ' ' * (used - visible(out[-1])) + BOLD + v + RESET
        used += w + 4
    return out


def title(view, dates):
    a, z = dates[0], dates[-1]
    if view == 'day':
        return f'{DAYS[a.weekday()]} {fmt_date(a, True)}'
    if view == 'month':
        return f'{MONTHS[a.month - 1]} {a.year}'
    first, last = MONTHS[a.month - 1][:3], MONTHS[z.month - 1][:3]
    if CONFIG['date'] == 'dmy':
        return f'{a.day}{"" if first == last else " " + first} – {fmt_date(z)}'
    if CONFIG['date'] == 'mdy':
        return f'{first} {a.day} – {"" if first == last else last + " "}{z.day}, {z.year}'
    return f'{fmt_date(a)} – {fmt_date(z)}'


def compare(view, days, d, today):
    dates = period(view, d)
    if view == 'day' and d == today:
        return None            # half a day: comparing it would mislead
    before = period(view, dates[0] - timedelta(1))
    now, prev = average(days, dates, today), average(days, before, today)
    if now is None or prev is None or before[-1] < START:
        return None
    diff = round((now - prev) / 60) * 60
    if not diff:
        return tr('same')
    text = tr('{} more' if diff > 0 else '{} less').format(fmt(abs(diff)))
    return text if view == 'day' else tr('{} a day').format(text)


def lists(groups, W, count, room, opened=()):
    """The most used first: apps on the left, sites on the right."""
    apps, sites, inside = groups
    half = (W - 6) // 2
    label = min(26, half - 19)
    short = lambda name, n: name if len(name) <= n else name[:n - 1] + '…'
    time_cell = lambda s: f' {BOLD}{fmt(s):>8}{RESET}'

    def row(i, name, s, top, target):
        text = f'{DIM}{i:>2}{RESET} {pad(short(name, label), label)} {bar(s / top, half - label - 13)}'
        return link(target, text + time_cell(s))

    left, right = [DIM + tr('Apps') + RESET], [DIM + tr('Sites') + RESET]
    for i, (name, s) in enumerate(apps[:count], 1):
        mark = ('▾ ' if name in opened else '▸ ') if name in inside else '  '
        left.append(row(i, mark + name, s, apps[0][1], f'open:{name}' if name in inside else ''))
        for site, s in inside[name][:count] if name in inside and name in opened else ():
            left.append(link(address(site), ' ' * 8 + pad(short(site, half - 17), half - 17) + time_cell(s)))
    for i, (site, s) in enumerate(sites[:count], 1):
        right.append(row(i, site, s, sites[0][1], address(site)))
    left, right = [column[:room] if column[1:] else column + [DIM + ' —' + RESET] for column in (left, right)]
    return ['  ' + pad(left[i] if i < len(left) else '', half + 4) + (right[i] if i < len(right) else '')
            for i in range(max(len(left), len(right)))]


def render(days, view, d, today, cols, rows, groups=((), (), {}), since=None, only_lists=False, opened=(), search=''):
    W = min(cols - 2, 104)
    dates = period(view, d)
    seen = [x for x in dates if START <= x <= today]
    hours = [0] * 24
    for x in seen:
        hours = [a + b for a, b in zip(hours, by_hour(days.get(x, [])))]
    whole = sum(total(days.get(x, [])) for x in seen)

    tabs = ''.join((CHIP + BOLD if k == view else DIM) + f' {tr(k.capitalize())} ' + RESET + ' '
                   for k in ('day', 'week', 'month'))
    name, *more = heading('atdesk')
    gap = [''] * (not more or rows >= 28)      # in a short window the big letters go closer
    out = [*gap, pad(name, W - visible(tabs)) + tabs, *more, *gap]
    back = '‹' if move(view, d, -1, today) != d else ' '
    forth = '›' if move(view, d, 1, today) != d else ' '
    current = tr({'day': 'today', 'week': 'this week', 'month': 'this month'}[view]) if today in dates else ''
    out += [f'  {ACCENT}{back}{RESET}  {BOLD}{title(view, dates)}{RESET}  {ACCENT}{forth}{RESET}   {DIM}{current}{RESET}', '']

    diff = compare(view, days, d, today)

    def with_lists(out, most=10):
        room = rows - len(out) - 4
        if any(groups) and room > 0:
            return out + ['', *lists(groups, W, most, room + 1, opened)]
        note = tr('Nothing recorded here yet')
        if since and dates[-1] < since:
            note = tr('Apps and sites are recorded since {}').format(fmt_date(since))
        elif search:
            note = tr('Nothing found')
        return out + ['', '  ' + DIM + note + RESET] if room > 0 else out

    if only_lists:
        return with_lists(out[:-1], rows)
    if view == 'day':
        spans = []
        for a, z in days.get(d, []):
            if spans and a - spans[-1][1] < SHORT_BREAK:
                spans[-1][1] = z
            else:
                spans.append([a, z])
        items = [('Total', fmt(whole)), (tr('Busiest hour'), peak(hours))]
        if spans:
            hm = lambda t: fmt_time(datetime.fromtimestamp(t).hour, datetime.fromtimestamp(t).minute)
            a, z = max(spans, key=lambda s: s[1] - s[0])
            items += [(tr('First and last use'), f'{hm(spans[0][0])} – {hm(spans[-1][1])}'),
                      (tr('Longest stretch'), f'{fmt(z - a)} ({hm(a)}–{hm(z)})')]
        if diff:
            items.append((tr('vs. previous day'), diff))
        out += stats(items, W) + ['', '  ' + DIM + tr('Minutes in each hour') + RESET, '']
        return with_lists(out + chart(hours, W, max(4, min(8, rows - len(out) - 9))))  # room for the lists

    items = [('Total', fmt(whole)), (tr('Daily average'), fmt(average(days, dates, today) or 0)),
             (tr('Busiest hour'), peak(hours))]
    if diff:
        items.append((tr(f'vs. previous {view}'), diff))
    out += stats(items, W) + ['']
    most = max([total(days.get(x, [])) for x in seen] + [8 * 3600])

    if view == 'week':
        width = 2 if W >= 88 else 1
        room = min(24, W - 24 * width - 21)
        out.append(' ' * 10 + hour_labels(width))
        for x in dates:
            name = f'{DAYS[x.weekday()]} {x.day:>2}'
            name = pad((BOLD if x == today else DIM) + name + RESET, 8)
            if x not in seen:
                out.append('  ' + name + TRACK + '·' * 24 * width + RESET)
                continue
            s = total(days.get(x, []))
            out.append(f'  {name}{spark(by_hour(days.get(x, [])), width)}  {bar(s / most, room)} {BOLD}{fmt(s):>7}{RESET}')
    else:
        cell = min(12, (W - 12) // 7)
        out.append('  ' + DIM + ''.join(f'{n:<{cell}}' for n in DAYS) + tr('week') + RESET)
        week = [None] * dates[0].weekday() + dates
        for i in range(0, len(week), 7):
            line1 = line2 = '  '
            for x in week[i:i + 7]:
                if x is None or x not in seen:
                    line1 += pad(f'{TRACK}{x.day if x else "":>2}{RESET}', cell)
                    line2 += ' ' * cell
                    continue
                s = total(days.get(x, []))
                num = (CHIP if x == today else DIM) + f'{x.day:>2}' + RESET
                line1 += pad(f'{num} {bar(s / most, cell - 5)}', cell)
                line2 += pad('   ' + (fmt(s) if cell > 10 or s < 3570 else fmt(s).replace('h ', 'h')[:-1]), cell)
            sums = sum(total(days.get(x, [])) for x in week[i:i + 7] if x in seen)
            line1 = pad(line1, 2 + cell * 7)
            line2 = pad(line2, 2 + cell * 7) + (BOLD + fmt(sums) + RESET if sums else '')
            out += [line1, line2]

    height = min(6, rows - len(out) - 12)  # the lists come first
    if height >= 3:            # no room, no loss: the rows already tell when
        n = len(counted(dates, today)) if today not in dates else len(seen)
        out += ['', '  ' + DIM + tr('Average day: minutes in each hour') + RESET, '']
        out += chart([h / max(1, n) for h in hours], W, height)
    return with_lists(out)


def frame(lines, keys, cols, rows):
    left = ' ' * max(0, (cols - 104) // 2)
    foot = '  ' + '  '.join(f'{BOLD}{k}{RESET} {DIM}{tr(v)}{RESET}' for k, v in keys)
    return '\x1b[H' + '\x1b[K\r\n'.join([left + x for x in (lines + [''] * 2)[:rows - 1]] + [left + foot]) + '\x1b[K\x1b[J'


def screen(days, view, d, today, cols, rows, groups=((), (), {}), since=None, only_lists=False, opened=(),
           recording=True, search='', typing=False):
    out = render(days, view, d, today, cols, rows, groups, since, only_lists, opened, search)
    under = next(i for i, line in enumerate(out, 1) if title(view, period(view, d)) in line)     # the date
    if not recording:
        out[under] = '  ' + ACCENT + tr('not recording: systemctl --user start atdesk') + RESET
    keys = [('←→', 'move'), ('↑↓ ↵', 'open'), ('d', 'day'), ('s' if SPANISH else 'w', 'week'), ('m', 'month'),
            ('t', 'today'), ('a', 'apps'), ('/', 'search'), ('q', 'quit')]
    if search or typing:
        out[under:under] = ['', search_box(search, typing)]
        keys = SEARCHING if typing else [('esc', 'clear')] + keys[:6] + keys[-1:]
    return frame(out, keys, cols, rows)


SEARCHING = [('enter', 'done'), ('esc', 'clear')]


def search_box(search, typing):
    return f'  {ACCENT}/{RESET} {BOLD}{search}{RESET}{ACCENT if typing else TRACK}▏{RESET}'


def settings_screen(items, at, cols, rows, search='', typing=False):
    values = {'day_start': (tr('Day starts at'), fmt_time(CONFIG['day_start'])),
              'clock': (tr('Clock'), tr('24 hours') if CONFIG['clock'] == 24 else 'AM / PM'),
              'date': (tr('Date format'), fmt_date(date(2026, 12, 26))),
              'style': (tr('Style'), tr(CONFIG['style'].capitalize())),
              'colors': (tr('Colours'), tr(CONFIG['colors'].capitalize())),
              'big_title': (tr('Big title'), tr(CONFIG['big_title'].capitalize()))}
    heads = {'excluded': tr('Apps that count'), 'excluded_sites': tr('Sites that count')}
    on, off = '■□' if CONFIG['style'] == 'pixel' else '●○'
    body, chosen, before = [], 0, None
    for i, (key, name) in enumerate(items):
        if key != before and key in heads:
            body += [''] * bool(body) + ['  ' + heads[key]]
        if i == at:
            chosen = len(body)
        if key in values:
            text = pad(values[key][0], 24) + BOLD + values[key][1]
        else:
            text = DIM + off + ' ' + name if name in CONFIG[key] else ACCENT + on + ' ' + RESET + name
        body.append(link(f'item:{i}', f'  {ACCENT}{"›" if i == at else " "}{RESET} {text}{RESET}'))
        before = key
    out = ['', *heading(tr('Settings')),
           '  ' + DIM + tr('Time in what you switch off is left out of everything. Nothing is deleted.') + RESET,
           search_box(search, typing) if search or typing else '']
    room = max(1, rows - len(out) - 2)
    first = max(0, min(chosen - room // 2, len(body) - room))
    keys = [('↑ ↓', 'choose'), ('← →', 'change')] + (SEARCHING if typing else [('/', 'search'), ('q', 'quit')])
    return frame(out + (body[first:first + room] or ['  ' + DIM + tr('Nothing found') + RESET]), keys, cols, rows)


# --- terminal ------------------------------------------------------------

def listen(data):
    """Keeps the colours among what the terminal sends and gives back the rest: keys and clicks."""
    for which, *rgb in re.findall(r'\x1b\](10|11|4;4);rgba?:(\w+)/(\w+)/(\w+)', data):
        COLORS[which] = [int(c, 16) * 255 // (16 ** len(c) - 1) for c in rgb]
    return re.sub(r'\x1b\][^\x07\x1b]*(\x07|\x1b\\)', '', data)


@contextmanager
def terminal():
    """Full screen; gives a function that draws a frame and waits a second for keys and clicks."""
    fd, drawn, painted = sys.stdin.fileno(), None, False
    before = termios.tcgetattr(fd)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    def write(text):
        sys.stdout.write(text)
        sys.stdout.flush()

    def read():
        data = ''
        while not data or re.search(r'\x1b\][^\x07\x1b]*\x1b?$', data):    # an answer cut in half
            more = os.read(fd, 1024).decode(errors='ignore')
            if not more:       # the terminal is gone
                raise KeyboardInterrupt
            data += more
        return listen(data)

    def show(new):
        nonlocal drawn, painted
        logo = CONFIG['colors'] == 'logo'
        if logo != painted:
            write(PAINT if logo else UNPAINT)
            painted = logo
        if new != drawn:
            # GNOME's terminals underline every link, and here clicks are ours anyway
            write(re.sub(r'\x1b\]8;;.*?\x1b\\', '', new) if 'VTE_VERSION' in os.environ else new)
            drawn = new
        known, data = dict(COLORS), ''
        while not data and known == COLORS:
            if not select.select([fd], [], [], 1)[0]:
                if not logo:   # it would answer with ours
                    write(ASK)     # the theme may have changed
                return []
            data = read()
        names, found = {'A': 'up', 'B': 'down', 'C': 'right', 'D': 'left'}, []
        for key in re.findall(r'\x1b\[<[\d;]+[Mm]|\x1b[\[O][A-Z]|.', data, re.S):
            if key.startswith('\x1b[<'):
                button, x, y = map(int, key[3:-1].split(';'))
                if button == 0 and key[-1] == 'M':
                    found.append(link_at(drawn, x, y))
            else:
                found.append(names.get(key[-1], '') if len(key) == 3 else 'esc' if key == '\x1b' else key)
        return found

    try:
        tty.setcbreak(fd)
        write('\x1b[?1049h\x1b[?25l\x1b[?7l\x1b[?1000h\x1b[?1006h' + ASK)       # and report clicks
        while len(COLORS) < 3 and select.select([fd], [], [], .3)[0]:
            read()
        yield show
    except KeyboardInterrupt:
        pass
    finally:
        write(UNPAINT * painted + '\x1b[?1006l\x1b[?1000l\x1b[?7h\x1b[?25h\x1b[?1049l')
        termios.tcsetattr(fd, termios.TCSADRAIN, before)


MOVE = {'h': 'left', 'j': 'down', 'k': 'up', 'l': 'right'}   # as in vim


def edit(search, key):
    """The search after that key, and whether it is still being typed."""
    if key == 'esc':
        return '', False
    if key in ('\n', '\r'):
        return search, False
    if key in ('\x7f', '\b'):
        return search[:-1], True
    return search + key * key.isprintable(), True


def open_site(url):
    try:
        subprocess.Popen(['xdg-open', url], start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass                   # no xdg-open: nothing to open it with


def browse(view):
    db, seen, loaded, only_lists, opened, d, today = watch.connect(), None, 0, False, set(), None, None
    search, typing, chosen = '', False, None
    with terminal() as show:
        while True:
            config = read_json(SETTINGS, {})
            if config != seen or time.time() - loaded > 60:   # also when changed from another window
                configure(config)
                days = split_days(load(db))
                seen, loaded = config, time.time()
            was, today = today, day_of(time.time())
            d = today if d in (None, was) else max(START, min(today, d))
            set_colors()
            groups = matching(used(db, period(view, d)), search)
            drawn = screen(days, view, d, today, *shutil.get_terminal_size(), groups, apps_since(db), only_lists, opened,
                           watch.recording(), search, typing)
            rows = links(drawn)
            chosen = min(chosen, len(rows) - 1) if rows and chosen is not None else None
            for key in show(drawn if chosen is None else highlight(drawn, rows[chosen])):
                if typing and len(key) == 1 or (search or typing) and key == 'esc':
                    search, typing = edit(search, key)
                    chosen = 0 if key in ('\n', '\r') else None
                    continue
                key = MOVE.get(key, key)
                if key in ('\n', '\r') and chosen is not None:
                    key = rows[chosen][2]
                if key in ('q', 'esc'):
                    return
                elif key == '/':
                    only_lists = typing = True
                elif key in ('left', 'right'):
                    d, chosen = move(view, d, 1 if key == 'right' else -1, today), None
                elif key in ('up', 'down') and rows:
                    chosen = 0 if chosen is None else max(0, min(len(rows) - 1, chosen + (1 if key == 'down' else -1)))
                elif key in ('d', 'w', 's', 'm'):
                    view, chosen = {'d': 'day', 'w': 'week', 's': 'week', 'm': 'month'}[key], None
                elif key == 't':
                    d, chosen = today, None
                elif key == 'a':
                    only_lists = not only_lists
                elif key == 'b':
                    opened = set() if opened else set(groups[2])
                elif key.startswith('open:'):
                    opened ^= {key[5:]}
                elif key.startswith('http'):
                    open_site(key)


def change(item, step):
    """Moves that setting, or switches that app or site on or off, and saves."""
    key, name = item
    if name is None:
        options = sorted(CHOICES[key]) if key == 'day_start' else CHOICES[key]
        CONFIG[key] = options[(options.index(CONFIG[key]) + step) % len(options)]
    else:
        CONFIG[key] = [n for n in CONFIG[key] if n != name] + [name] * (name not in CONFIG[key])
    write_json(SETTINGS, CONFIG)


def settings():
    most = lambda column: [name for name, in watch.connect().execute(
        f"SELECT {column} FROM spans WHERE {column} != '' GROUP BY {column} ORDER BY sum(stop - start) DESC")]
    every = [('excluded', n) for n in dict.fromkeys([nice(app) for app in most('app')] + CONFIG['excluded'])]
    every += [('excluded_sites', n) for n in dict.fromkeys(most('site') + CONFIG['excluded_sites'])]
    at, search, typing = 0, '', False

    def matches():
        found = [x for x in every if search.casefold() in x[1].casefold()]
        return found if search else [(key, None) for key in CHOICES] + found

    with terminal() as show:
        while True:
            set_colors()
            at = max(0, min(at, len(matches()) - 1))
            for key in show(settings_screen(matches(), at, *shutil.get_terminal_size(), search, typing)):
                if typing and len(key) == 1 or (search or typing) and key == 'esc':
                    search, typing = edit(search, key)
                    at = 0
                    continue
                key, items = MOVE.get(key, key), matches()
                if key in ('q', 'esc'):
                    return
                if key == '/':
                    typing = True
                elif key in ('up', 'down'):
                    at = max(0, min(len(items) - 1, at + (1 if key == 'down' else -1)))
                elif key.startswith('item:'):
                    at = int(key[5:])
                    change(items[at], 1)
                elif key in ('left', 'right', ' ', '\n', '\r') and items:
                    change(items[at], -1 if key == 'left' else 1)


def main():
    arg = (sys.argv[1:] or ['week'])[0].lstrip('-')
    configure(read_json(SETTINGS, {}))
    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if arg == 'watch':
        watch.run()
    elif arg == 'settings' and interactive:
        settings()
    elif arg not in ('day', 'week', 'month'):
        print(AYUDA if SPANISH else HELP)
        sys.exit(0 if arg in ('h', 'help') else 2)
    elif interactive:
        browse(arg)
    else:
        db, today = watch.connect(), day_of(time.time())
        days = split_days(load(db))
        text = '\n'.join(render(days, arg, today, today, 100, 60, used(db, period(arg, today)), apps_since(db)))
        print(plain(text))


if __name__ == '__main__':
    main()
