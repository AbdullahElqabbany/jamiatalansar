"""Watches Matrix rooms and emails new announcements to subscribers. See README.md."""
import hashlib, html, json, os, re, secrets, smtplib, sqlite3, sys, threading, time
import urllib.error, urllib.parse, urllib.request
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

env = os.environ.get
NAME = env("SITE_NAME", "Zawiya Announcements")
URL = env("SITE_URL", "http://localhost:8000").rstrip("/")
MATRIX = env("MATRIX_URL", "https://matrix.zawiya.one").rstrip("/")
ROOMS = env("ROOMS", "#zawiya-notices-public:matrix.zawiya.one #zawiya-broadcasts:matrix.zawiya.one").split()
ADMIN = env("ADMIN_EMAIL", "")
HOLD = int(env("HOLD_SECONDS", "300"))  # wait for quick edits and follow-up posts before emailing
POLL = int(env("POLL_SECONDS", "60"))
DATA = Path(env("DATA_DIR", "data"))
SAFE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp", "application/pdf"}
quote = lambda s: urllib.parse.quote(s, safe="")


def db(sql, *args):
    con = sqlite3.connect(DATA / "app.db", timeout=30)
    try:
        with con:
            return con.execute(sql, args).fetchall()
    finally:
        con.close()


def setup():
    (DATA / "media").mkdir(parents=True, exist_ok=True)
    db("CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT)")
    db("CREATE TABLE IF NOT EXISTS subs(email TEXT PRIMARY KEY, token TEXT UNIQUE, confirmed INT DEFAULT 0, asked REAL)")
    db("CREATE TABLE IF NOT EXISTS posts(id TEXT PRIMARY KEY, sender TEXT, seen REAL, body TEXT, media TEXT, mime TEXT, name TEXT, batch INT)")
    db("CREATE TABLE IF NOT EXISTS batches(id INTEGER PRIMARY KEY, subject TEXT, text TEXT, html TEXT)")
    db("CREATE TABLE IF NOT EXISTS queue(batch INT, email TEXT, tries INT DEFAULT 0, PRIMARY KEY(batch, email))")


def get(k):
    row = db("SELECT v FROM kv WHERE k=?", k)
    return row[0][0] if row else None


def put(k, v):
    db("INSERT OR REPLACE INTO kv VALUES(?,?)", k, v)


# ---------- Matrix ----------

def http(url, data=None, headers={}):
    req = urllib.request.Request(url, data, {"User-Agent": "zawiya-notify", **headers})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def form(url, **fields):
    return json.loads(http(url, urllib.parse.urlencode(fields).encode()))


def matrix(path, raw=False):
    for attempt in (1, 2):
        try:
            out = http(f"{MATRIX}/_matrix/client/{path}", headers={"Authorization": f"Bearer {get('access')}"})
            return out if raw else json.loads(out)
        except urllib.error.HTTPError as e:
            if e.code != 401 or attempt == 2:
                raise
            save_tokens(form(get("token_url"), grant_type="refresh_token",
                             refresh_token=get("refresh"), client_id=get("client")))


def save_tokens(t):
    if t.get("refresh_token"):  # save first: the old one stops working once this is used
        put("refresh", t["refresh_token"])
    put("access", t["access_token"])


def login():
    """One-time sign in: prints a link to open and approve in a browser."""
    meta = json.loads(http(f"{MATRIX}/_matrix/client/v1/auth_metadata"))
    grant = "urn:ietf:params:oauth:grant-type:device_code"
    client = json.loads(http(meta["registration_endpoint"], json.dumps({
        "client_name": NAME, "client_uri": URL + "/", "application_type": "native",
        "token_endpoint_auth_method": "none", "grant_types": [grant, "refresh_token"],
    }).encode(), {"Content-Type": "application/json"}))["client_id"]
    scope = f"urn:matrix:org.matrix.msc2967.client:api:* urn:matrix:org.matrix.msc2967.client:device:{secrets.token_hex(5).upper()}"
    d = form(meta["device_authorization_endpoint"], client_id=client, scope=scope)
    print("Open this link and approve:", d.get("verification_uri_complete") or f"{d['verification_uri']} code {d['user_code']}", flush=True)
    wait = d.get("interval", 5)
    while True:
        time.sleep(wait)
        try:
            tokens = form(meta["token_endpoint"], grant_type=grant, device_code=d["device_code"], client_id=client)
            break
        except urllib.error.HTTPError as e:
            err = json.loads(e.read()).get("error")
            if err == "slow_down":
                wait += 5
            elif err != "authorization_pending":
                sys.exit(f"Sign in failed: {err}")
    put("client", client)
    put("token_url", meta["token_endpoint"])
    save_tokens(tokens)
    print("Signed in as", matrix("v3/account/whoami")["user_id"])


