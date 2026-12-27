import argparse
import json
import logging
import os
import socket
import ssl
import threading

from auth import check_login, register
from filetransfer import FILE_CHUNK, FILE_END, FILE_OFFER, ID_LEN
import storage
from config import load_config
from discovery import PresenceServer
from protocol import recv_frame, send_frame

MSG, REGISTER, LOGIN, AUTH_OK, ERROR = 1, 2, 3, 4, 5
HISTORY = 9
GROUP = 10
STATUS = 11
STATUS_KINDS = ("typing", "delivered", "read")

log = logging.getLogger("chat")

DB_PATH = "chat.db"             # set from --db in main()

online = {}                      # username -> (socket, send lock)
online_lock = threading.Lock()

def send_safe(conn, lock, msg_type, payload):
    with lock:
        send_frame(conn, msg_type, payload)

def forward_file(conn, lock, username, routes, msg_type, payload):
    if msg_type == FILE_OFFER:
        try:
            offer = json.loads(payload)
            to, transfer_id = str(offer["to"]), str(offer["id"])
            offer["name"] = str(offer["name"])[-100:]
            offer["from"] = username
        except (ValueError, KeyError, TypeError, RecursionError):
            send_safe(conn, lock, ERROR, b"bad file offer")
            return
        routes[transfer_id] = to
        payload = json.dumps(offer).encode()
    else:
        transfer_id = payload[:ID_LEN].decode(errors="ignore")
        to = routes.get(transfer_id)
        if to is None:
            return
    with online_lock:
        target = online.get(to)
    if target is None:
        routes.pop(transfer_id, None)
        send_safe(conn, lock, ERROR, b"user is not online")
        return
    try:
        send_safe(*target, msg_type, payload)
    except OSError:
        routes.pop(transfer_id, None)
        send_safe(conn, lock, ERROR, b"could not deliver")
    if msg_type == FILE_END:
        routes.pop(transfer_id, None)

def group_command(conn, lock, username, payload):
    try:
        data = json.loads(payload)
        action, name = str(data["action"]), str(data["name"])[:30]
    except (ValueError, KeyError, TypeError, RecursionError):
        send_safe(conn, lock, ERROR, b"bad group request")
        return
    if not name.isalnum():
        send_safe(conn, lock, ERROR, b"group names use letters and digits only")
    elif action == "create" and storage.create_group(DB_PATH, name, username):
        send_safe(conn, lock, GROUP, f"group #{name} created, you are in it".encode())
    elif action == "create":
        send_safe(conn, lock, ERROR, b"that group name is taken")
    elif action == "join" and storage.join_group(DB_PATH, name, username):
        send_safe(conn, lock, GROUP, f"you joined #{name}".encode())
    elif action == "join":
        send_safe(conn, lock, ERROR, b"no such group")
    else:
        send_safe(conn, lock, ERROR, b"unknown group action")

def group_message(conn, lock, username, name, text):
    members = storage.group_members(DB_PATH, name)
    if username not in members:
        send_safe(conn, lock, ERROR, b"you are not in that group")
        return
    for member in members:
        if member == username:
            continue
        with online_lock:
            target = online.get(member)
        out = json.dumps({"from": f"{username} in #{name}", "text": text}).encode()
        try:
            if target is None:
                raise OSError
            send_safe(*target, MSG, out)
        except OSError:
            storage.save_message(DB_PATH, f"{username} in #{name}", member, text, delivered=False)

def forward_status(username, payload):
    """Pass a typing / delivered / read notice to the other user. Dropped if they are offline."""
    try:
        data = json.loads(payload)
        to, kind = str(data["to"]), str(data["kind"])
        msg_id = str(data.get("id", ""))[:32]
    except (ValueError, KeyError, TypeError, RecursionError, AttributeError):
        return
    if kind not in STATUS_KINDS:
        return
    with online_lock:
        target = online.get(to)
    if target is not None:
        try:
            send_safe(*target, STATUS, json.dumps(
                {"from": username, "kind": kind, "id": msg_id}).encode())
        except OSError:
            pass

