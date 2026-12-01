#!/usr/bin/env python3
"""«Зачётка»: напоминания в Telegram о проверках за 7, 3 и 1 день.

Берёт снимок ближайших проверок (calR), который сохраняет приложение в прогрессе:
  /srv/zachetka-data/state/progress.json
Токен и адрес API — из /home/serhio/bots/secrets.env (ZCH_BOT_TOKEN, TG_API, по желанию ZCH_CHAT).
Если ZCH_CHAT не задан, chat id берётся из state.json бота.
Запуск: zremind.py        — обычная проверка (раз в день по таймеру)
        zremind.py test   — пробное сообщение со списком ближайших проверок
"""
import json, os, sys, datetime, urllib.request, urllib.parse

PROG = os.environ.get("ZCH_PROG", "/srv/zachetka-data/state/progress.json")
SECRETS = os.environ.get("BOTS_SECRETS", "/home/serhio/bots/secrets.env")
BOTSTATE = os.environ.get("ZCH_STATE", "/home/serhio/bots/zachetka_bot/state.json")
MEMO = os.environ.get("ZCH_REMIND", "/srv/zachetka-data/remind-state.json")
URL = os.environ.get("ZCH_URL", "http://100.109.196.82/")


def secrets():
    e = {}
    try:
        for line in open(SECRETS, encoding="utf-8"):
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                e[k.strip().replace("export ", "")] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return e


def chats(e):
    if e.get("ZCH_CHAT"):
        return [e["ZCH_CHAT"]]
    found = []
    def walk(x, key=""):
        if isinstance(x, dict):
            for k, v in x.items():
                if k.lstrip("-").isdigit() and len(k.lstrip("-")) >= 5:
                    found.append(k)
                walk(v, k)
        elif isinstance(x, list):
            for v in x: walk(v, key)
        elif isinstance(x, int) and ("chat" in key.lower() or key.lower() in ("owner", "admin", "user_id")) and abs(x) >= 10000:
            found.append(str(x))
    try:
        walk(json.load(open(BOTSTATE, encoding="utf-8")))
    except Exception:
        pass
    out = []
    for c in found:
        if c not in out: out.append(c)
    return out


def send(e, chat, text):
    """Как у бота: http.client к TG_API (посредник), JSON, несколько попыток — рукопожатие бывает медленным."""
    import http.client, time
    tok = e.get("ZCH_BOT_TOKEN")
    api = (e.get("TG_API") or "https://api.telegram.org").rstrip("/")
    u = urllib.parse.urlparse(api)
    path = u.path.rstrip("/") + f"/bot{tok}/sendMessage"
    body = json.dumps({"chat_id": chat, "text": text, "disable_web_page_preview": True}).encode()
    last = None
    for attempt in range(5):
        try:
            cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
            c = cls(u.netloc, timeout=20)
            c.request("POST", path, body, {"Content-Type": "application/json"})
            r = c.getresponse(); data = r.read(); c.close()
            if r.status == 200: return
            last = f"HTTP {r.status}: {data[:200]!r}"
        except Exception as ex:
            last = repr(ex)
        time.sleep(5 * (attempt + 1))
    raise SystemExit("не удалось отправить в Telegram: " + str(last))


def when(d):
    if d == 0: return "сегодня"
    if d == 1: return "завтра"
    w = "день" if d % 10 == 1 and d % 100 != 11 else "дня" if 2 <= d % 10 <= 4 and not 12 <= d % 100 <= 14 else "дней"
    return f"через {d} {w}"


def main():
    test = len(sys.argv) > 1 and sys.argv[1] == "test"
    e = secrets()
    if not e.get("ZCH_BOT_TOKEN"): sys.exit("нет ZCH_BOT_TOKEN в " + SECRETS)
    cs = chats(e)
    if not cs: sys.exit("не нашёл chat id: добавьте строку ZCH_CHAT=<ваш id> в " + SECRETS)
    try:
        cal = json.load(open(PROG, encoding="utf-8")).get("calR") or {}
    except Exception:
        cal = {}
    try:
        memo = json.load(open(MEMO, encoding="utf-8"))
    except Exception:
        memo = {}
    today = datetime.date.today()
    items = []
    for key, ev in cal.items():
        try: d = (datetime.date.fromisoformat(ev["date"]) - today).days
        except Exception: continue
        if d >= 0: items.append((d, key, ev))
    items.sort()
    lines = []
    for d, key, ev in items:
        if not test and (d not in (7, 3, 1) or f"{key}:{d}" in memo): continue
        dt = datetime.date.fromisoformat(ev["date"]).strftime("%d.%m")
        s = f"📅 {ev.get('title', 'Проверка')} — {when(d)} ({dt})\nГотовность: {ev.get('r', 0)}%"
        if ev.get("what"): s += "\n" + ev["what"]
        lines.append(s)
        if not test: memo[f"{key}:{d}"] = today.isoformat()
        if test and len(lines) >= 5: break
    if not lines:
        if not test:
            print("сегодня напоминаний нет"); return
        lines = ["Напоминания подключены. Список проверок появится, когда «Зачётка» сохранит прогресс после обновления: откройте её и ответьте на любой вопрос."]
    head = "🔔 Тест напоминаний «Зачётки»\n\n" if test else ""
    text = head + "\n\n".join(lines) + f"\n\nОткрыть «Зачётку»: {URL}"
    for c in cs: send(e, c, text)
    if not test:
        tmp = MEMO + ".tmp"; json.dump(memo, open(tmp, "w", encoding="utf-8")); os.replace(tmp, MEMO)
    print("отправлено:", len(lines), "→", ", ".join(cs))


if __name__ == "__main__":
    main()
