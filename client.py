import argparse
import getpass
import json
import os
import select
import socket
import ssl
import threading
import time
import uuid

from config import load_config
from discovery import find_server, heartbeat_loop
from filetransfer import FILE_CHUNK, FILE_END, FILE_OFFER, FileReceiver, send_file
from protocol import recv_frame, send_frame

MSG, REGISTER, LOGIN, AUTH_OK, ERROR = 1, 2, 3, 4, 5
HISTORY = 9
GROUP = 10
STATUS = 11
my_name = None
SEND_LOCK = threading.Lock()     # receive thread and main thread both write to the socket
sent = {}                        # message id -> (time sent, receiver)
pending_read = []                # (sender, id) of messages shown but not yet marked read
pending_lock = threading.Lock()
delay_log = None                 # path of the CSV file for measured delays

def send_status(sock, to, kind, msg_id=""):
    data = json.dumps({"to": to, "kind": kind, "id": msg_id})
    with SEND_LOCK:
        send_frame(sock, STATUS, data.encode())

def log_delay(kind, msg_id, ms):
    if delay_log:
        with open(delay_log, "a") as f:
            f.write(f"{time.time():.3f},{kind},{msg_id},{ms:.2f}\n")

def show_status(data):
    kind, who = data.get("kind"), data.get("from")
    if kind == "typing":
        print(f"\n* {who} is typing...\n> ", end="", flush=True)
        return
    started = sent.get(data.get("id"))
    if started is None:
        return
    ms = (time.perf_counter() - started[0]) * 1000
    log_delay(kind, data["id"], ms)
    print(f"\n* {who} {kind} your message ({ms:.1f} ms round trip)\n> ", end="", flush=True)
online_now = []

def authenticate(sock):
    global my_name
    while True:
        choice = input("(r)egister or (l)ogin? ")
        msg_type = REGISTER if choice == "r" else LOGIN
        username = input("username: ")
        password = getpass.getpass("password: ")
        data = json.dumps({"username": username, "password": password})
        send_frame(sock, msg_type, data.encode())
        reply_type, payload = recv_frame(sock)
        print("server:", payload.decode())
        if reply_type == AUTH_OK:
            my_name = username
            return

quitting = threading.Event()     # set by the main thread when the user types /quit

def wait_readable(sock):
    """Wait until data arrives or the user quits. Returns False on quit."""
    # select() only watches the socket; it never runs a TLS read, so it is safe to
    # stop here without disturbing the SSL state.
    while not quitting.is_set():
        ready, _, _ = select.select([sock], [], [], 0.2)
        if ready:
            return True
    return False

def receive(sock):
    files = FileReceiver()
    try:
        while True:
            if not wait_readable(sock):
                return
            msg_type, payload = recv_frame(sock)
            if msg_type in (FILE_OFFER, FILE_CHUNK, FILE_END):
                files.handle(msg_type, payload)
            elif msg_type == HISTORY:
                print()
                for m in json.loads(payload):
                    when = time.strftime("%H:%M", time.localtime(m["ts"]))
                    print(f"[{when}] {m['from']}: {m['text']}")
                print("> ", end="", flush=True)
            elif msg_type == STATUS:
                show_status(json.loads(payload))
            elif msg_type == MSG:
                data = json.loads(payload)
                print(f"\n{data['from']}: {data['text']}\n> ", end="", flush=True)
                if data.get("id"):
                    send_status(sock, data["from"], "delivered", data["id"])
                    with pending_lock:
                        pending_read.append((data["from"], data["id"]))
            else:
                print(f"\nserver: {payload.decode()}\n> ", end="", flush=True)
    except (OSError, ValueError):
        print("\ndisconnected")

def close_session(sock, reader):
    """Stop the receive thread, then send TLS close_notify so the server sees a clean close."""
    quitting.set()                    # the reader exits at its next check (within 0.2 s)
    reader.join(timeout=2)            # never unwrap while another thread is still reading
    if isinstance(sock, ssl.SSLSocket):
        try:
            sock.settimeout(2)
            sock.unwrap()             # sends our close_notify and waits briefly for the server's
        except (OSError, ValueError):
            pass

