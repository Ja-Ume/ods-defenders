#!/usr/bin/env python3
"""ODS Defenders: servidor HTTP y backend de cuentas/puntuaciones.

Solo usa la biblioteca estándar de Python. La base SQLite queda en ./data/ods_defenders.sqlite3
(o en ODS_DB_PATH si se configura una ruta persistente en un hosting).
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get('ODS_DB_PATH', ROOT / 'data' / 'ods_defenders.sqlite3'))
SESSION_DAYS = 30
MAX_BODY = 16 * 1024
USERNAME_RE = re.compile(r'^[A-Za-z0-9_]{3,20}$')
DIFFICULTIES = {'easy': (40, 0), 'med': (60, 1), 'hard': (80, 2), 'chaos': (100, 3)}
MODES = {'std', 'rev', 'half'}
RATE_LIMITS: dict[tuple[str, str], list[float]] = {}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def db_connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    conn.execute('PRAGMA journal_mode=WAL')
    conn.execute('PRAGMA busy_timeout=15000')
    return conn


@contextmanager
def database():
    conn = db_connect()
    try:
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    with database() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS users (
          id TEXT PRIMARY KEY,
          username TEXT NOT NULL,
          username_key TEXT NOT NULL UNIQUE,
          password_salt BLOB NOT NULL,
          password_hash BLOB NOT NULL,
          points INTEGER NOT NULL DEFAULT 0 CHECK(points >= 0),
          medals TEXT NOT NULL DEFAULT '{}',
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS users_ranking_idx ON users(points DESC, updated_at ASC, username_key ASC);
        CREATE TABLE IF NOT EXISTS auth_sessions (
          token_hash TEXT PRIMARY KEY,
          user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          created_at REAL NOT NULL,
          expires_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS auth_sessions_user_idx ON auth_sessions(user_id);
        CREATE TABLE IF NOT EXISTS game_matches (
          id TEXT PRIMARY KEY,
          user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          map_id TEXT NOT NULL,
          difficulty TEXT NOT NULL,
          mode TEXT NOT NULL,
          max_rounds INTEGER NOT NULL,
          rounds_completed INTEGER NOT NULL DEFAULT 0,
          started_at REAL NOT NULL,
          last_round_at REAL NOT NULL,
          completed_at REAL,
          points_awarded INTEGER,
          rounds_scored INTEGER,
          outcome TEXT
        );
        CREATE INDEX IF NOT EXISTS matches_user_idx ON game_matches(user_id, started_at DESC);
        ''')


def password_hash(password: str, salt: bytes | None = None) -> tuple[bytes, bytes]:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode('utf-8'), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return salt, digest


def limited(ip: str, action: str, max_hits: int, window: int) -> bool:
    now = time.time()
    key = (ip, action)
    hits = [t for t in RATE_LIMITS.get(key, []) if now - t < window]
    if len(hits) >= max_hits:
        RATE_LIMITS[key] = hits
        return True
    hits.append(now)
    RATE_LIMITS[key] = hits
    return False


def safe_profile(row: sqlite3.Row) -> dict:
    return {
        'id': row['id'], 'username': row['username'], 'points': int(row['points']),
        'medals': json.loads(row['medals'] or '{}'), 'updated_at': row['updated_at']
    }


class ODSHandler(BaseHTTPRequestHandler):
    server_version = 'ODSDefenders/1.0'

    def log_message(self, fmt: str, *args) -> None:
        # No se registran cuerpos, contraseñas ni tokens.
        super().log_message(fmt, *args)

    def end_headers(self) -> None:
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'")
        self.send_header('Referrer-Policy', 'same-origin')
        self.send_header('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
        self.send_header('Cache-Control', 'no-store' if self.path.startswith('/api/') else 'no-cache')
        super().end_headers()

    def send_json(self, status: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def read_json(self) -> dict:
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            raise ValueError('Solicitud no válida.')
        if length < 1 or length > MAX_BODY:
            raise ValueError('Tamaño de solicitud no válido.')
        raw = self.rfile.read(length)
        try:
            value = json.loads(raw.decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError('El cuerpo JSON no es válido.')
        if not isinstance(value, dict):
            raise ValueError('Solicitud no válida.')
        return value

    def client_ip(self) -> str:
        # No confiar en X-Forwarded-For salvo que el servidor esté detrás de un proxy confiable.
        return self.client_address[0]

    def current_user(self, db: sqlite3.Connection) -> sqlite3.Row | None:
        auth = self.headers.get('Authorization', '')
        if not auth.startswith('Bearer '):
            return None
        raw_token = auth[7:].strip()
        if len(raw_token) < 40 or len(raw_token) > 200:
            return None
        token_hash = hashlib.sha256(raw_token.encode('ascii', 'ignore')).hexdigest()
        row = db.execute('''SELECT u.* FROM auth_sessions s JOIN users u ON u.id=s.user_id
                            WHERE s.token_hash=? AND s.expires_at>?''', (token_hash, time.time())).fetchone()
        return row

    def issue_session(self, db: sqlite3.Connection, user_id: str) -> str:
        token = secrets.token_urlsafe(48)
        token_hash = hashlib.sha256(token.encode('ascii')).hexdigest()
        now = time.time()
        db.execute('DELETE FROM auth_sessions WHERE expires_at < ?', (now,))
        db.execute('INSERT INTO auth_sessions(token_hash,user_id,created_at,expires_at) VALUES(?,?,?,?)',
                   (token_hash, user_id, now, now + SESSION_DAYS * 86400))
        return token

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith('/api/'):
            self.handle_api_get(parsed.path, parse_qs(parsed.query))
            return
        self.serve_static(parsed.path)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if not path.startswith('/api/'):
            self.send_json(404, {'error': 'Ruta no encontrada.'})
            return
        try:
            body = self.read_json()
            self.handle_api_post(path, body)
        except ValueError as exc:
            self.send_json(400, {'error': str(exc)})
        except sqlite3.IntegrityError:
            self.send_json(409, {'error': 'Ese nombre de usuario ya está registrado.'})
        except Exception as exc:
            print('API error:', type(exc).__name__, str(exc))
            self.send_json(500, {'error': 'Error interno del servidor. Inténtalo de nuevo.'})

    def handle_api_get(self, path: str, query: dict) -> None:
        if path == '/api/health':
            self.send_json(200, {'ok': True, 'service': 'ODS Defenders backend', 'time': utc_now()})
            return
        with database() as db:
            user = self.current_user(db)
            if path == '/api/me':
                if not user:
                    self.send_json(401, {'error': 'Sesión no válida. Inicia sesión de nuevo.'})
                    return
                self.send_json(200, {'user': {'id': user['id'], 'username': user['username']}, 'profile': safe_profile(user)})
                return
            if path == '/api/leaderboard':
                if not user:
                    self.send_json(401, {'error': 'Debes iniciar sesión para consultar el ranking.'})
                    return
                try:
                    limit = max(1, min(100, int((query.get('limit') or ['50'])[0])))
                except ValueError:
                    limit = 50
                rows = db.execute('''SELECT id, username, points, updated_at,
                    ROW_NUMBER() OVER (ORDER BY points DESC, updated_at ASC, username_key ASC) AS position
                    FROM users ORDER BY points DESC, updated_at ASC, username_key ASC''').fetchall()
                visible = []
                my_row = None
                for row in rows:
                    item = {'position': int(row['position']), 'user_id': row['id'], 'username': row['username'],
                            'points': int(row['points']), 'is_me': row['id'] == user['id']}
                    if row['position'] <= limit:
                        visible.append(item)
                    if item['is_me']:
                        my_row = item
                if my_row and my_row['position'] > limit:
                    visible.append(my_row)
                self.send_json(200, {'rows': visible})
                return
        self.send_json(404, {'error': 'Ruta no encontrada.'})

    def handle_api_post(self, path: str, body: dict) -> None:
        if path in ('/api/register', '/api/login'):
            ip = self.client_ip()
            action = 'register' if path.endswith('register') else 'login'
            if limited(ip, action, 5 if action == 'register' else 12, 3600 if action == 'register' else 900):
                self.send_json(429, {'error': 'Demasiados intentos. Espera un poco y vuelve a intentarlo.'})
                return
            username = str(body.get('username', '')).strip()
            password = body.get('password', '')
            if not USERNAME_RE.fullmatch(username):
                self.send_json(400, {'error': 'El nombre debe tener entre 3 y 20 caracteres y usar solo letras, números o guion bajo.'})
                return
            if not isinstance(password, str) or len(password) < 8 or len(password) > 128:
                self.send_json(400, {'error': 'La contraseña debe tener entre 8 y 128 caracteres.'})
                return
            username_key = username.lower()
            with database() as db:
                db.execute('BEGIN IMMEDIATE')
                row = db.execute('SELECT * FROM users WHERE username_key=?', (username_key,)).fetchone()
                if action == 'register':
                    if row:
                        db.rollback()
                        self.send_json(409, {'error': 'Ese nombre de usuario ya está registrado.'})
                        return
                    salt, digest = password_hash(password)
                    user_id = str(uuid.uuid4())
                    now = utc_now()
                    db.execute('''INSERT INTO users(id,username,username_key,password_salt,password_hash,points,medals,created_at,updated_at)
                                  VALUES(?,?,?,?,?,0,'{}',?,?)''', (user_id, username, username_key, salt, digest, now, now))
                    row = db.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
                else:
                    if not row:
                        db.rollback()
                        self.send_json(401, {'error': 'Nombre de usuario o contraseña incorrectos.'})
                        return
                    _, candidate = password_hash(password, row['password_salt'])
                    if not hmac.compare_digest(candidate, row['password_hash']):
                        db.rollback()
                        self.send_json(401, {'error': 'Nombre de usuario o contraseña incorrectos.'})
                        return
                token = self.issue_session(db, row['id'])
                db.commit()
            self.send_json(201 if action == 'register' else 200,
                           {'token': token, 'user': {'id': row['id'], 'username': row['username']}, 'profile': safe_profile(row)})
            return

        with database() as db:
            db.execute('BEGIN IMMEDIATE')
            user = self.current_user(db)
            if not user:
                db.rollback()
                self.send_json(401, {'error': 'Sesión no válida. Inicia sesión de nuevo.'})
                return

            if path == '/api/logout':
                auth = self.headers.get('Authorization', '')
                raw_token = auth[7:].strip()
                token_hash = hashlib.sha256(raw_token.encode('ascii', 'ignore')).hexdigest()
                db.execute('DELETE FROM auth_sessions WHERE token_hash=?', (token_hash,))
                db.commit()
                self.send_json(200, {'ok': True})
                return

            if path == '/api/matches/start':
                map_id = str(body.get('map_id', ''))
                difficulty = str(body.get('difficulty', ''))
                mode = str(body.get('mode', ''))
                if not re.fullmatch(r'[a-z0-9_-]{2,40}', map_id):
                    db.rollback(); self.send_json(400, {'error': 'Mapa no válido.'}); return
                if difficulty not in DIFFICULTIES or mode not in MODES:
                    db.rollback(); self.send_json(400, {'error': 'La dificultad o el modo no participan en el ranking.'}); return
                # Evita automatizaciones que abran cientos de partidas sin cerrarlas.
                active = db.execute('SELECT COUNT(*) AS n FROM game_matches WHERE user_id=? AND completed_at IS NULL', (user['id'],)).fetchone()['n']
                if active >= 5:
                    db.rollback(); self.send_json(429, {'error': 'Tienes demasiadas partidas abiertas. Termina una antes de comenzar otra.'}); return
                rounds, _ = DIFFICULTIES[difficulty]
                match_id = str(uuid.uuid4())
                now = time.time()
                db.execute('''INSERT INTO game_matches(id,user_id,map_id,difficulty,mode,max_rounds,started_at,last_round_at)
                              VALUES(?,?,?,?,?,?,?,?)''', (match_id, user['id'], map_id, difficulty, mode, rounds, now, now))
                db.commit()
                self.send_json(201, {'match_id': match_id, 'max_rounds': rounds})
                return

            if path == '/api/matches/round':
                match_id = str(body.get('match_id', ''))
                try: round_number = int(body.get('round'))
                except (TypeError, ValueError): round_number = -1
                match = db.execute('SELECT * FROM game_matches WHERE id=? AND user_id=?', (match_id, user['id'])).fetchone()
                if not match:
                    db.rollback(); self.send_json(404, {'error': 'Partida no encontrada.'}); return
                if match['completed_at'] is not None:
                    db.rollback(); self.send_json(409, {'error': 'La partida ya está cerrada.'}); return
                if time.time() - match['last_round_at'] < 1:
                    db.rollback(); self.send_json(429, {'error': 'El servidor ha rechazado una ronda demasiado rápida.'}); return
                if round_number != match['rounds_completed'] + 1 or round_number > match['max_rounds']:
                    db.rollback(); self.send_json(400, {'error': 'Secuencia de rondas no válida.'}); return
                now = time.time()
                db.execute('UPDATE game_matches SET rounds_completed=?,last_round_at=? WHERE id=?', (round_number, now, match_id))
                db.commit()
                self.send_json(200, {'ok': True, 'rounds_completed': round_number})
                return

            if path == '/api/matches/finish':
                match_id = str(body.get('match_id', ''))
                won = bool(body.get('won', False))
                match = db.execute('SELECT * FROM game_matches WHERE id=? AND user_id=?', (match_id, user['id'])).fetchone()
                if not match:
                    db.rollback(); self.send_json(404, {'error': 'Partida no encontrada.'}); return
                if match['completed_at'] is not None:
                    latest = db.execute('SELECT points,updated_at FROM users WHERE id=?', (user['id'],)).fetchone()
                    db.commit()
                    self.send_json(200, {'points_awarded': match['points_awarded'] or 0, 'total_points': int(latest['points']),
                                         'updated_at': latest['updated_at'], 'rounds_completed': match['rounds_scored'] or match['rounds_completed']})
                    return
                if time.time() - match['started_at'] > 7 * 86400:
                    db.rollback(); self.send_json(400, {'error': 'La sesión de partida ha caducado.'}); return
                if won and match['rounds_completed'] != match['max_rounds']:
                    db.rollback(); self.send_json(400, {'error': 'El servidor no ha registrado todas las rondas necesarias para validar la victoria.'}); return
                score_rounds = match['rounds_completed'] if won else min(match['rounds_completed'] + 1, match['max_rounds'])
                diff_index = DIFFICULTIES[match['difficulty']][1]
                multiplier = (1 + diff_index * 0.5) * (1.6 if won else 1.0) * (1.0 if match['mode'] == 'std' else 0.8)
                awarded = int(score_rounds * multiplier)
                now_text = utc_now()
                db.execute('UPDATE users SET points=points+?,updated_at=? WHERE id=?', (awarded, now_text, user['id']))
                outcome = 'victory' if won else 'defeat'
                db.execute('''UPDATE game_matches SET completed_at=?,points_awarded=?,rounds_scored=?,outcome=? WHERE id=?''',
                           (time.time(), awarded, score_rounds, outcome, match_id))
                if won:
                    medals = json.loads(user['medals'] or '{}')
                    medals[f"{match['map_id']}:{match['difficulty']}:{match['mode']}"] = 1
                    db.execute('UPDATE users SET medals=? WHERE id=?', (json.dumps(medals), user['id']))
                updated = db.execute('SELECT points,updated_at FROM users WHERE id=?', (user['id'],)).fetchone()
                db.commit()
                self.send_json(200, {'points_awarded': awarded, 'total_points': int(updated['points']),
                                     'updated_at': updated['updated_at'], 'rounds_completed': score_rounds})
                return

            if path == '/api/medals':
                medal_key = str(body.get('medal_key', ''))
                # Solo se permite guardar medallas que el servidor ya haya concedido tras una victoria.
                if not re.fullmatch(r'[a-z0-9_-]{2,40}:(easy|med|hard|chaos):(std|rev|half)', medal_key):
                    db.rollback(); self.send_json(400, {'error': 'Medalla no válida.'}); return
                map_id, difficulty, mode = medal_key.split(':')
                victory = db.execute('''SELECT 1 FROM game_matches WHERE user_id=? AND map_id=? AND difficulty=? AND mode=? AND outcome='victory' LIMIT 1''',
                                      (user['id'], map_id, difficulty, mode)).fetchone()
                if not victory:
                    db.rollback(); self.send_json(403, {'error': 'El servidor no ha validado esa medalla.'}); return
                medals = json.loads(user['medals'] or '{}')
                medals[medal_key] = 1
                db.execute('UPDATE users SET medals=?,updated_at=? WHERE id=?', (json.dumps(medals), utc_now(), user['id']))
                db.commit()
                row = db.execute('SELECT * FROM users WHERE id=?', (user['id'],)).fetchone()
                self.send_json(200, {'profile': safe_profile(row)})
                return

        self.send_json(404, {'error': 'Ruta no encontrada.'})

    def serve_static(self, url_path: str) -> None:
        if url_path == '/': url_path = '/index.html'
        decoded = unquote(url_path).lstrip('/')
        target = (ROOT / decoded).resolve()
        if not str(target).startswith(str(ROOT.resolve()) + os.sep) or not target.is_file():
            self.send_response(404); self.send_header('Content-Type', 'text/plain; charset=utf-8'); self.end_headers()
            self.wfile.write(b'Archivo no encontrado'); return
        # No exponer la base de datos, ni documentación interna, ni scripts de arranque.
        if target == DB_PATH.resolve() or 'data' in target.relative_to(ROOT).parts:
            self.send_response(404); self.end_headers(); return
        if target.suffix.lower() in {'.py', '.md', '.sqlite', '.db'}:
            self.send_response(404); self.end_headers(); return
        content = target.read_bytes()
        mime, _ = mimetypes.guess_type(str(target))
        self.send_response(200)
        self.send_header('Content-Type', (mime or 'application/octet-stream') + ('; charset=utf-8' if mime and mime.startswith(('text/', 'application/javascript')) else ''))
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)


def main() -> None:
    parser = argparse.ArgumentParser(description='Servidor local de ODS Defenders')
    parser.add_argument('--host', default=os.environ.get('ODS_HOST', '127.0.0.1'))
    parser.add_argument('--port', type=int, default=int(os.environ.get('PORT', '8080')))
    args = parser.parse_args()
    init_db()
    server = ThreadingHTTPServer((args.host, args.port), ODSHandler)
    print('ODS Defenders está listo.')
    print(f'Juego: http://localhost:{args.port}')
    print(f'Base de datos: {DB_PATH}')
    print('Cierra esta ventana o pulsa Ctrl+C para detener el servidor.')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nCerrando servidor…')
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