def can_announce(room, sender):
    """In a read-only room every post is an announcement. In an open one, only count moderators."""
    p = matrix(f"v3/rooms/{quote(room)}/state/m.room.power_levels")
    if p.get("events", {}).get("m.room.message", p.get("events_default", 0)) > 0:
        return True
    if p.get("users", {}).get(sender, p.get("users_default", 0)) >= 50:
        return True
    created = matrix(f"v3/rooms/{quote(room)}/state/m.room.create?format=event")
    return sender in [created.get("sender"), *created.get("content", {}).get("additional_creators", [])]


def handle(room, ev):
    c, sender = ev.get("content", {}), ev["sender"]
    if ev["type"] == "m.room.encrypted":
        return alert("encrypted", "A room is now encrypted, so its announcements can't be read or sent.")
    if ev["type"] == "m.room.redaction":
        db("DELETE FROM posts WHERE id=? AND batch IS NULL", c.get("redacts") or ev.get("redacts"))
        return
    if ev["type"] != "m.room.message" or not c.get("body"):
        return
    rel = c.get("m.relates_to", {})
    if rel.get("rel_type") == "m.replace":
        db("UPDATE posts SET body=? WHERE id=? AND sender=? AND batch IS NULL",
           c.get("m.new_content", {}).get("body", c["body"]), rel.get("event_id"), sender)
        return
    if not can_announce(room, sender):
        return
    body, media, mime, name = c["body"], None, None, None
    if c.get("url", "").startswith("mxc://"):
        name = c.get("filename") or body
        body = "" if name == body else body
        mime = c.get("info", {}).get("mimetype", "")
        media = hashlib.sha256(ev["event_id"].encode()).hexdigest()
        try:
            server, mid = c["url"][6:].split("/", 1)
            (DATA / "media" / media).write_bytes(matrix(f"v1/media/download/{quote(server)}/{quote(mid)}", raw=True))
        except urllib.error.HTTPError as e:
            if e.code not in (403, 404):
                raise
            media, body = None, f"{body}\n[Attachment unavailable: {name}]".strip()
    db("INSERT OR IGNORE INTO posts VALUES(?,?,?,?,?,?,?,NULL)", ev["event_id"], sender, time.time(), body, media, mime, name)


def poll():
    for alias in ROOMS:
        room = get(f"room {alias}")
        if not room:
            room = matrix(f"v3/directory/room/{quote(alias)}")["room_id"]
            put(f"room {alias}", room)
        path, pos = f"v3/rooms/{quote(room)}/messages?", get(f"pos {room}")
        if not pos:  # first run: start from now, don't send old posts
            put(f"pos {room}", matrix(path + "dir=b&limit=1")["start"])
            continue
        while True:
            page = matrix(path + f"dir=f&limit=50&from={quote(pos)}")
            for ev in page["chunk"]:
                handle(room, ev)
            if not page["chunk"] or page.get("end", pos) == pos:
                break
            pos = page["end"]
            put(f"pos {room}", pos)


# ---------- Email ----------

def smtp():
    host, port = env("SMTP_HOST", "localhost"), int(env("SMTP_PORT", "587"))
    s = (smtplib.SMTP_SSL if port == 465 else smtplib.SMTP)(host, port, timeout=30)
    if port != 465 and host != "localhost":
        s.starttls()
    if env("SMTP_USER"):
        s.login(env("SMTP_USER"), env("SMTP_PASS", ""))
    return s


def send(s, to, subject, text, body=None, unsub=None):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = env("MAIL_FROM", f"{NAME} <hello@localhost>"), to, " ".join(subject.split())
    if unsub:
        m["List-Unsubscribe"], m["List-Unsubscribe-Post"] = f"<{unsub}>", "List-Unsubscribe=One-Click"
    m.set_content(text)
    if body:
        m.add_alternative(body, subtype="html")
    s.send_message(m)


def alert(key, text):
    """Email the admin, at most once a day per problem."""
    print("ALERT", text, flush=True)
    if ADMIN and time.time() - float(get(f"alert {key}") or 0) > 86400:
        with smtp() as s:
            send(s, ADMIN, f"{NAME}: needs attention", text)
        put(f"alert {key}", str(time.time()))


def linkify(text):
    return re.sub(r"https?://[^\s<]+", lambda m: f'<a href="{m[0]}">{m[0]}</a>', html.escape(text, quote=True))


