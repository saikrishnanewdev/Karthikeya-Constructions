#!/usr/bin/env python3
"""Karthikeyaa Constructions - self-hosted site + local SQLite database.

Stdlib only. Serves the built React client (client/dist), a small JSON API,
and uploaded project images. Replaces Supabase entirely.
"""
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

BASE = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DATA_DIR", BASE / "data"))
DIST = Path(os.environ.get("DIST_DIR", BASE.parent / "client" / "dist"))
UPLOADS = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "karthikeyaa.db"
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8130"))
SETUP_WINDOW_SECONDS = 2 * 60 * 60

SEED_SERVICES = [
    ("Residential", "Custom homes, villas and apartment complexes built with attention to detail and comfort."),
    ("Commercial", "Office buildings, retail spaces and hospitality projects delivered on time and on budget."),
    ("Industrial", "Warehouses, factories and infrastructure built for strength and scale."),
]
SEED_PROJECTS = [
    ("Skyline Towers", "Commercial", 2024, "completed",
     "https://images.unsplash.com/photo-1486406146926-c627a92ad1ab?w=900&q=80"),
    ("Green Villa Estate", "Residential", 2023, "completed",
     "https://images.unsplash.com/photo-1600585154340-be6161a56a0c?w=900&q=80"),
    ("Metro Industrial Park", "Industrial", 2024, "ongoing",
     "https://images.unsplash.com/photo-1581094794329-c8112a89af12?w=900&q=80"),
]