def chat(conn, lock, username):
    routes = {}                  # transfer id -> receiver
    while True:
        msg_type, payload = recv_frame(conn)
        if msg_type in (FILE_OFFER, FILE_CHUNK, FILE_END):
            forward_file(conn, lock, username, routes, msg_type, payload)
            continue
        if msg_type == HISTORY:
            try:
                other = str(json.loads(payload)["with"])
            except (ValueError, KeyError, TypeError, RecursionError):
                send_safe(conn, lock, ERROR, b"bad history request")
                continue
            send_safe(conn, lock, HISTORY, json.dumps(
                storage.history(DB_PATH, username, other)).encode())
            continue
        if msg_type == GROUP:
            group_command(conn, lock, username, payload)
            continue
        if msg_type == STATUS:
            forward_status(username, payload)
            continue
        if msg_type != MSG:
            continue
        try:
            data = json.loads(payload)
            to, text = str(data["to"]), str(data["text"])[:4000]
            msg_id = str(data.get("id", ""))[:32]
        except (ValueError, KeyError, TypeError, RecursionError, AttributeError):
            send_safe(conn, lock, ERROR, b"bad message")
            continue
        if to.startswith("#"):
            group_message(conn, lock, username, to[1:], text)
            continue
        with online_lock:
            target = online.get(to)
        if target is None:
            storage.save_message(DB_PATH, username, to, text, delivered=False)
            send_safe(conn, lock, ERROR, b"user is offline, message saved for next login")
            continue
        out = json.dumps({"from": username, "text": text, "id": msg_id}).encode()
        try:
            send_safe(*target, MSG, out)
            storage.save_message(DB_PATH, username, to, text, delivered=True)
        except OSError:
            storage.save_message(DB_PATH, username, to, text, delivered=False)
            send_safe(conn, lock, ERROR, b"could not deliver, saved for next login")

def authenticate(conn, users_file):
    while True:
        msg_type, payload = recv_frame(conn)
        try:
            data = json.loads(payload)
            username, password = str(data["username"]), str(data["password"])
        except (ValueError, KeyError, TypeError, RecursionError):
            send_frame(conn, ERROR, b"bad request")
            continue
        ok = (msg_type == REGISTER and register(users_file, username, password)) or \
             (msg_type == LOGIN and check_login(users_file, username, password))
        if ok:
            send_frame(conn, AUTH_OK, b"welcome")
            return username
        send_frame(conn, ERROR, b"wrong details or name taken")

def close_tls(conn):
    """Send the TLS close_notify (if TLS is on) and close the socket cleanly."""
    try:
        if isinstance(conn, ssl.SSLSocket):
            conn.settimeout(2)            # never wait long for a peer that has gone away
            conn = conn.unwrap()          # returns the plain socket after close_notify
    except (OSError, ValueError):
        pass
    conn.close()


def handle_client(conn, addr, users_file, tls_context=None):
    log.info("connected: %s", addr)
    if tls_context is not None:
        try:
            conn = tls_context.wrap_socket(conn, server_side=True)
        except (OSError, ValueError) as e:     # includes ssl.SSLError
            log.warning("TLS handshake failed: %s %s", addr, e)
            conn.close()
            return
    lock = threading.Lock()
    username = None
    try:
        try:
            username = authenticate(conn, users_file)
            with online_lock:
                online[username] = (conn, lock)
            log.info("logged in: %s", username)
            for m in storage.take_pending(DB_PATH, username):
                send_safe(conn, lock, MSG, json.dumps(
                    {"from": m["from"], "text": "(offline) " + m["text"]}).encode())
            chat(conn, lock, username)
        except (OSError, ValueError) as e:
            log.info("disconnected: %s %s", addr, e)
        finally:
            with online_lock:
                if online.get(username) == (conn, lock):
                    del online[username]
    finally:
        close_tls(conn)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--users", default="users.json")
    parser.add_argument("--db", default="chat.db")
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--cert", help="TLS certificate file (turns TLS on)")
    parser.add_argument("--key", help="TLS private key file")
    parser.add_argument("--log", default="server.log", help="log file")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(args.log)])
    tls_context = None
    if args.cert:
        tls_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls_context.minimum_version = ssl.TLSVersion.TLSv1_2
        tls_context.load_cert_chain(args.cert, args.key)
        if os.environ.get("SSLKEYLOGFILE"):          # lets Wireshark decrypt our own captures
            tls_context.keylog_filename = os.environ["SSLKEYLOGFILE"]
        log.info("TLS is on")
    else:
        log.warning("TLS is off, traffic is readable on the network")
    config = load_config(args.config)
    config["tcp_port"] = args.port
    presence = PresenceServer(config)
    threading.Thread(target=presence.run, daemon=True).start()
    log.info("discovery on UDP %s %s", config["discovery_group"], config["discovery_port"])
    global DB_PATH
    DB_PATH = args.db
    storage.init(DB_PATH)

    with socket.create_server((args.host, args.port)) as server:
        log.info("listening on %s %s", args.host, args.port)
        while True:
            conn, addr = server.accept()
            threading.Thread(target=handle_client, args=(conn, addr, args.users, tls_context), daemon=True).start()

if __name__ == "__main__":
    main()