def make_batch():
    """Bundle waiting posts into one email once the room has been quiet for HOLD seconds."""
    posts = db("SELECT id, body, media, mime, name, seen FROM posts WHERE batch IS NULL ORDER BY rowid")
    now = time.time()
    if not posts or (now - posts[-1][5] < HOLD and now - posts[0][5] < HOLD * 6):
        return
    text, rich = [], []
    for _, body, media, mime, name, _ in posts:
        part = f'<div dir="auto" style="white-space:pre-wrap">{linkify(body)}</div>' if body else ""
        if media:
            link = f"{URL}/media/{media}"
            body = f"{body}\n{name}: {link}".strip()
            shown = f'<img src="{link}" alt="{html.escape(name)}" style="max-width:100%">' if (mime or "").startswith("image/") else html.escape(name)
            part += f'<p><a href="{link}">{shown}</a></p>'
        text.append(body)
        rich.append(part)
    first = next((p[1] for p in posts if p[1]), "New announcement").strip().split("\n")[0]
    subject = first if len(first) <= 80 else first[:77] + "..."
    con = sqlite3.connect(DATA / "app.db", timeout=30)
    try:
        with con:  # all or nothing, so a crash can't lose or repeat a batch
            b = con.execute("INSERT INTO batches(subject, text, html) VALUES(?,?,?)",
                            (subject, "\n\n---\n\n".join(text), "<hr>".join(rich))).lastrowid
            con.executemany("UPDATE posts SET batch=? WHERE id=?", [(b, p[0]) for p in posts])
            con.execute("INSERT INTO queue(batch, email) SELECT ?, email FROM subs WHERE confirmed=1", (b,))
    finally:
        con.close()


def deliver():
    """Send up to 50 queued emails. Returns True if more are waiting."""
    rows = db("SELECT q.batch, q.email, s.token, b.subject, b.text, b.html FROM queue q JOIN subs s USING(email) "
              "JOIN batches b ON b.id=q.batch WHERE q.tries<5 ORDER BY q.tries, q.batch LIMIT 50")
    if not rows:
        return False
    with smtp() as s:
        for batch, email, token, subject, text, body in rows:
            unsub = f"{URL}/unsubscribe?t={token}"
            page = (f'<div style="font:16px/1.6 sans-serif;max-width:600px;margin:auto">{body}<hr>'
                    f'<p style="font-size:13px;color:#666">{html.escape(NAME)} · <a href="{unsub}">Unsubscribe</a></p></div>')
            try:
                send(s, email, subject, f"{text}\n\n---\n{NAME}\nUnsubscribe: {unsub}", page, unsub)
                db("DELETE FROM queue WHERE batch=? AND email=?", batch, email)
            except (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError):
                db("UPDATE queue SET tries=tries+1 WHERE batch=? AND email=?", batch, email)
                s.rset()
            time.sleep(float(env("SEND_GAP", "0.5")))  # stay under the mail provider's rate limit
    return len(rows) == 50


def worker():
    last_ok = time.time()
    while True:
        more = False
        try:
            poll()
            last_ok = time.time()
            put("last_ok", str(last_ok))
        except Exception as e:
            print("poll failed:", repr(e), flush=True)
        try:
            if time.time() - last_ok > 1800:
                alert("down", "Can't read the Matrix rooms for over 30 minutes. New announcements aren't being sent.")
            make_batch()
            more = deliver()
            db("DELETE FROM subs WHERE confirmed=0 AND asked<?", time.time() - 7 * 86400)
        except Exception as e:
            print("send failed:", repr(e), flush=True)
        if not more:
            time.sleep(POLL)


# ---------- Website ----------

PAGE = (Path(__file__).parent / "page.html").read_text()
SIGNUP = f"""<p>Get Zawiya announcements in your inbox.</p>
<p lang="ar" dir="rtl">احصل على إعلانات الزاوية عبر بريدك الإلكتروني.</p>
<form method="post" action="/subscribe">
<label for="email">Email · <span lang="ar">البريد الإلكتروني</span></label>
<input id="email" name="email" type="email" required autocomplete="email" placeholder="you@example.com">
<input name="website" class="hp" tabindex="-1" autocomplete="off" aria-hidden="true">
<button>Subscribe · <span lang="ar">اشترك</span></button></form>
<small>We only use your email to send announcements. Unsubscribe any time and it gets deleted.</small>"""


