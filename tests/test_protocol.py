import socket
import struct
import unittest

from protocol import HEADER, MAGIC, MAX_PAYLOAD, VERSION, recv_frame, send_frame

class FramingTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b = socket.socketpair()

    def tearDown(self):
        self.a.close()
        self.b.close()

    def test_round_trip(self):
        send_frame(self.a, 3, b'{"x": 1}')
        self.assertEqual(recv_frame(self.b), (3, b'{"x": 1}'))

    def test_empty_payload(self):
        send_frame(self.a, 4, b"")
        self.assertEqual(recv_frame(self.b), (4, b""))

    def test_two_frames_back_to_back(self):
        send_frame(self.a, 1, b"one")
        send_frame(self.a, 2, b"two")
        self.assertEqual(recv_frame(self.b), (1, b"one"))
        self.assertEqual(recv_frame(self.b), (2, b"two"))

    def test_oversized_payload_refused_on_send(self):
        with self.assertRaises(ValueError):
            send_frame(self.a, 1, bytes(MAX_PAYLOAD + 1))

    def test_bad_magic_rejected(self):
        self.a.sendall(b"XX" + bytes(6))
        with self.assertRaises(ValueError):
            recv_frame(self.b)

    def test_bad_version_rejected(self):
        self.a.sendall(HEADER.pack(MAGIC, VERSION + 1, 1, 0))
        with self.assertRaises(ValueError):
            recv_frame(self.b)

    def test_oversized_length_in_header_rejected(self):
        self.a.sendall(HEADER.pack(MAGIC, VERSION, 1, MAX_PAYLOAD + 1))
        with self.assertRaises(ValueError):
            recv_frame(self.b)

    def test_connection_closed_mid_frame(self):
        self.a.sendall(HEADER.pack(MAGIC, VERSION, 1, 10) + b"abc")
        self.a.close()
        with self.assertRaises(ConnectionError):
            recv_frame(self.b)

if __name__ == "__main__":
    unittest.main()
