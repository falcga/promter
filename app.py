import os
import re
import sqlite3
import time
from contextlib import closing
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path

from flask import Flask, abort, request, send_file
from model import rehearsal

app = Flask(__name__, static_folder=None)
app.config.update(
    MAX_CONTENT_LENGTH=1024,
    DB=os.getenv("DB", "shows.db"),
    TTL=int(os.getenv("TTL", "3600")),
    LIMIT=int(os.getenv("LIMIT", "24000")),
)
HEX32 = re.compile(r"^[0-9a-f]{32}$")  # PATCH: Добавлены ^ и $ для строгой проверки всей строки

def connect():
    return sqlite3.connect(app.config["DB"], timeout=2)

with closing(connect()) as db:
    db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS shows(
            id TEXT PRIMARY KEY, owner BLOB, sheet TEXT, seed TEXT, expires INTEGER);
        CREATE INDEX IF NOT EXISTS expiry ON shows(expires);
    """)

def owner_digest():
    header = request.headers.get("Authorization", "")
    if not re.fullmatch(r"^Bearer [0-9a-f]{48}$", header):  # PATCH: Строгие границы строки
        abort(403)
    return sha256(header.encode()).digest()

@app.get("/")
def index():
    return send_file(Path(__file__).with_name("index.html"))

@app.get("/health")
def health():
    with closing(connect()) as db:
        db.execute("SELECT id FROM shows LIMIT 1")
    return {"ok": True}

@app.put("/api/shows/<ticket>")
def put(ticket):
    # PATCH: Fail-fast валидация ticket до выполнения любых вычислений
    if not HEX32.fullmatch(ticket):
        abort(400)
        
    key = owner_digest()
    data = request.get_json(silent=True)  # PATCH: silent=True предотвращает краш при невалидном JSON
    
    if not isinstance(data, dict) or set(data.keys()) != {"sheet", "seed"}:
        abort(400)
        
    sheet, seed = data["sheet"], data["seed"]
    
    if not isinstance(sheet, str) or not re.fullmatch(r"^[A-Z0-9=]{32}$", sheet):
        abort(400)
    if not isinstance(seed, str) or not HEX32.fullmatch(seed):
        abort(400)
        
    now = int(time.time())
    with closing(connect()) as db, db:
        db.execute("DELETE FROM shows WHERE expires <= ?", (now,))
        row = db.execute("SELECT owner, sheet, seed FROM shows WHERE id=?", (ticket,)).fetchone()
        
        if row:
            if row != (key, sheet, seed):
                abort(409)
            else:
                # PATCH: Обновляем TTL при идемпотентном запросе с теми же данными
                db.execute("UPDATE shows SET expires=? WHERE id=?", (now + app.config["TTL"], ticket))
        else:
            if db.execute("SELECT count(*) FROM shows").fetchone()[0] >= app.config["LIMIT"]:
                abort(503)
            
            # PATCH: Обработка состояния гонки (Race Condition) при вставке
            try:
                db.execute(
                    "INSERT INTO shows VALUES (?, ?, ?, ?, ?)",
                    (ticket, key, sheet, seed, now + app.config["TTL"]),
                )
            except sqlite3.IntegrityError:
                abort(409)  # Возвращаем 409 Conflict вместо 500 Internal Server Error
                
    return {"id": ticket}, 200 if row else 201

@app.route("/api/shows/<ticket>", methods=["GET", "DELETE"])
@app.get("/api/shows/<ticket>/monitor", defaults={"public": True})
def show(ticket, public=False):
    # PATCH: Строгая валидация ticket для предотвращения DoS и загрязнения логов
    if not HEX32.fullmatch(ticket):
        abort(400)
        
    with closing(connect()) as db, db:
        row = db.execute(
            "SELECT owner, sheet, seed FROM shows WHERE id=? AND expires>?",
            (ticket, int(time.time())),
        ).fetchone()
        
        if not row:
            abort(404)
            
        key, sheet, seed = row
        
        if not public and not compare_digest(owner_digest(), key):
            abort(403)
            
        if request.method == "DELETE":
            db.execute("DELETE FROM shows WHERE id=? AND owner=?", (ticket, key))
            return "", 204
            
    watts, panels = rehearsal(sheet, int(seed, 16))
    
    if public:
        return {"panels": [p.tolist() for p in panels]}
    return {"sheet": sheet, "seed": seed, "watts": watts}

@app.after_request
def no_cache(response):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response
