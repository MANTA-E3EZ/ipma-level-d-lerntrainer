import json
import threading
import unittest
import urllib.error
import urllib.request

import main
import server


class RelayIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = server.make_server("127.0.0.1", 0)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=2)

    def setUp(self):
        with server._lock:
            server._rooms.clear()

    def call(self, method, path, data=None):
        raw = None if data is None else json.dumps(data).encode()
        req = urllib.request.Request(self.base + path, data=raw, method=method,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=3) as response:
            return response.status, json.loads(response.read().decode())

    def test_health_and_create(self):
        _, health = self.call("GET", "/health")
        self.assertTrue(health["ok"])
        status, room = self.call("POST", "/api/rooms", {})
        self.assertEqual(status, 201)
        self.assertEqual(len(room["code"]), 5)
        self.assertTrue(set(room["code"]) <= set(main.CODE_ALPHABET))

    def test_three_participants_progress_and_history(self):
        _, room = self.call("POST", "/api/rooms", {})
        code = room["code"]
        joins = [self.call("POST", "/api/join", {"code": code, "name": n})[1]
                 for n in ("Anna", "Bernd", "Chris")]
        self.assertEqual(len(joins), 3)
        for i, joined in enumerate(joins, 1):
            result = self.call("POST", "/api/progress", {
                "code": code, "token": joined["token"], "answered": i * 4, "correct": i * 2
            })[1]
            self.assertEqual(len(result["participants"]), 3)
        _, state = self.call("GET", "/api/rooms/" + code)
        names = {m["name"] for m in state["participants"]}
        self.assertEqual(names, {"Anna", "Bernd", "Chris"})
        for member in state["participants"]:
            self.assertGreater(member["joined"], 0)
            self.assertEqual(len(member["history"]), 1)
            self.assertEqual(member["answered"], member["history"][0]["answered"])

    def test_seed_same_question_order(self):
        bank = main.load_questions()
        a = main.seeded_questions(bank, "A2B3C", len(bank))
        b = main.seeded_questions(bank, "A2B3C", len(bank))
        self.assertEqual(a, b)

    def test_invalid_code_and_missing_room(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("POST", "/api/join", {"code": "A2B0C", "name": "Test"})
        self.assertEqual(caught.exception.code, 400)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("POST", "/api/join", {"code": "A2B3C", "name": "Test"})
        self.assertEqual(caught.exception.code, 404)

    def test_member_limit(self):
        _, room = self.call("POST", "/api/rooms", {})
        previous = server.MAX_MEMBERS
        server.MAX_MEMBERS = 2
        try:
            for name in ("A", "B"):
                self.call("POST", "/api/join", {"code": room["code"], "name": name})
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call("POST", "/api/join", {"code": room["code"], "name": "C"})
            self.assertEqual(caught.exception.code, 409)
        finally:
            server.MAX_MEMBERS = previous

    def test_expiration(self):
        _, room = self.call("POST", "/api/rooms", {})
        with server._lock:
            server._rooms[room["code"]]["activity"] -= server.ROOM_TTL + 1
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.call("GET", "/api/rooms/" + room["code"])
        self.assertEqual(caught.exception.code, 404)

    def test_client_wrapper(self):
        api = main.RelayClient(self.base, timeout=3)
        room = api.create_room()
        joined = api.join_room(room["code"], "Testperson")
        result = api.progress(room["code"], joined["token"], 3, 2)
        self.assertEqual(result["participants"][0]["correct"], 2)


if __name__ == "__main__":
    unittest.main()