def db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOADS.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = db()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS projects(
          id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
          category TEXT, year INTEGER, status TEXT DEFAULT 'ongoing', image TEXT);
        CREATE TABLE IF NOT EXISTS services(
          id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, description TEXT);
        CREATE TABLE IF NOT EXISTS inquiries(
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, email TEXT,
          phone TEXT, message TEXT, created_at TEXT DEFAULT (datetime('now')));
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS sessions(
          token TEXT PRIMARY KEY, expires INTEGER);
        """
    )
    if conn.execute("SELECT COUNT(*) FROM services").fetchone()[0] == 0:
        conn.executemany("INSERT INTO services(title,description) VALUES(?,?)", SEED_SERVICES)
    if conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0:
        conn.executemany(
            "INSERT INTO projects(title,category,year,status,image) VALUES(?,?,?,?,?)",
            SEED_PROJECTS,
        )
    if not get_setting(conn, "setup_until"):
        set_setting(conn, "setup_until", str(int(time.time()) + SETUP_WINDOW_SECONDS))
    conn.commit()
    conn.close()


def get_setting(conn, key):
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def set_setting(conn, key, value):
    conn.execute(
        "INSERT INTO settings(key,value) VALUES(?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000)
    return f"{salt}${digest.hex()}"


def check_password(password, stored):
    if not stored or "$" not in stored:
        return False
    salt = stored.split("$", 1)[0]
    return hmac.compare_digest(hash_password(password, salt), stored)


login_attempts = {}


class Handler(BaseHTTPRequestHandler):
    server_version = "Karthikeyaa/1.0"

    def log_message(self, fmt, *args):
        pass

    # ---------- helpers ----------
    def send_json(self, obj, status=200):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.security_headers()
        self.end_headers()
        self.wfile.write(body)

    def security_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 1_000_000:
            return {}
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            return {}

    def authed(self, conn):
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return False
        row = conn.execute(
            "SELECT expires FROM sessions WHERE token=?", (auth[7:],)
        ).fetchone()
        return bool(row and row[0] > time.time())

    # ---------- routing ----------
    def do_GET(self):
        path = urlparse(self.path).path
        if path.startswith("/api/"):
            return self.api_get(path)
        return self.serve_static(path)

    def do_POST(self):
        path = urlparse(self.path).path
        if path.startswith("/api/"):
            return self.api_write("POST", path)
        return self.send_json({"error": "Not found"}, 404)

    def do_PUT(self):
        path = urlparse(self.path).path
        if path.startswith("/api/"):
            return self.api_write("PUT", path)
        return self.send_json({"error": "Not found"}, 404)

    def do_DELETE(self):
        path = urlparse(self.path).path
        if path.startswith("/api/"):
            return self.api_write("DELETE", path)
        return self.send_json({"error": "Not found"}, 404)

    def api_get(self, path):
        conn = db()
        try:
            if path == "/api/projects":
                rows = conn.execute("SELECT * FROM projects ORDER BY id").fetchall()
                return self.send_json([dict(r) for r in rows])
            if path == "/api/services":
                rows = conn.execute("SELECT * FROM services ORDER BY id").fetchall()
                return self.send_json([dict(r) for r in rows])
            if path == "/api/admin/status":
                has_pw = bool(get_setting(conn, "admin_password"))
                setup_until = int(get_setting(conn, "setup_until") or 0)
                return self.send_json(
                    {"setup_needed": not has_pw, "setup_open": (not has_pw and time.time() < setup_until)}
                )
            if path == "/api/admin/inquiries":
                if not self.authed(conn):
                    return self.send_json({"error": "Unauthorized"}, 401)
                rows = conn.execute(
                    "SELECT * FROM inquiries ORDER BY id DESC"
                ).fetchall()
                return self.send_json([dict(r) for r in rows])
            return self.send_json({"error": "Not found"}, 404)
        finally:
            conn.close()

    def api_write(self, method, path):
        conn = db()
        try:
            if method == "POST" and path == "/api/inquiries":
                data = self.read_json()
                name = str(data.get("name", "")).strip()[:200]
                email = str(data.get("email", "")).strip()[:200]
                phone = str(data.get("phone", "")).strip()[:50]
                message = str(data.get("message", "")).strip()[:5000]
                if not name or not email or not message:
                    return self.send_json({"error": "Missing fields"}, 400)
                conn.execute(
                    "INSERT INTO inquiries(name,email,phone,message) VALUES(?,?,?,?)",
                    (name, email, phone, message),
                )
                conn.commit()
                return self.send_json({"ok": True})

            if method == "POST" and path == "/api/admin/setup":
                if get_setting(conn, "admin_password"):
                    return self.send_json({"error": "Already set up"}, 400)
                if time.time() > int(get_setting(conn, "setup_until") or 0):
                    return self.send_json({"error": "Setup window closed"}, 403)
                password = str(self.read_json().get("password", ""))
                if len(password) < 6:
                    return self.send_json({"error": "Password must be at least 6 characters"}, 400)
                set_setting(conn, "admin_password", hash_password(password))
                conn.commit()
                return self.send_json({"ok": True})

            if method == "POST" and path == "/api/admin/login":
                ip = self.client_address[0]
                now = time.time()
                attempts = [t for t in login_attempts.get(ip, []) if now - t < 600]
                if len(attempts) >= 10:
                    return self.send_json({"error": "Too many attempts. Try later."}, 429)
                password = str(self.read_json().get("password", ""))
                if not check_password(password, get_setting(conn, "admin_password")):
                    attempts.append(now)
                    login_attempts[ip] = attempts
                    return self.send_json({"error": "Wrong password"}, 401)
                token = secrets.token_urlsafe(32)
                conn.execute(
                    "INSERT INTO sessions(token,expires) VALUES(?,?)",
                    (token, int(now) + 7 * 24 * 3600),
                )
                conn.commit()
                return self.send_json({"token": token})

            # everything below needs admin auth
            if not self.authed(conn):
                return self.send_json({"error": "Unauthorized"}, 401)

            if method == "POST" and path == "/api/admin/change-password":
                data = self.read_json()
                if not check_password(str(data.get("current", "")), get_setting(conn, "admin_password")):
                    return self.send_json({"error": "Current password is wrong"}, 401)
                new = str(data.get("next", ""))
                if len(new) < 6:
                    return self.send_json({"error": "New password must be at least 6 characters"}, 400)
                set_setting(conn, "admin_password", hash_password(new))
                conn.execute("DELETE FROM sessions")
                conn.commit()
                return self.send_json({"ok": True})

            if method == "POST" and path == "/api/admin/upload":
                return self.handle_upload()

            if method == "POST" and path == "/api/admin/projects":
                data = self.read_json()
                title = str(data.get("title", "")).strip()
                if not title:
                    return self.send_json({"error": "Title required"}, 400)
                cur = conn.execute(
                    "INSERT INTO projects(title,category,year,status,image) VALUES(?,?,?,?,?)",
                    (title, data.get("category"), data.get("year"),
                     data.get("status", "ongoing"), data.get("image", "")),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM projects WHERE id=?", (cur.lastrowid,)).fetchone()
                return self.send_json(dict(row))

            m = re.fullmatch(r"/api/admin/projects/(\d+)", path)
            if m and method == "PUT":
                data = self.read_json()
                conn.execute(
                    "UPDATE projects SET title=?,category=?,year=?,status=?,image=? WHERE id=?",
                    (data.get("title"), data.get("category"), data.get("year"),
                     data.get("status"), data.get("image", ""), int(m.group(1))),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM projects WHERE id=?", (int(m.group(1)),)).fetchone()
                return self.send_json(dict(row) if row else {"error": "Not found"},
                                      200 if row else 404)
            if m and method == "DELETE":
                conn.execute("DELETE FROM projects WHERE id=?", (int(m.group(1)),))
                conn.commit()
                return self.send_json({"ok": True})

            m = re.fullmatch(r"/api/admin/inquiries/(\d+)", path)
            if m and method == "DELETE":
                conn.execute("DELETE FROM inquiries WHERE id=?", (int(m.group(1)),))
                conn.commit()
                return self.send_json({"ok": True})

            return self.send_json({"error": "Not found"}, 404)
        finally:
            conn.close()

    def handle_upload(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 8 * 1024 * 1024:
            return self.send_json({"error": "File too large (max 8 MB)"}, 400)
        ctype = self.headers.get("Content-Type", "")
        m = re.search(r"boundary=(.+)$", ctype)
        if not m:
            return self.send_json({"error": "Bad upload"}, 400)
        boundary = m.group(1).strip().strip('"').encode()
        body = self.rfile.read(length)
        for part in body.split(b"--" + boundary):
            if b'filename="' not in part:
                continue
            head, _, content = part.partition(b"\r\n\r\n")
            content = content.rstrip(b"\r\n")
            fname = re.search(rb'filename="([^"]*)"', head)
            ext = Path(fname.group(1).decode(errors="ignore")).suffix.lower() if fname else ""
            magic_ok = (
                content[:3] == b"\xff\xd8\xff" or content[:8] == b"\x89PNG\r\n\x1a\n"
                or content[:4] == b"GIF8" or (content[:4] == b"RIFF" and content[8:12] == b"WEBP")
            )
            if ext not in (".jpg", ".jpeg", ".png", ".gif", ".webp") or not magic_ok:
                return self.send_json({"error": "Only JPG, PNG, GIF or WebP images"}, 400)
            name = f"{int(time.time())}-{secrets.token_hex(4)}{ext}"
            (UPLOADS / name).write_bytes(content)
            return self.send_json({"url": f"/uploads/{name}"})
        return self.send_json({"error": "No file found"}, 400)

    def serve_static(self, path):
        if path.startswith("/uploads/"):
            target = (UPLOADS / Path(path).name).resolve()
            if UPLOADS.resolve() not in target.parents or not target.is_file():
                return self.send_json({"error": "Not found"}, 404)
            return self.send_file(target)
        rel = path.lstrip("/") or "index.html"
        target = (DIST / rel).resolve()
        if DIST.resolve() in target.parents and target.is_file():
            return self.send_file(target)
        index = DIST / "index.html"
        if index.is_file():
            return self.send_file(index)
        return self.send_json({"error": "Site not built"}, 500)

    def send_file(self, target):
        data = target.read_bytes()
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        if target.suffix in (".js", ".css") and "/assets/" in str(target):
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        self.security_headers()
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    init_db()
    print(f"Karthikeyaa site on {HOST}:{PORT}, db={DB_PATH}, dist={DIST}", flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
