import os, random, string, csv, io, hashlib, sqlite3
from datetime import datetime, timedelta, timezone
from flask import Flask, request, jsonify, redirect, abort, session

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "linkpulse-dev-secret-change-in-production")
DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///linkpulse.db")
REDIS_URL = os.environ.get("REDIS_URL")
IS_SQLITE = DATABASE_URL.startswith("sqlite")
cache = None
if REDIS_URL:
    try:
        import redis
        cache = redis.Redis.from_url(REDIS_URL, decode_responses=True)
        cache.ping()
    except Exception:
        cache = None

def db():
    if IS_SQLITE:
        path = DATABASE_URL.replace("sqlite:///", "") or "linkpulse.db"
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        return conn
    import psycopg2
    from psycopg2.extras import RealDictCursor
    return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)

def q(sql):
    return sql.replace("%s", "?") if IS_SQLITE else sql

def execute(conn, sql, params=()):
    cur = conn.cursor()
    cur.execute(q(sql), params)
    return cur

def init_db():
    conn = db()
    try:
        if IS_SQLITE:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,email TEXT UNIQUE NOT NULL,password_hash TEXT NOT NULL,created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS links(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER,code TEXT UNIQUE NOT NULL,original_url TEXT NOT NULL,title TEXT,tags TEXT,clicks INTEGER DEFAULT 0,expires_at TIMESTAMP,max_clicks INTEGER,password_hash TEXT,created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS click_events(id INTEGER PRIMARY KEY AUTOINCREMENT,code TEXT NOT NULL,user_agent TEXT,referrer TEXT,browser TEXT,clicked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
            """)
        else:
            cur = conn.cursor()
            cur.execute("""
            CREATE TABLE IF NOT EXISTS users(id SERIAL PRIMARY KEY,name TEXT NOT NULL,email TEXT UNIQUE NOT NULL,password_hash TEXT NOT NULL,created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS links(id SERIAL PRIMARY KEY,user_id INTEGER,code TEXT UNIQUE NOT NULL,original_url TEXT NOT NULL,title TEXT,tags TEXT,clicks INTEGER DEFAULT 0,expires_at TIMESTAMP,max_clicks INTEGER,password_hash TEXT,created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS click_events(id SERIAL PRIMARY KEY,code TEXT NOT NULL,user_agent TEXT,referrer TEXT,browser TEXT,clicked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
            ALTER TABLE links ADD COLUMN IF NOT EXISTS user_id INTEGER;
            ALTER TABLE links ADD COLUMN IF NOT EXISTS title TEXT;
            ALTER TABLE links ADD COLUMN IF NOT EXISTS tags TEXT;
            ALTER TABLE links ADD COLUMN IF NOT EXISTS expires_at TIMESTAMP;
            ALTER TABLE links ADD COLUMN IF NOT EXISTS max_clicks INTEGER;
            ALTER TABLE links ADD COLUMN IF NOT EXISTS password_hash TEXT;
            ALTER TABLE click_events ADD COLUMN IF NOT EXISTS referrer TEXT;
            ALTER TABLE click_events ADD COLUMN IF NOT EXISTS browser TEXT;
            """)
        conn.commit()
    finally:
        conn.close()

def hash_password(password):
    return hashlib.sha256((password or "").encode()).hexdigest() if password else None

def browser_name(ua):
    ua=(ua or "").lower()
    if "edg/" in ua: return "Edge"
    if "chrome" in ua: return "Chrome"
    if "firefox" in ua: return "Firefox"
    if "safari" in ua: return "Safari"
    return "Other"

def make_code():
    return "".join(random.choices(string.ascii_letters+string.digits,k=6))

def row_dict(row):
    return dict(row) if row else None

def current_user():
    return session.get("user_id")

STYLE = """
*{box-sizing:border-box}body{margin:0;font-family:Inter,Arial,sans-serif;background:#07111f;color:#e5e7eb}
.layout{display:flex;min-height:100vh}.side{width:210px;background:#062a2a;padding:24px 16px;position:fixed;inset:0 auto 0 0;border-right:1px solid #134e4a}
.logo{font-size:28px;font-weight:900}.logo span{color:#2dd4bf}.tag{color:#99f6e4;font-size:12px;margin:6px 0 26px}
.nav a{display:block;color:#ccfbf1;text-decoration:none;padding:12px;border-radius:10px;margin:5px 0}.nav a:hover,.nav a.active{background:#14b8a6;color:#042f2e;font-weight:800}
.main{margin-left:210px;width:calc(100% - 210px);padding:22px 30px}.topbar{display:flex;gap:14px;align-items:center;margin-bottom:20px}.topbar input{flex:1}
.healthy{color:#a3e635;font-weight:800;white-space:nowrap}.hero{background:linear-gradient(135deg,#0f766e,#082f2e);border:1px solid #14b8a6;border-radius:16px;padding:26px}
.hero h1{font-size:40px;margin:0}.hero p{color:#ccfbf1}.createbar{display:flex;gap:12px;margin-top:18px}.createbar input{flex:1;margin:0}
.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin:18px 0}.grid2{display:grid;grid-template-columns:2fr 1fr;gap:16px;margin:18px 0}
.card{background:#0b1b2b;border:1px solid #134e4a;border-radius:14px;padding:22px}.num{font-size:36px;font-weight:900;color:#5eead4}
input{width:100%;padding:14px;border-radius:10px;border:1px solid #1f3a4d;background:#07111f;color:#e5e7eb;margin:8px 0}
button{background:#14b8a6;color:#042f2e;border:0;padding:13px 20px;border-radius:10px;font-weight:900;cursor:pointer;margin:4px}
button.small{padding:7px 10px}button.danger{background:#dc2626;color:white}a{color:#5eead4}li{margin:12px 0;word-break:break-all}
.muted{color:#94a3b8}.section{display:none}.section.active{display:block}table{width:100%;border-collapse:collapse}
td,th{padding:11px;border-bottom:1px solid #134e4a;text-align:left;word-break:break-all}
.chart{display:flex;align-items:end;gap:10px;height:170px;padding:20px 0 28px}.bar{flex:1;background:#14b8a6;border-radius:8px 8px 0 0;min-height:10px;position:relative}
.bar span{position:absolute;bottom:-28px;left:0;right:0;text-align:center;font-size:11px;color:#94a3b8}
.authwrap{max-width:1180px;margin:34px auto;padding:20px}.authgrid{display:grid;grid-template-columns:1.1fr .9fr;gap:18px}
@media(max-width:850px){.side{position:static;width:100%}.layout{display:block}.main{margin:0;width:100%;padding:16px}.grid,.grid2,.authgrid{grid-template-columns:1fr}.topbar,.createbar{flex-direction:column;align-items:stretch}.hero h1{font-size:32px}}
"""

def page(title, body):
    return f"<!doctype html><html><head><title>{title}</title><meta name='viewport' content='width=device-width,initial-scale=1'><style>{STYLE}</style></head><body>{body}</body></html>"

def auth_page():
    body = """
<div class='authwrap'><div class='logo'>Link<span>Pulse</span></div><p class='tag'>Cloud-native URL shortener</p>
<div class='authgrid'><div class='card'><h1>Welcome to LinkPulse</h1><p>Fast redirects. Real click analytics. Cloud-native Docker.</p>
<input id='fullName' placeholder='Full name (signup only)'><input id='email' type='email' placeholder='Email'>
<input id='password' type='password' placeholder='Password minimum 6 characters'>
<button onclick='register()'>Create Account</button><button onclick='login()'>Login</button><button onclick='demo()'>Try Demo Account</button>
<p id='msg'></p></div>
<div class='card'><h2>All Features</h2><ul>
<li>Custom short links with title and tags</li><li>Click analytics, browsers, referrers, top links</li>
<li>QR code generator</li><li>Password-protected links</li><li>Expiry days and maximum clicks</li>
<li>Bulk creation API and Export CSV</li><li>Redis cache fast redirects</li>
<li>PostgreSQL permanent storage</li><li>Docker, GitHub Actions, Render deployment</li>
<li>API Docs and System Health</li></ul></div></div></div>
<script>
async function post(url,data){let r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data||{})});let d=await r.json();msg.textContent=d.error||('Welcome '+d.user.name);if(r.ok)location.href='/dashboard';}
function register(){post('/api/register',{name:fullName.value,email:email.value,password:password.value})}
function login(){post('/api/login',{email:email.value,password:password.value})}
function demo(){post('/api/demo-login',{})}
</script>"""
    return page("LinkPulse Login", body)

def app_page():
    body = """
<div class='layout'><aside class='side'><div class='logo'>Link<span>Pulse</span></div><div class='tag'>Cloud-native URL shortener</div>
<nav class='nav'>
<a href='#' onclick="show('dashboard',this)" class='active'>Dashboard</a>
<a href='#' onclick="show('create',this)">Create Link</a>
<a href='#' onclick="show('links',this)">My Links</a>
<a href='#' onclick="show('analytics',this)">Analytics</a>
<a href='#' onclick="show('qr',this)">QR Code</a>
<a href='#' onclick="show('health',this)">System Health</a>
<a href='#' onclick="show('docs',this)">API Docs</a>
<a href='#' onclick="show('settings',this)">Settings</a>
<a href='#' onclick='logout()'>Logout</a></nav></aside>
<main class='main'>
<div class='topbar'><input id='topSearch' placeholder='Search links...' oninput="search.value=this.value;loadLinks()"><div class='healthy'>● System Healthy</div><button onclick="show('create')">Create Link</button></div>

<section id='dashboard' class='section active'>
<div class='hero'><h1>LinkPulse Dashboard</h1><p>Fast redirects. Real click analytics. Cloud-native Docker.</p>
<div class='createbar'><input id='quickUrl' placeholder='Paste long URL...'><button onclick='quickShorten()'>Shorten</button></div><p id='quickResult'></p></div>
<div class='grid'>
<div class='card'><div class='muted'>Total Links</div><div class='num' id='totalLinks'>0</div></div>
<div class='card'><div class='muted'>Total Clicks</div><div class='num' id='totalClicks'>0</div></div>
<div class='card'><div class='muted'>Today Clicks</div><div class='num' id='todayClicks'>0</div></div>
<div class='card'><div class='muted'>System</div><div class='num' id='sys'>Checking</div></div></div>
<div class='grid2'><div class='card'><h2>Clicks Last 7 Days</h2><div class='chart' id='chart'></div></div>
<div class='card'><h2>Top Links</h2><ul id='topLinks'></ul></div></div>
<div class='card'><h2>Recent Links</h2><table><thead><tr><th>Short URL</th><th>Original URL</th><th>Clicks</th><th>Created</th><th>Actions</th></tr></thead><tbody id='recentBody'></tbody></table></div>
</section>

<section id='create' class='section'><div class='card'><h1>Create Short Link</h1>
<input id='url' placeholder='Paste long URL, https://...'><input id='code' placeholder='Custom code optional, example nikhar'>
<input id='title' placeholder='Title optional'><input id='tags' placeholder='Tags optional, example job,social'>
<input id='expiry' type='number' placeholder='Expiry days optional'><input id='maxClicks' type='number' placeholder='Max clicks optional'>
<input id='linkPassword' type='password' placeholder='Password optional'>
<button onclick='shorten()'>Create Short Link</button><p id='result'></p></div></section>

<section id='links' class='section'><div class='card'><h1>My Links</h1><input id='search' placeholder='Search code or URL' oninput='loadLinks()'>
<table><thead><tr><th>Short Link</th><th>Original URL</th><th>Clicks</th><th>Action</th></tr></thead><tbody id='linksBody'></tbody></table></div></section>

<section id='analytics' class='section'><div class='card'><h1>Analytics</h1><h3>Clicks by Day</h3><ul id='days'></ul>
<h3>Browsers</h3><ul id='browsers'></ul><h3>Top Performing Links</h3><ul id='analyticsTop'></ul></div></section>

<section id='qr' class='section'><div class='card'><h1>QR Code Generator</h1><input id='qrCode' placeholder='Enter short code'>
<button onclick='makeQr()'>Generate QR</button><p id='qrResult'></p></div></section>

<section id='health' class='section'><div class='card'><h1>System Health</h1><p id='healthBox'>Checking...</p>
<p class='muted'>Architecture: Nginx → Flask → PostgreSQL + Redis, Docker Compose locally, Render + Neon publicly.</p></div></section>

<section id='docs' class='section'><div class='card'><h1>API Docs</h1>
<p>POST /api/shorten</p><p>POST /api/bulk</p><p>GET /api/links</p><p>GET /api/summary</p>
<p>GET /api/export.csv</p><p>DELETE /api/links/&lt;code&gt;</p>
<button onclick="location.href='/api/export.csv'">Export CSV</button></div></section>

<section id='settings' class='section'><div class='card'><h1>Settings</h1>
<p>Project: LinkPulse</p><p>Stack: Flask, PostgreSQL, Redis, Nginx, Docker, GitHub Actions, Render, Neon</p>
<p>Login/signup active. Passwords hashed. Links belong to user account.</p></div></section>
</main></div>
<script>
function show(id,el){if(event)event.preventDefault();document.querySelectorAll('.section').forEach(x=>x.classList.remove('active'));document.getElementById(id).classList.add('active');document.querySelectorAll('.nav a').forEach(x=>x.classList.remove('active'));if(el)el.classList.add('active');}
async function logout(){await fetch('/api/logout',{method:'POST'});location.href='/login';}
async function loadAll(){
 const s=await (await fetch('/api/summary')).json();
 totalLinks.textContent=s.total_links;totalClicks.textContent=s.total_clicks;todayClicks.textContent=(s.clicks_by_day[0]?.clicks||0);
 chart.innerHTML=s.clicks_by_day.slice().reverse().map(x=>`<div class='bar' style='height:${Math.max(12,x.clicks*28)}px'><span>${String(x.day).slice(5)}<br>${x.clicks}</span></div>`).join('')||"<p class='muted'>No clicks yet</p>";
 topLinks.innerHTML=s.top_links.map(x=>`<li><a href='/${x.code}' target='_blank'>/${x.code}</a> - ${x.clicks} clicks<br><small>${x.original_url}</small></li>`).join('')||'<li>No links yet</li>';
 analyticsTop.innerHTML=topLinks.innerHTML;
 browsers.innerHTML=(s.browsers||[]).map(x=>`<li>${x.browser}: ${x.clicks} clicks</li>`).join('')||'<li>No browser data yet</li>';
 days.innerHTML=s.clicks_by_day.map(x=>`<li>${x.day}: ${x.clicks} clicks</li>`).join('')||'<li>No clicks yet</li>';
 const h=await (await fetch('/health')).json();sys.textContent=h.status;healthBox.innerHTML=`Status: <b>${h.status}</b><br>Database: ${h.database}<br>Redis: ${h.redis}`;
 loadLinks();
}
async function loadLinks(){
 const q=(search.value||'').toLowerCase();const data=await (await fetch('/api/links')).json();
 recentBody.innerHTML=data.slice(0,5).map(x=>`<tr><td><a href='/${x.code}' target='_blank'>/${x.code}</a></td><td>${x.original_url}</td><td>${x.clicks}</td><td>${x.created_at}</td><td><button class='small' onclick="navigator.clipboard.writeText(location.origin+'/${x.code}')">Copy</button></td></tr>`).join('');
 linksBody.innerHTML=data.filter(x=>x.code.toLowerCase().includes(q)||x.original_url.toLowerCase().includes(q)).map(x=>`<tr><td><a href='/${x.code}' target='_blank'>/${x.code}</a></td><td>${x.original_url}</td><td>${x.clicks}</td><td><button class='small' onclick="navigator.clipboard.writeText(location.origin+'/${x.code}')">Copy</button> <button class='small danger' onclick="delLink('${x.code}')">Delete</button></td></tr>`).join('');
}
async function shorten(){
 const r=await fetch('/api/shorten',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:url.value,code:code.value,title:title.value,tags:tags.value,expiry_days:expiry.value,max_clicks:maxClicks.value,password:linkPassword.value})});
 const d=await r.json();result.innerHTML=r.ok?`Short link: <a href='${d.short_url}' target='_blank'>${d.short_url}</a>`:d.error;loadAll();return d;
}
async function quickShorten(){url.value=quickUrl.value;code.value='';title.value='';tags.value='';expiry.value='';maxClicks.value='';linkPassword.value='';let d=await shorten();quickResult.innerHTML=result.innerHTML;}
async function delLink(c){if(confirm('Delete /'+c+' ?')){await fetch('/api/links/'+c,{method:'DELETE'});loadAll();}}
function makeQr(){const c=qrCode.value.trim();if(!c)return;const link=location.origin+'/'+c;qrResult.innerHTML=`<p><a href='${link}' target='_blank'>${link}</a></p><img width='220' src='https://api.qrserver.com/v1/create-qr-code/?size=220x220&data=${encodeURIComponent(link)}'>`;}
loadAll();
</script>"""
    return page("LinkPulse", body)

@app.route("/")
def root():
    return redirect("/dashboard" if current_user() else "/login")

@app.route("/login")
@app.route("/register")
def login_page():
    if current_user():
        return redirect("/dashboard")
    return auth_page()

@app.route("/dashboard")
@app.route("/links")
@app.route("/analytics")
@app.route("/qr")
@app.route("/health-page")
@app.route("/settings")
def dashboard():
    if not current_user():
        return redirect("/login")
    return app_page()

@app.route("/api/register", methods=["POST"])
def register():
    data=request.get_json(silent=True) or {}
    name=(data.get("name") or "").strip(); email=(data.get("email") or "").strip().lower(); password=data.get("password") or ""
    if not name or "@" not in email or len(password)<6:
        return jsonify({"error":"Enter name, valid email, password minimum 6 characters"}),400
    init_db(); conn=db()
    try:
        cur=execute(conn,"INSERT INTO users(name,email,password_hash) VALUES(%s,%s,%s)",(name,email,hash_password(password)))
        conn.commit()
        cur=execute(conn,"SELECT id,name,email FROM users WHERE email=%s",(email,)); user=row_dict(cur.fetchone())
    except Exception:
        conn.rollback(); return jsonify({"error":"Email already registered. Please login."}),409
    finally:
        conn.close()
    session["user_id"]=user["id"]; session["user_name"]=user["name"]
    return jsonify({"user":user}),201

@app.route("/api/login", methods=["POST"])
def login():
    data=request.get_json(silent=True) or {}
    email=(data.get("email") or "").strip().lower(); password=data.get("password") or ""
    init_db(); conn=db()
    try:
        cur=execute(conn,"SELECT id,name,email,password_hash FROM users WHERE email=%s",(email,)); user=row_dict(cur.fetchone())
    finally:
        conn.close()
    if not user or user["password_hash"] != hash_password(password):
        return jsonify({"error":"Invalid email or password"}),401
    session["user_id"]=user["id"]; session["user_name"]=user["name"]
    return jsonify({"user":{"id":user["id"],"name":user["name"],"email":user["email"]}})

@app.route("/api/demo-login", methods=["POST"])
def demo_login():
    init_db(); conn=db()
    try:
        cur=execute(conn,"SELECT id,name,email FROM users WHERE email=%s",("demo@linkpulse.app",)); user=row_dict(cur.fetchone())
        if not user:
            execute(conn,"INSERT INTO users(name,email,password_hash) VALUES(%s,%s,%s)",("Demo User","demo@linkpulse.app",hash_password("demo123456")))
            conn.commit()
            cur=execute(conn,"SELECT id,name,email FROM users WHERE email=%s",("demo@linkpulse.app",)); user=row_dict(cur.fetchone())
    finally:
        conn.close()
    session["user_id"]=user["id"]; session["user_name"]=user["name"]
    return jsonify({"user":user})

@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear(); return jsonify({"logged_out":True})

@app.route("/api/me")
def me():
    if not current_user(): return jsonify({"user":None}),401
    return jsonify({"user":{"id":session.get("user_id"),"name":session.get("user_name")}})

@app.route("/health")
def health():
    init_db(); status={"status":"healthy","database":"healthy","redis":"healthy" if cache else "not_configured"}
    try:
        conn=db(); execute(conn,"SELECT 1"); conn.close()
    except Exception:
        status={"status":"degraded","database":"unhealthy","redis":status["redis"]}
    if cache:
        try: cache.ping()
        except Exception: status["redis"]="unhealthy"; status["status"]="degraded"
    return jsonify(status)

def require_user():
    return current_user() is not None

@app.route("/api/shorten", methods=["POST"])
def shorten():
    if not require_user(): return jsonify({"error":"Login required"}),401
    data=request.get_json(silent=True) or {}
    url=(data.get("url") or "").strip(); code=(data.get("code") or "").strip() or make_code()
    if not url.startswith(("http://","https://")):
        return jsonify({"error":"URL must start with http:// or https://"}),400
    title=(data.get("title") or "").strip(); tags=(data.get("tags") or "").strip(); password=data.get("password") or ""
    expiry_days=data.get("expiry_days"); max_clicks=data.get("max_clicks")
    expires_at=(datetime.now(timezone.utc).replace(tzinfo=None)+timedelta(days=int(expiry_days))) if expiry_days else None
    init_db(); conn=db()
    try:
        execute(conn,"INSERT INTO links(user_id,code,original_url,title,tags,expires_at,max_clicks,password_hash) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
                (current_user(),code,url,title,tags,expires_at,int(max_clicks) if max_clicks else None,hash_password(password)))
        conn.commit()
    except Exception:
        conn.rollback(); return jsonify({"error":"Short code already exists"}),409
    finally:
        conn.close()
    if cache:
        try: cache.set(f"link:{code}",url)
        except Exception: pass
    return jsonify({"code":code,"original_url":url,"short_url":request.host_url.rstrip("/")+"/"+code}),201

@app.route("/api/links")
def links():
    if not require_user(): return jsonify({"error":"Login required"}),401
    init_db(); conn=db()
    try:
        cur=execute(conn,"SELECT code,original_url,clicks,created_at,title,tags,expires_at,max_clicks FROM links WHERE user_id=%s ORDER BY id DESC LIMIT 50",(current_user(),))
        rows=[row_dict(r) for r in cur.fetchall()]
    finally:
        conn.close()
    for r in rows:
        r["created_at"]=str(r["created_at"]); r["expires_at"]=str(r["expires_at"]) if r.get("expires_at") else None
    return jsonify(rows)

@app.route("/api/links/<code>", methods=["DELETE"])
def delete_link(code):
    if not require_user(): return jsonify({"error":"Login required"}),401
    init_db(); conn=db()
    try:
        cur=execute(conn,"DELETE FROM links WHERE code=%s AND user_id=%s",(code,current_user())); conn.commit(); deleted=cur.rowcount
    finally:
        conn.close()
    if cache:
        try: cache.delete(f"link:{code}")
        except Exception: pass
    return jsonify({"deleted":bool(deleted)})

@app.route("/api/summary")
def summary():
    if not require_user(): return jsonify({"error":"Login required"}),401
    init_db(); conn=db()
    try:
        cur=execute(conn,"SELECT COUNT(*) AS total_links,COALESCE(SUM(clicks),0) AS total_clicks FROM links WHERE user_id=%s",(current_user(),)); totals=row_dict(cur.fetchone())
        cur=execute(conn,"SELECT code,original_url,clicks FROM links WHERE user_id=%s ORDER BY clicks DESC,id DESC LIMIT 5",(current_user(),)); top=[row_dict(r) for r in cur.fetchall()]
        if IS_SQLITE:
            cur=execute(conn,"SELECT DATE(clicked_at) AS day,COUNT(*) AS clicks FROM click_events WHERE code IN (SELECT code FROM links WHERE user_id=%s) GROUP BY DATE(clicked_at) ORDER BY day DESC LIMIT 7",(current_user(),))
        else:
            cur=execute(conn,"SELECT DATE(clicked_at) AS day,COUNT(*) AS clicks FROM click_events WHERE code IN (SELECT code FROM links WHERE user_id=%s) GROUP BY DATE(clicked_at) ORDER BY day DESC LIMIT 7",(current_user(),))
        days=[row_dict(r) for r in cur.fetchall()]
        cur=execute(conn,"SELECT COALESCE(browser,'Other') AS browser,COUNT(*) AS clicks FROM click_events WHERE code IN (SELECT code FROM links WHERE user_id=%s) GROUP BY browser ORDER BY clicks DESC",(current_user(),))
        browsers=[row_dict(r) for r in cur.fetchall()]
    finally:
        conn.close()
    for d in days: d["day"]=str(d["day"])
    return jsonify({"total_links":totals["total_links"],"total_clicks":int(totals["total_clicks"]),"top_links":top,"clicks_by_day":days,"browsers":browsers})

@app.route("/api/stats/<code>")
def stats(code):
    init_db(); conn=db()
    try:
        cur=execute(conn,"SELECT code,original_url,clicks,created_at FROM links WHERE code=%s",(code,)); row=row_dict(cur.fetchone())
        if not row: abort(404)
        cur=execute(conn,"SELECT COUNT(*) AS total_events FROM click_events WHERE code=%s",(code,)); events=row_dict(cur.fetchone())
    finally:
        conn.close()
    row["created_at"]=str(row["created_at"]); row["total_events"]=events["total_events"]
    return jsonify(row)

@app.route("/api/export.csv")
def export_csv():
    if not require_user(): return jsonify({"error":"Login required"}),401
    init_db(); conn=db()
    try:
        cur=execute(conn,"SELECT code,original_url,clicks,created_at,title,tags FROM links WHERE user_id=%s ORDER BY id DESC",(current_user(),))
        rows=[row_dict(r) for r in cur.fetchall()]
    finally:
        conn.close()
    out=io.StringIO(); writer=csv.DictWriter(out,fieldnames=["code","original_url","clicks","created_at","title","tags"]); writer.writeheader(); writer.writerows(rows)
    return app.response_class(out.getvalue(),mimetype="text/csv",headers={"Content-Disposition":"attachment; filename=linkpulse-links.csv"})

@app.route("/api/bulk", methods=["POST"])
def bulk():
    if not require_user(): return jsonify({"error":"Login required"}),401
    data=request.get_json(silent=True) or {}; created=[]
    for url in (data.get("urls") or [])[:20]:
        if isinstance(url,str) and url.startswith(("http://","https://")):
            code=make_code(); init_db(); conn=db()
            try:
                execute(conn,"INSERT INTO links(user_id,code,original_url) VALUES(%s,%s,%s)",(current_user(),code,url)); conn.commit()
            finally:
                conn.close()
            created.append({"code":code,"original_url":url,"short_url":request.host_url.rstrip("/")+"/"+code})
    return jsonify({"created":created,"count":len(created)}),201

@app.route("/<code>")
def redirect_code(code):
    init_db(); conn=db()
    try:
        cur=execute(conn,"SELECT original_url,clicks,expires_at,max_clicks,password_hash FROM links WHERE code=%s",(code,)); row=row_dict(cur.fetchone())
        if not row: abort(404)
        expires=row.get("expires_at")
        if isinstance(expires,str):
            try: expires=datetime.fromisoformat(expires)
            except Exception: expires=None
        if expires and expires < datetime.now(timezone.utc).replace(tzinfo=None):
            return jsonify({"error":"This link has expired"}),410
        if row.get("max_clicks") and row["clicks"] >= row["max_clicks"]:
            return jsonify({"error":"This link reached maximum clicks"}),410
        if row.get("password_hash") and hash_password(request.args.get("password","")) != row["password_hash"]:
            return jsonify({"error":"Password required. Add ?password=yourpassword"}),401
        url=row["original_url"]
        if cache:
            try:
                cached=cache.get(f"link:{code}")
                if cached: url=cached
                else: cache.set(f"link:{code}",url)
            except Exception: pass
        execute(conn,"UPDATE links SET clicks=clicks+1 WHERE code=%s",(code,))
        execute(conn,"INSERT INTO click_events(code,user_agent,referrer,browser) VALUES(%s,%s,%s,%s)",
                (code,request.headers.get("User-Agent",""),request.headers.get("Referer",""),browser_name(request.headers.get("User-Agent",""))))
        conn.commit()
    finally:
        conn.close()
    return redirect(url,302)

try:
    init_db()
except Exception as e:
    print("DB init waiting:",e)

if __name__ == "__main__":
    app.run(host="0.0.0.0",port=int(os.environ.get("PORT",5000)))
