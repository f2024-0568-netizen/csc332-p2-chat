import json
import socket
import struct
import threading
import time

DISCOVER, ANNOUNCE, HEARTBEAT, PRESENCE = "DISCOVER", "ANNOUNCE", "HEARTBEAT", "PRESENCE"

def _send(sock, kind, addr, **fields):
    sock.sendto(json.dumps({"type": kind, **fields}).encode(), addr)

def _read(data):
    try:
        message = json.loads(data)
        return message if isinstance(message, dict) else None
    except (ValueError, RecursionError):
        return None

class PresenceServer:
    """UDP side of the server: answers discovery and tracks heartbeats."""

    def __init__(self, config, bind_host="0.0.0.0"):
        self.config = config
        self.last_seen = {}                      # username -> time of last heartbeat
        self.lock = threading.Lock()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((bind_host, config["discovery_port"]))
        group = socket.inet_aton(config["discovery_group"])
        try:
            self.sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                                 struct.pack("4s4s", group, socket.inet_aton("0.0.0.0")))
        except OSError as e:
            print("could not join multicast group:", e)

    def online(self):
        limit = time.time() - self.config["offline_after_seconds"]
        with self.lock:
            return sorted(u for u, t in self.last_seen.items() if t >= limit)

    def run(self):
        while True:
            data, addr = self.sock.recvfrom(2048)
            message = _read(data)
            if message is None:
                continue
            if message.get("type") == DISCOVER:
                _send(self.sock, ANNOUNCE, addr, tcp_port=self.config["tcp_port"])
            elif message.get("type") == HEARTBEAT and isinstance(message.get("user"), str):
                with self.lock:
                    self.last_seen[message["user"][:30]] = time.time()
                _send(self.sock, PRESENCE, addr, online=self.online())

def find_server(config, timeout=3.0, tries=3):
    """Send DISCOVER to the multicast group and return (host, tcp_port) or None."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
    sock.settimeout(timeout)
    for _ in range(tries):
        _send(sock, DISCOVER, (config["discovery_group"], config["discovery_port"]))
        try:
            data, addr = sock.recvfrom(2048)
        except socket.timeout:
            continue
        message = _read(data)
        if message and message.get("type") == ANNOUNCE:
            return addr[0], int(message["tcp_port"])
    return None

def heartbeat_loop(config, server_host, username, on_change):
    """Send a heartbeat every few seconds; call on_change(list) when the online list changes."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(config["heartbeat_seconds"])
    previous = None
    while True:
        _send(sock, HEARTBEAT, (server_host, config["discovery_port"]), user=username)
        try:
            data, _ = sock.recvfrom(4096)
            message = _read(data)
            if message and message.get("type") == PRESENCE:
                names = message.get("online", [])
                if names != previous:
                    on_change(names, previous)
                    previous = names
        except socket.timeout:
            pass
        time.sleep(config["heartbeat_seconds"])