class Web(BaseHTTPRequestHandler):
    def reply(self, body, code=200, kind="text/html; charset=utf-8", **headers):
        body = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        for k, v in {"Content-Type": kind, "Content-Length": len(body), "X-Content-Type-Options": "nosniff",
                     "Referrer-Policy": "no-referrer", **headers}.items():
            self.send_header(k.replace("_", "-"), str(v))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def page(self, body, code=200):
        self.reply(PAGE.replace("{{name}}", html.escape(NAME)).replace("{{body}}", body), code)

    def parts(self):
        u = urllib.parse.urlsplit(self.path)
        return u.path, urllib.parse.parse_qs(u.query).get("t", [""])[0]

    def do_GET(self):
        path, token = self.parts()
        if path == "/":
            return self.page(SIGNUP)
        if path == "/health":
            ok = time.time() - float(get("last_ok") or 0) < 1800
            return self.reply("ok" if ok else "not reading Matrix", 200 if ok else 503, "text/plain")
        if path in ("/confirm", "/unsubscribe"):  # a button, so email scanners that open links don't trigger it
            word = "Confirm subscription" if path == "/confirm" else "Unsubscribe"
            return self.page(f'<form method="post" action="{path}?t={html.escape(quote(token))}"><button>{word}</button></form>')
        m = re.fullmatch(r"/media/([0-9a-f]{64})", path)
        row = m and db("SELECT mime, name FROM posts WHERE media=? AND batch IS NOT NULL", m[1])
        if row:
            mime, name = row[0]
            safe = mime in SAFE_TYPES
            return self.reply((DATA / "media" / m[1]).read_bytes(), 200, mime if safe else "application/octet-stream",
                              Content_Disposition=f"{'inline' if safe else 'attachment'}; filename*=UTF-8''{quote(name)}")
        self.page("<p>Page not found.</p>", 404)

    do_HEAD = do_GET

    def do_POST(self):
        path, token = self.parts()
        size = int(self.headers.get("Content-Length") or 0)
        if not 0 <= size <= 5000:
            return self.page("<p>Too large.</p>", 413)
        data = urllib.parse.parse_qs(self.rfile.read(size).decode(errors="replace"))
        if path == "/subscribe":
            return self.subscribe(data)
        row = db("SELECT email FROM subs WHERE token=?", token)
        if path == "/confirm":
            if not row:
                return self.page('<p>This link has expired. <a href="/">Sign up again</a>.</p>', 404)
            db("UPDATE subs SET confirmed=1 WHERE token=?", token)
            return self.page("<p>You're subscribed. New announcements will come to your inbox.</p>")
        if path == "/unsubscribe":
            if row:
                db("DELETE FROM queue WHERE email=?", row[0][0])
                db("DELETE FROM subs WHERE token=?", token)
            return self.page("<p>You're unsubscribed and your email has been deleted.</p>")
        self.page("<p>Page not found.</p>", 404)

    def subscribe(self, data):
        email = data.get("email", [""])[0].strip().lower()
        if not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@([a-z0-9-]+\.)+[a-z0-9-]{2,}", email) or len(email) > 254:
            return self.page('<p>That email doesn\'t look right. <a href="/">Try again</a>.</p>', 400)
        done = "<p>Check your email for a link to confirm. If you're already subscribed, you're all set.</p>"
        now = time.time()
        old = db("SELECT token, confirmed, asked FROM subs WHERE email=?", email)
        if data.get("website") or (old and (old[0][1] or now - old[0][2] < 600)):
            return self.page(done)
        if db("SELECT COUNT(*) FROM subs WHERE asked>?", now - 3600)[0][0] >= 300:
            return self.page("<p>Lots of people are signing up right now. Please try again in an hour.</p>", 429)
        token = old[0][0] if old else secrets.token_urlsafe(24)
        db("INSERT INTO subs(email, token, asked) VALUES(?,?,?) ON CONFLICT(email) DO UPDATE SET asked=excluded.asked", email, token, now)
        try:
            with smtp() as s:
                send(s, email, f"Confirm your subscription to {NAME}",
                     f"Tap to start getting announcements:\n{URL}/confirm?t={token}\n\nIf this wasn't you, ignore this email.")
        except Exception as e:
            print("confirm email failed:", repr(e), flush=True)
            db("UPDATE subs SET asked=0 WHERE email=? AND confirmed=0", email)
            return self.page('<p>We couldn\'t send your confirmation email. <a href="/">Please try again</a>.</p>', 502)
        self.page(done)

    def log_message(self, *a):  # don't log subscriber links
        pass


if __name__ == "__main__":
    setup()
    if sys.argv[1:] == ["login"]:
        login()
    else:
        threading.Thread(target=worker, daemon=True).start()
        ThreadingHTTPServer(("", int(env("PORT", "8000"))), Web).serve_forever()
