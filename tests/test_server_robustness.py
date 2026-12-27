"""Starts the real server and sends it bad input. It must stay up and keep serving."""
import json
import os
import random
import socket
import subprocess
import sys
import tempfile
import time
import unittest

from protocol import HEADER, MAGIC, VERSION, recv_frame, send_frame

REGISTER, LOGIN, AUTH_OK, ERROR, MSG = 2, 3, 4, 5, 1
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]

class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.port = free_port()
        config = os.path.join(cls.dir.name, "config.json")
        with open(config, "w") as f:
            json.dump({"discovery_port": free_port()}, f)
        cls.proc = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "server.py"), "--host", "127.0.0.1",
             "--port", str(cls.port), "--users", os.path.join(cls.dir.name, "u.json"),
             "--db", os.path.join(cls.dir.name, "c.db"), "--config", config,
             "--log", os.path.join(cls.dir.name, "s.log")],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=ROOT)
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", cls.port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait()
        cls.dir.cleanup()

    def connect(self):
        return socket.create_connection(("127.0.0.1", self.port), timeout=3)

    def login(self, name):
        s = self.connect()
        send_frame(s, REGISTER, json.dumps({"username": name, "password": "pw"}).encode())
        self.assertEqual(recv_frame(s)[0], AUTH_OK)
        return s

    def assert_server_alive(self):
        self.assertIsNone(self.proc.poll(), "server process died")
        s = self.login("alive%d" % random.randrange(10**9))
        s.close()

    def test_garbage_bytes(self):
        s = self.connect()
        s.sendall(os.urandom(500))
        s.close()
        self.assert_server_alive()

    def test_oversized_length_field(self):
        s = self.connect()
        s.sendall(HEADER.pack(MAGIC, VERSION, 1, 4_000_000_000))
        time.sleep(0.2)
        s.close()
        self.assert_server_alive()

    def test_truncated_frame(self):
        s = self.connect()
        s.sendall(HEADER.pack(MAGIC, VERSION, 1, 100) + b"short")
        s.close()
        self.assert_server_alive()

    def test_bad_json_before_login(self):
        s = self.connect()
        for body in (b"not json", b"[1,2]", b'"text"', b"null", b"{"):
            send_frame(s, LOGIN, body)
            self.assertEqual(recv_frame(s)[0], ERROR)
        s.close()
        self.assert_server_alive()

    def test_wrong_password_refused(self):
        self.login("carol").close()
        s = self.connect()
        send_frame(s, LOGIN, json.dumps({"username": "carol", "password": "bad"}).encode())
        self.assertEqual(recv_frame(s)[0], ERROR)
        s.close()

    def test_malformed_messages_after_login(self):
        s = self.login("dave")
        bodies = [b"nope", b"[]", b'"x"', b"null", b'{"to": 5}', b'{"text": "x"}', b"\xff\xfe"]
        for msg_type in (1, 6, 7, 8, 9, 10, 11, 99):
            for body in bodies:
                send_frame(s, msg_type, body)
        time.sleep(0.5)
        s.close()
        self.assert_server_alive()

    def test_random_frame_fuzz(self):
        rng = random.Random(1)
        s = self.login("erin")
        for _ in range(300):
            send_frame(s, rng.randrange(0, 20), os.urandom(rng.randrange(0, 200)))
        time.sleep(0.5)
        s.close()
        self.assert_server_alive()

    def test_chat_between_two_users_still_works(self):
        a, b = self.login("frank"), self.login("grace")
        send_frame(a, MSG, json.dumps({"to": "grace", "text": "hi", "id": "1"}).encode())
        msg_type, payload = recv_frame(b)
        self.assertEqual(msg_type, MSG)
        self.assertEqual(json.loads(payload)["text"], "hi")
        a.close()
        b.close()

    def test_message_to_offline_user_is_saved(self):
        a = self.login("heidi")
        send_frame(a, MSG, json.dumps({"to": "nobody-here", "text": "hi"}).encode())
        msg_type, payload = recv_frame(a)
        self.assertEqual(msg_type, ERROR)
        self.assertIn(b"saved", payload)
        a.close()

if __name__ == "__main__":
    unittest.main()
