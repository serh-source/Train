#!/usr/bin/env python3
"""Зачётка: общий прогресс для телефона и ноутбука + напоминания в Telegram.

Запуск:
  zsync.py serve            — HTTP на 127.0.0.1:8790, Caddy проксирует /api/* сюда
  zsync.py remind           — раз в день: напоминание о проверках за 7, 3 и 1 день
Данные: /var/lib/zachetka-sync/progress.json (+ ежедневные копии в backup/, 30 штук).
Настройки Telegram: /etc/zachetka-sync.env (ZBOT_TOKEN, ZBOT_CHAT, TG_API).
"""
import json, os, sys, time, glob, datetime, threading, urllib.request, urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

DATA = os.environ.get('ZSYNC_DIR', '/var/lib/zachetka-sync')
FILE = os.path.join(DATA, 'progress.json')
LOCK = threading.Lock()
MAX = 20 * 1024 * 1024


def load():
    try:
        with open(FILE, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def merge(a, b):
    """То же правило, что в приложении: вопросы — у кого больше ответов, остальное — более свежая версия."""
    if not isinstance(b, dict): return a
    if not isinstance(a, dict): return b
    newer, older = (a, b) if (a.get('at') or 0) >= (b.get('at') or 0) else (b, a)
    m = dict(older); m.update(newer)
    q = {}
    for src in (older.get('q') or {}, newer.get('q') or {}):
        for k, r in src.items():
            if not r: continue
            o = q.get(k)
            if o is None or (r.get('s') or 0) > (o.get('s') or 0) or ((r.get('s') or 0) == (o.get('s') or 0) and (r.get('t') or 0) >= (o.get('t') or 0)):
                q[k] = r
    m['q'] = q
    hist = {}
    for src in (older.get('hist') or {}, newer.get('hist') or {}):
        for k, v in src.items():
            try: hist[k] = max(hist.get(k, 0), float(v))
            except Exception: pass
    m['hist'] = hist
    m['at'] = max(a.get('at') or 0, b.get('at') or 0)
    return m


def save(prog):
    os.makedirs(os.path.join(DATA, 'backup'), exist_ok=True)
    tmp = FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(prog, f, ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, FILE)
    day = os.path.join(DATA, 'backup', 'progress-' + datetime.date.today().isoformat() + '.json')
    if not os.path.exists(day):
        with open(day, 'w', encoding='utf-8') as f:
            json.dump(prog, f, ensure_ascii=False, separators=(',', ':'))
        for old in sorted(glob.glob(os.path.join(DATA, 'backup', 'progress-*.json')))[:-30]:
            os.remove(old)


class H(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(b)))
        self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        if not self.path.split('?')[0].endswith('/api/progress'): return self._send(404, {'error': 'not found'})
        with LOCK: p = load()
        self._send(200, {'prog': p})

    def do_PUT(self):
        if not self.path.split('?')[0].endswith('/api/progress'): return self._send(404, {'error': 'not found'})
        n = int(self.headers.get('Content-Length') or 0)
        if n <= 0 or n > MAX: return self._send(413, {'error': 'size'})
        try:
            body = json.loads(self.rfile.read(n))
            inc = body['prog']; assert isinstance(inc, dict) and isinstance(inc.get('q', {}), dict)
        except Exception:
            return self._send(400, {'error': 'bad json'})
        with LOCK:
            m = merge(load(), inc); save(m)
        self._send(200, {'prog': m})
    do_POST = do_PUT

    def log_message(self, *a): pass


def env():
    e = {}
    try:
        for line in open('/etc/zachetka-sync.env', encoding='utf-8'):
            if '=' in line and not line.strip().startswith('#'):
                k, v = line.strip().split('=', 1); e[k.strip()] = v.strip().strip('"')
    except Exception:
        pass
    return e


def remind():
    e = env(); tok, chat = e.get('ZBOT_TOKEN'), e.get('ZBOT_CHAT')
    api = (e.get('TG_API') or 'https://api.telegram.org').rstrip('/')
    if not tok or not chat: print('нет ZBOT_TOKEN/ZBOT_CHAT'); return
    p = load() or {}
    today = datetime.date.today()
    sent = p.get('_reminded') or {}
    lines = []
    for key, ev in sorted((p.get('calR') or {}).items(), key=lambda x: x[1].get('date', '')):
        try: d = (datetime.date.fromisoformat(ev['date']) - today).days
        except Exception: continue
        if d not in (7, 3, 1): continue
        tag = f'{key}:{d}'
        if tag in sent: continue
        when = 'завтра' if d == 1 else f'через {d} ' + ('дня' if d == 3 else 'дней')
        dt = datetime.date.fromisoformat(ev['date']).strftime('%d.%m')
        s = f"📅 {ev.get('title', 'Проверка')} — {when} ({dt})\nГотовность: {ev.get('r', 0)}%"
        if ev.get('what'): s += f"\n{ev['what']}"
        lines.append(s); sent[tag] = today.isoformat()
    if not lines: print('сегодня напоминаний нет'); return
    url = e.get('ZACH_URL', '')
    text = '\n\n'.join(lines) + (f'\n\nОткрыть «Зачётку»: {url}' if url else '')
    data = urllib.parse.urlencode({'chat_id': chat, 'text': text}).encode()
    urllib.request.urlopen(f'{api}/bot{tok}/sendMessage', data=data, timeout=30).read()
    with LOCK:
        p2 = load() or {}; p2['_reminded'] = sent; save(p2)
    print('отправлено:', len(lines))


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'serve'
    if cmd == 'remind': remind()
    else:
        os.makedirs(DATA, exist_ok=True)
        ThreadingHTTPServer(('127.0.0.1', int(os.environ.get('ZSYNC_PORT', '8790'))), H).serve_forever()
