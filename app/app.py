import os, random, string, csv, io, hashlib
from datetime import datetime, timedelta, timezone
from flask import Flask, request, jsonify, redirect, abort
import psycopg2
from psycopg2.extras import RealDictCursor
import redis

app = Flask(__name__)
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://linkpulse:linkpulse_dev_password@db:5432/linkpulse")
REDIS_URL = os.environ.get("REDIS_URL", "redis://redis:6379/0")
cache = redis.Redis.from_url(REDIS_URL, decode_responses=True)

def get_db():
    return psycopg2.connect(DATABASE_URL)

def init_db():
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS links (
                    id SERIAL PRIMARY KEY,
                    code VARCHAR(20) UNIQUE NOT NULL,
                    original_url TEXT NOT NULL,
                    clicks INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS click_events (
                    id SERIAL PRIMARY KEY,
                    code VARCHAR(20) NOT NULL,
                    user_agent TEXT,
                    clicked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            cur.execute("""
                ALTER TABLE links ADD COLUMN IF NOT EXISTS title TEXT;
                ALTER TABLE links ADD COLUMN IF NOT EXISTS tags TEXT;
                ALTER TABLE links ADD COLUMN IF NOT EXISTS expires_at TIMESTAMP;
                ALTER TABLE links ADD COLUMN IF NOT EXISTS max_clicks INTEGER;
                ALTER TABLE links ADD COLUMN IF NOT EXISTS password_hash TEXT;
                ALTER TABLE click_events ADD COLUMN IF NOT EXISTS referrer TEXT;
                ALTER TABLE click_events ADD COLUMN IF NOT EXISTS browser TEXT;
            """)

try:
    init_db()
except Exception as e:
    print("DB init waiting:", e)

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest() if password else None

def browser_name(ua):
    ua=(ua or '').lower()
    if 'edg/' in ua: return 'Edge'
    if 'chrome' in ua: return 'Chrome'
    if 'firefox' in ua: return 'Firefox'
    if 'safari' in ua: return 'Safari'
    return 'Other'

def make_code(length=6):
    return ''.join(random.choices(string.ascii_letters + string.digits, k=length))

@app.route("/")
@app.route("/dashboard")
@app.route("/links")
@app.route("/analytics")
@app.route("/qr")
@app.route("/health-page")
@app.route("/settings")
def home():
    return """
<!doctype html><html><head><title>LinkPulse</title><meta name="viewport" content="width=device-width, initial-scale=1">
<style>
*{box-sizing:border-box}body{margin:0;font-family:Inter,Arial,sans-serif;background:#070816;color:#eef2ff}
.layout{display:flex;min-height:100vh}.side{width:250px;background:#100b2e;padding:28px 20px;position:fixed;inset:0 auto 0 0}
.logo{font-size:30px;font-weight:900}.logo span{color:#a78bfa}.tag{color:#a5b4fc;font-size:13px;margin:6px 0 28px}
.nav a{display:block;color:#c7d2fe;text-decoration:none;padding:13px 14px;border-radius:12px;margin:6px 0}.nav a:hover,.nav a.active{background:#6d28d9;color:white}
.main{margin-left:250px;padding:34px;width:calc(100% - 250px)}.hero{background:linear-gradient(135deg,#6d28d9,#2563eb);border-radius:26px;padding:34px}
.hero h1{font-size:46px;margin:0}.hero p{color:#e0e7ff}.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:18px;margin:22px 0}
.card{background:#12122b;border:1px solid #2e2a5a;border-radius:22px;padding:24px}.num{font-size:38px;font-weight:900;color:#c4b5fd}
input{width:100%;padding:15px;border-radius:14px;border:1px solid #4338ca;background:#08081d;color:white;margin:9px 0}
button{background:#7c3aed;color:white;border:0;padding:14px 22px;border-radius:14px;font-weight:800;cursor:pointer}
button.small{padding:8px 12px;border-radius:10px}button.danger{background:#dc2626}
a{color:#a78bfa}li{margin:14px 0;word-break:break-all}.muted{color:#a5b4fc}.section{display:none}.section.active{display:block}
table{width:100%;border-collapse:collapse}td,th{padding:12px;border-bottom:1px solid #2e2a5a;text-align:left;word-break:break-all}
@media(max-width:850px){.side{position:static;width:100%}.layout{display:block}.main{margin:0;width:100%;padding:18px}.grid{grid-template-columns:1fr}.hero h1{font-size:34px}}
</style></head><body><div class="layout">
<aside class="side"><div class="logo">Link<span>Pulse</span></div><div class="tag">Cloud-native URL shortener</div>
<nav class="nav">
<a href="#" onclick="show('dashboard',this)" class="active">Dashboard</a>
<a href="#" onclick="show('create',this)">Create Link</a>
<a href="#" onclick="show('links',this)">My Links</a>
<a href="#" onclick="show('analytics',this)">Analytics</a>
<a href="#" onclick="show('qr',this)">QR Code</a>
<a href="#" onclick="show('health',this)">System Health</a>
<a href="#" onclick="show('docs',this)">API Docs</a><a href="#" onclick="show('settings',this)">Settings</a>
</nav></aside>
<main class="main">
<section id="dashboard" class="section active"><div class="hero"><h1>LinkPulse Dashboard</h1><p>Short links, click analytics, Redis cache, PostgreSQL storage, Docker deployment.</p></div>
<div class="grid"><div class="card"><div class="muted">Total Links</div><div class="num" id="totalLinks">0</div></div>
<div class="card"><div class="muted">Total Clicks</div><div class="num" id="totalClicks">0</div></div>
<div class="card"><div class="muted">System</div><div class="num" id="sys">Checking</div></div></div>
<div class="card"><h2>Top Links</h2><ul id="topLinks"></ul></div></section>

<section id="create" class="section"><div class="card"><h1>Create Short Link</h1>
<input id="url" placeholder="Paste long URL, https://..."><input id="code" placeholder="Custom code optional, example nikhar">
<input id="title" placeholder="Title optional, example My LinkedIn">
<input id="tags" placeholder="Tags optional, example job,social">
<input id="expiry" type="number" placeholder="Expiry days optional, example 30">
<input id="maxClicks" type="number" placeholder="Max clicks optional, example 100">
<input id="linkPassword" type="password" placeholder="Password optional">
<button onclick="shorten()">Create Short Link</button><p id="result"></p></div></section>

<section id="links" class="section"><div class="card"><h1>My Links</h1><input id="search" placeholder="Search code or URL" oninput="loadLinks()">
<table><thead><tr><th>Short Link</th><th>Original URL</th><th>Clicks</th><th>Action</th></tr></thead><tbody id="linksBody"></tbody></table></div></section>

<section id="analytics" class="section"><div class="card"><h1>Analytics</h1><h3>Clicks by Day</h3><ul id="days"></ul><h3>Browsers</h3><ul id="browsers"></ul><h3>Top Performing Links</h3><ul id="analyticsTop"></ul></div></section>

<section id="qr" class="section"><div class="card"><h1>QR Code Generator</h1><input id="qrCode" placeholder="Enter short code, example nikhar">
<button onclick="makeQr()">Generate QR</button><p id="qrResult"></p></div></section>

<section id="health" class="section"><div class="card"><h1>System Health</h1><p id="healthBox">Checking...</p>
<p class="muted">Architecture: Nginx -> Flask -> PostgreSQL + Redis, running with Docker Compose.</p></div></section>

<section id="docs" class="section"><div class="card"><h1>API Docs</h1>
<p>POST /api/shorten - create link with title, tags, expiry, max clicks, password</p>
<p>POST /api/bulk - create up to 20 links</p><p>GET /api/links - list links</p>
<p>GET /api/summary - dashboard analytics</p><p>GET /api/export.csv - download CSV</p>
<p>DELETE /api/links/&lt;code&gt; - delete link</p>
<button onclick="location.href='/api/export.csv'">Export CSV</button></div></section>

<section id="settings" class="section"><div class="card"><h1>Settings</h1>
<p>Project: LinkPulse</p><p>Stack: Flask, PostgreSQL, Redis, Nginx, Docker, GitHub Actions, Render</p>
<p class="muted">Login/signup and user accounts are planned for next version after public deployment.</p></div></section>
</main></div>
<script>
function show(id,el){event.preventDefault();document.querySelectorAll('.section').forEach(x=>x.classList.remove('active'));document.getElementById(id).classList.add('active');document.querySelectorAll('.nav a').forEach(x=>x.classList.remove('active'));el.classList.add('active');loadAll();}
async function loadAll(){
 const s=await (await fetch('/api/summary')).json();
 totalLinks.textContent=s.total_links; totalClicks.textContent=s.total_clicks;
 topLinks.innerHTML=s.top_links.map(x=>`<li><a href="/${x.code}" target="_blank">/${x.code}</a> - ${x.clicks} clicks<br><small>${x.original_url}</small></li>`).join('')||'<li>No links yet</li>';
 analyticsTop.innerHTML=topLinks.innerHTML;
 browsers.innerHTML=(s.browsers||[]).map(x=>`<li>${x.browser}: ${x.clicks} clicks</li>`).join('')||'<li>No browser data yet</li>'; days.innerHTML=s.clicks_by_day.map(x=>`<li>${x.day}: ${x.clicks} clicks</li>`).join('')||'<li>No clicks yet</li>';
 const h=await (await fetch('/health')).json(); sys.textContent=h.status; healthBox.innerHTML=`Status: <b>${h.status}</b><br>Database: ${h.database}<br>Redis: ${h.redis}`;
 loadLinks();
}
async function loadLinks(){
 const q=(document.getElementById('search').value||'').toLowerCase();
 const data=await (await fetch('/api/links')).json();
 linksBody.innerHTML=data.filter(x=>x.code.toLowerCase().includes(q)||x.original_url.toLowerCase().includes(q)).map(x=>`<tr><td><a href="/${x.code}" target="_blank">/${x.code}</a></td><td>${x.original_url}</td><td>${x.clicks}</td><td><button class="small" onclick="navigator.clipboard.writeText(location.origin+'/${x.code}')">Copy</button> <button class="small danger" onclick="delLink('${x.code}')">Delete</button></td></tr>`).join('');
}
async function shorten(){
 const r=await fetch('/api/shorten',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:url.value,code:code.value,title:title.value,tags:tags.value,expiry_days:expiry.value,max_clicks:maxClicks.value,password:linkPassword.value})});
 const d=await r.json(); result.innerHTML=r.ok?`Short link: <a href="${d.short_url}" target="_blank">${d.short_url}</a>`:d.error; loadAll();
}
async function delLink(code){if(confirm('Delete /'+code+' ?')){await fetch('/api/links/'+code,{method:'DELETE'});loadAll();}}
function makeQr(){const c=qrCode.value.trim(); if(!c)return; const link=location.origin+'/'+c; qrResult.innerHTML=`<p><a href="${link}" target="_blank">${link}</a></p><img width="220" src="https://api.qrserver.com/v1/create-qr-code/?size=220x220&data=${encodeURIComponent(link)}">`;}
loadAll();
</script></body></html>
"""

@app.route("/health")
def health():
    status = {"status": "healthy", "database": "unknown", "redis": "unknown"}
    try:
        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
        status["database"] = "healthy"
    except Exception:
        status["status"] = "degraded"; status["database"] = "unhealthy"
    try:
        cache.ping(); status["redis"] = "healthy"
    except Exception:
        status["status"] = "degraded"; status["redis"] = "unhealthy"
    return jsonify(status), 200 if status["status"] == "healthy" else 503

@app.route("/api/shorten", methods=["POST"])
def shorten():
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    code = (data.get("code") or "").strip()
    title = (data.get("title") or "").strip()
    tags = (data.get("tags") or "").strip()
    password = data.get("password") or ""
    expiry_days = data.get("expiry_days")
    max_clicks = data.get("max_clicks")
    expires_at = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=int(expiry_days)) if expiry_days else None
    if not url.startswith(("http://", "https://")):
        return jsonify({"error": "URL must start with http:// or https://"}), 400
    if code and not code.replace("-", "").replace("_", "").isalnum():
        return jsonify({"error": "Code can use letters, numbers, - and _ only"}), 400
    init_db()
    with get_db() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            if not code:
                while True:
                    code = make_code()
                    cur.execute("SELECT id FROM links WHERE code=%s", (code,))
                    if not cur.fetchone():
                        break
            try:
                cur.execute("INSERT INTO links(code, original_url, title, tags, expires_at, max_clicks, password_hash) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING code, original_url, clicks", (code, url, title, tags, expires_at, int(max_clicks) if max_clicks else None, hash_password(password)))
                row = cur.fetchone()
            except psycopg2.errors.UniqueViolation:
                conn.rollback()
                return jsonify({"error": "This code already exists. Try another code."}), 409
    try:
        cache.set(f"link:{code}", url)
    except Exception:
        pass
    return jsonify({"code": row["code"], "original_url": row["original_url"], "short_url": request.host_url.rstrip("/") + "/" + row["code"], "clicks": row["clicks"]}), 201

@app.route("/api/links")
def links():
    init_db()
    with get_db() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT code, original_url, clicks, created_at, title, tags, expires_at, max_clicks FROM links ORDER BY id DESC LIMIT 50")
            rows = cur.fetchall()
    for r in rows:
        r["created_at"] = str(r["created_at"])
        r["expires_at"] = str(r["expires_at"]) if r.get("expires_at") else None
    return jsonify(rows)

@app.route("/api/stats/<code>")
def stats(code):
    init_db()
    with get_db() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT code, original_url, clicks, created_at FROM links WHERE code=%s", (code,))
            row = cur.fetchone()
            if not row:
                abort(404)
            cur.execute("SELECT COUNT(*) AS total_events FROM click_events WHERE code=%s", (code,))
            row["total_events"] = cur.fetchone()["total_events"]
    row["created_at"] = str(row["created_at"])
    return jsonify(row)


@app.route("/api/summary")
def summary():
    init_db()
    with get_db() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT COUNT(*) AS total_links, COALESCE(SUM(clicks),0) AS total_clicks FROM links")
            row=cur.fetchone()
            cur.execute("SELECT code, original_url, clicks FROM links ORDER BY clicks DESC LIMIT 5")
            top=cur.fetchall()
            cur.execute("SELECT DATE(clicked_at) AS day, COUNT(*) AS clicks FROM click_events GROUP BY DATE(clicked_at) ORDER BY day DESC LIMIT 7")
            days=cur.fetchall()
            cur.execute("SELECT COALESCE(browser,'Other') AS browser, COUNT(*) AS clicks FROM click_events GROUP BY browser ORDER BY clicks DESC")
            browsers=cur.fetchall()
    for d in days: d["day"]=str(d["day"])
    return jsonify({"total_links":row["total_links"],"total_clicks":int(row["total_clicks"]),"top_links":top,"clicks_by_day":days,"browsers":browsers})

@app.route("/api/links/<code>", methods=["DELETE"])
def delete_link(code):
    init_db()
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM links WHERE code=%s", (code,))
            deleted=cur.rowcount
            cur.execute("DELETE FROM click_events WHERE code=%s", (code,))
    try: cache.delete(f"link:{code}")
    except Exception: pass
    return jsonify({"deleted": bool(deleted)}), 200 if deleted else 404


@app.route("/api/export.csv")
def export_csv():
    init_db()
    with get_db() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT code, original_url, clicks, created_at, title, tags FROM links ORDER BY id DESC")
            rows=cur.fetchall()
    out=io.StringIO(); writer=csv.DictWriter(out, fieldnames=["code","original_url","clicks","created_at","title","tags"]); writer.writeheader(); writer.writerows(rows)
    return app.response_class(out.getvalue(), mimetype="text/csv", headers={"Content-Disposition":"attachment; filename=linkpulse-links.csv"})

@app.route("/api/bulk", methods=["POST"])
def bulk():
    data=request.get_json(silent=True) or {}
    urls=data.get("urls") or []
    created=[]
    for url in urls[:20]:
        if isinstance(url,str) and url.startswith(("http://","https://")):
            with app.test_request_context(json={"url":url}):
                pass
            # Direct insert with random code
            init_db(); code=make_code()
            with get_db() as conn:
                with conn.cursor() as cur:
                    cur.execute("INSERT INTO links(code, original_url) VALUES(%s,%s)", (code,url))
            try: cache.set(f"link:{code}",url)
            except Exception: pass
            created.append({"code":code,"original_url":url,"short_url":request.host_url.rstrip("/")+"/"+code})
    return jsonify({"created":created,"count":len(created)}),201

@app.route("/<code>")
def go(code):
    init_db()
    url = None
    try:
        url = cache.get(f"link:{code}")
    except Exception:
        pass
    with get_db() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT original_url, clicks, expires_at, max_clicks, password_hash FROM links WHERE code=%s", (code,))
            row = cur.fetchone()
            if not row:
                abort(404)
            if row.get("expires_at") and row["expires_at"] < datetime.now(timezone.utc).replace(tzinfo=None):
                return jsonify({"error":"This link has expired"}),410
            if row.get("max_clicks") and row["clicks"] >= row["max_clicks"]:
                return jsonify({"error":"This link reached maximum clicks"}),410
            if row.get("password_hash") and hash_password(request.args.get("password","")) != row["password_hash"]:
                return jsonify({"error":"Password required. Add ?password=yourpassword"}),401
            if not url:
                url = row["original_url"]
                try:
                    cache.set(f"link:{code}", url)
                except Exception:
                    pass
            cur.execute("UPDATE links SET clicks = clicks + 1 WHERE code=%s", (code,))
            cur.execute("INSERT INTO click_events(code, user_agent, referrer, browser) VALUES(%s,%s,%s,%s)", (code, request.headers.get("User-Agent", ""), request.headers.get("Referer", ""), browser_name(request.headers.get("User-Agent", ""))))
    return redirect(url)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
