import os, random, string
from flask import Flask, request, jsonify, redirect, abort
import psycopg2
from psycopg2.extras import RealDictCursor
import redis

app = Flask(__name__)
DATABASE_URL = os.environ.get("DATABASE_URL")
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

try:
    init_db()
except Exception as e:
    print("DB init waiting:", e)

def make_code(length=6):
    return ''.join(random.choices(string.ascii_letters + string.digits, k=length))

@app.route("/")
def home():
    return """
    <!doctype html><html><head><title>LinkPulse</title>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <style>
      body{font-family:Arial,sans-serif;background:#0f172a;color:#e2e8f0;margin:0;padding:40px}
      .card{max-width:760px;margin:auto;background:#111827;border:1px solid #334155;border-radius:20px;padding:32px}
      h1{font-size:44px;margin:0} .sub{color:#94a3b8}
      input{width:100%;padding:14px;border-radius:12px;border:1px solid #475569;background:#020617;color:white;margin:10px 0;box-sizing:border-box}
      button{background:#7c3aed;color:white;border:0;padding:14px 22px;border-radius:12px;font-weight:bold;cursor:pointer}
      a{color:#a78bfa} li{margin:10px 0;word-break:break-all}
    </style></head><body><div class="card">
    <h1>LinkPulse</h1><p class="sub">Cloud-native URL shortener and analytics platform</p>
    <input id="url" placeholder="Paste long URL">
    <input id="code" placeholder="Custom code optional, example nikhar">
    <button onclick="shorten()">Create Short Link</button>
    <p id="result"></p><h3>Recent Links</h3><ul id="links"></ul>
    <script>
      async function loadLinks(){
        const r=await fetch('/api/links'); const data=await r.json();
        document.getElementById('links').innerHTML=data.map(x=>`<li><a href="/${x.code}" target="_blank">/${x.code}</a> - ${x.clicks} clicks<br><small>${x.original_url}</small></li>`).join('');
      }
      async function shorten(){
        const url=document.getElementById('url').value;
        const code=document.getElementById('code').value;
        const r=await fetch('/api/shorten',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url,code})});
        const data=await r.json();
        document.getElementById('result').innerHTML=r.ok?`Short link: <a href="${data.short_url}" target="_blank">${data.short_url}</a>`:data.error;
        loadLinks();
      }
      loadLinks();
    </script></div></body></html>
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
                cur.execute("INSERT INTO links(code, original_url) VALUES(%s,%s) RETURNING code, original_url, clicks", (code, url))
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
            cur.execute("SELECT code, original_url, clicks, created_at FROM links ORDER BY id DESC LIMIT 20")
            rows = cur.fetchall()
    for r in rows:
        r["created_at"] = str(r["created_at"])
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
            if not url:
                cur.execute("SELECT original_url FROM links WHERE code=%s", (code,))
                row = cur.fetchone()
                if not row:
                    abort(404)
                url = row["original_url"]
                try:
                    cache.set(f"link:{code}", url)
                except Exception:
                    pass
            cur.execute("UPDATE links SET clicks = clicks + 1 WHERE code=%s", (code,))
            cur.execute("INSERT INTO click_events(code, user_agent) VALUES(%s,%s)", (code, request.headers.get("User-Agent", "")))
    return redirect(url)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