def show_presence(names, previous):
    global online_now
    online_now = names
    if previous is not None:
        for name in sorted(set(names) - set(previous)):
            print(f"\n* {name} is online\n> ", end="", flush=True)
        for name in sorted(set(previous) - set(names)):
            print(f"\n* {name} went offline\n> ", end="", flush=True)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", help="server address; leave out to find it automatically")
    parser.add_argument("--port", type=int)
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--cafile", help="server certificate file (turns TLS on)")
    parser.add_argument("--delay-log", help="CSV file to record measured receipt delays")
    args = parser.parse_args()
    global delay_log
    delay_log = args.delay_log
    config = load_config(args.config)

    host, port = args.host, args.port or config["tcp_port"]
    if host is None:
        print("looking for a server on the network...")
        found = find_server(config)
        if found is None:
            print("no server found, use --host")
            return
        host, port = found[0], args.port or found[1]
        print("found server at", host, port)

    raw = socket.create_connection((host, port))
    if args.cafile:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        if os.environ.get("SSLKEYLOGFILE"):          # lets Wireshark decrypt our own captures
            context.keylog_filename = os.environ["SSLKEYLOGFILE"]
        context.load_verify_locations(args.cafile)   # only trust our own certificate
        context.check_hostname = False               # we connect by IP; the pinned certificate is the check
        try:
            raw = context.wrap_socket(raw)
        except ssl.SSLError as e:
            print("TLS failed:", e)
            return
        print("secure connection:", raw.version())
    with raw as sock:
        authenticate(sock)
        threading.Thread(target=heartbeat_loop, args=(config, host, my_name, show_presence),
                         daemon=True).start()
        print("send with: @name message   /send name path   /history name   /online   /typing name   /group create|join name   #group message   (/quit to leave)")
        reader = threading.Thread(target=receive, args=(sock,), daemon=True)
        reader.start()
        while True:
            text = input("> ")
            with pending_lock:
                to_mark, pending_read[:] = list(pending_read), []
            for sender, msg_id in to_mark:         # pressing Enter means the user saw the message
                send_status(sock, sender, "read", msg_id)
            if text == "/quit":
                break
            if text == "":
                continue
            if text.startswith("/typing "):
                send_status(sock, text[8:].strip(), "typing")
                continue
            if text.startswith("/send "):
                parts = text.split(" ", 2)
                if len(parts) == 3 and os.path.isfile(os.path.expanduser(parts[2])):
                    with SEND_LOCK:
                        send_file(sock, parts[1], os.path.expanduser(parts[2]))
                else:
                    print("use: /send name path-to-file")
                continue
            if text == "/online":
                print("online:", ", ".join(online_now) or "(none yet)")
                continue
            if text.startswith("/history "):
                with SEND_LOCK:
                    send_frame(sock, HISTORY, json.dumps({"with": text[9:].strip()}).encode())
                continue
            if text.startswith("/group "):
                parts = text.split()
                if len(parts) == 3 and parts[1] in ("create", "join"):
                    data = json.dumps({"action": parts[1], "name": parts[2].lstrip("#")})
                    with SEND_LOCK:
                        send_frame(sock, GROUP, data.encode())
                else:
                    print("use: /group create name   or   /group join name")
                continue
            if text.startswith("#") and " " in text:
                to, message = text.split(" ", 1)
                with SEND_LOCK:
                    send_frame(sock, MSG, json.dumps({"to": to, "text": message}).encode())
                continue
            if not text.startswith("@") or " " not in text:
                print("use: @name message")
                continue
            to, message = text[1:].split(" ", 1)
            msg_id = uuid.uuid4().hex[:8]
            data = json.dumps({"to": to, "text": message, "id": msg_id})
            sent[msg_id] = (time.perf_counter(), to)
            with SEND_LOCK:
                send_frame(sock, MSG, data.encode())
        close_session(sock, reader)

if __name__ == "__main__":
    main()
