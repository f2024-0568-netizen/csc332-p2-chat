import struct

HEADER = struct.Struct("!2sBBI")   # magic, version, type, payload length
MAGIC, VERSION = b"P2", 1
MAX_PAYLOAD = 64 * 1024

def send_frame(sock, msg_type, payload):
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("payload too large")
    sock.sendall(HEADER.pack(MAGIC, VERSION, msg_type, len(payload)) + payload)

def recv_exact(sock, n):
    data = bytearray()
    while len(data) < n:
        part = sock.recv(n - len(data))
        if not part:
            raise ConnectionError("connection closed")
        data += part
    return bytes(data)

def recv_frame(sock):
    magic, version, msg_type, length = HEADER.unpack(recv_exact(sock, HEADER.size))
    if magic != MAGIC or version != VERSION or length > MAX_PAYLOAD:
        raise ValueError("bad header")
    return msg_type, recv_exact(sock, length)
