#!/usr/bin/env python3
"""Kleiner JSON-HTTP-Relay für Lerntrainer-Gruppen (nur Python-Standardbibliothek)."""
import json
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_RE = re.compile(r"^[" + re.escape(ALPHABET) + r"]{5}$")
ROOM_TTL = 6 * 60 * 60
MAX_MEMBERS = 32
MAX_NAME = 32
MAX_BODY = 8192
RATE_LIMIT = 60
RATE_WINDOW = 60
_rooms = {}
_lock = threading.RLock()
_requests = defaultdict(deque)


def _clean_rooms(now=None):
    now = time.time() if now is None else now
    for code in list(_rooms):
        if now - _rooms[code]["activity"] > ROOM_TTL:
            del _rooms[code]


def _new_code():
    return "".join(secrets.choice(ALPHABET) for _ in range(5))


class Handler(BaseHTTPRequestHandler):
    server_version = "IPMA-Relay/1"

    def log_message(self, fmt, *args):
        # Keine IP-, Namens- oder Request-Logs.
        return

    def _json(self, status, data):
        body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _rate_ok(self):
        now = time.time()
        key = self.client_address[0]
        if len(_requests) > 4096:
            for old_key, old_q in list(_requests.items()):
                while old_q and now - old_q[0] > RATE_WINDOW:
                    old_q.popleft()
                if not old_q:
                    _requests.pop(old_key, None)
        q = _requests[key]
        while q and now - q[0] > RATE_WINDOW:
            q.popleft()
        if len(q) >= RATE_LIMIT:
            return False
        q.append(now)
        return True

    def _body(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("Ungültige Content-Length")
        if length < 0 or length > MAX_BODY:
            raise OverflowError("Anfrage zu groß")
        obj = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(obj, dict):
            raise ValueError("JSON-Objekt erwartet")
        return obj

    def do_GET(self):
        if self.path == "/health":
            return self._json(200, {"ok": True})
        match = re.fullmatch(r"/api/rooms/([A-Z0-9]{5})", self.path)
        if not match:
            return self._json(404, {"error": "Endpunkt nicht gefunden"})
        if not self._rate_ok():
            return self._json(429, {"error": "Zu viele Anfragen"})
        code = match.group(1)
        with _lock:
            _clean_rooms()
            room = _rooms.get(code)
            if not room:
                return self._json(404, {"error": "Raum nicht gefunden oder abgelaufen"})
            room["activity"] = time.time()
            return self._json(200, {"code": code, "participants": _snapshot(room)})

    def do_POST(self):
        if not self._rate_ok():
            return self._json(429, {"error": "Zu viele Anfragen"})
        try:
            obj = self._body()
        except OverflowError as e:
            return self._json(413, {"error": str(e)})
        except (ValueError, UnicodeError, json.JSONDecodeError) as e:
            return self._json(400, {"error": "Ungültige Anfrage: " + str(e)})
        if self.path == "/api/rooms":
            with _lock:
                _clean_rooms()
                for _ in range(100):
                    code = _new_code()
                    if code not in _rooms:
                        break
                else:
                    return self._json(503, {"error": "Kein freier Code"})
                now = time.time()
                _rooms[code] = {"activity": now, "members": {}}
            return self._json(201, {"code": code})
        if self.path == "/api/join":
            code = str(obj.get("code", "")).upper()
            name = str(obj.get("name", "")).strip()
            if not CODE_RE.fullmatch(code):
                return self._json(400, {"error": "Ungültiger Raumcode"})
            if not name or len(name) > MAX_NAME or any(ord(c) < 32 for c in name):
                return self._json(400, {"error": "Name muss 1 bis 32 Zeichen enthalten"})
            with _lock:
                _clean_rooms()
                room = _rooms.get(code)
                if not room:
                    return self._json(404, {"error": "Raum nicht gefunden oder abgelaufen"})
                if len(room["members"]) >= MAX_MEMBERS:
                    return self._json(409, {"error": "Raum ist voll"})
                token = secrets.token_urlsafe(18)
                room["members"][token] = {"name": name, "joined": time.time(), "answered": 0, "correct": 0, "history": []}
                room["activity"] = time.time()
                return self._json(200, {"token": token, "participants": _snapshot(room)})
        if self.path == "/api/progress":
            code = str(obj.get("code", "")).upper()
            token = str(obj.get("token", ""))
            try:
                answered, correct = int(obj.get("answered", 0)), int(obj.get("correct", 0))
            except (ValueError, TypeError):
                return self._json(400, {"error": "Fortschrittswerte ungültig"})
            if not CODE_RE.fullmatch(code) or answered < 0 or correct < 0 or correct > answered or answered > 100000:
                return self._json(400, {"error": "Ungültiger Code oder Fortschritt"})
            with _lock:
                _clean_rooms()
                room = _rooms.get(code)
                if not room or token not in room["members"]:
                    return self._json(404, {"error": "Raum oder Teilnehmer nicht gefunden"})
                member = room["members"][token]
                now = time.time()
                member.update(answered=answered, correct=correct)
                member["history"].append({"time": now, "answered": answered, "correct": correct})
                member["history"] = member["history"][-600:]
                room["activity"] = now
                return self._json(200, {"participants": _snapshot(room)})
        return self._json(404, {"error": "Endpunkt nicht gefunden"})


def _snapshot(room):
    return [{"name": m["name"], "joined": m["joined"], "answered": m["answered"], "correct": m["correct"], "history": list(m["history"])} for m in room["members"].values()]


def make_server(host="0.0.0.0", port=None):
    return ThreadingHTTPServer((host, int(port or os.environ.get("PORT", "8080"))), Handler)


if __name__ == "__main__":
    httpd = make_server()
    print("IPMA Relay listening on port", httpd.server_address[1], flush=True)
    httpd.serve_forever()
