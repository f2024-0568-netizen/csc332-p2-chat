import argparse
import getpass
import json
import os
import socket
import threading
import time

from filetransfer import FILE_CHUNK, FILE_END, FILE_OFFER, FileReceiver, send_file
from protocol import recv_frame, send_frame

MSG, REGISTER, LOGIN, AUTH_OK, ERROR = 1, 2, 3, 4, 5
HISTORY = 9
GROUP = 10

def authenticate(sock):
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
            return

def receive(sock):
    files = FileReceiver()
    try:
        while True:
            msg_type, payload = recv_frame(sock)
            if msg_type in (FILE_OFFER, FILE_CHUNK, FILE_END):
                files.handle(msg_type, payload)
            elif msg_type == HISTORY:
                print()
                for m in json.loads(payload):
                    when = time.strftime("%H:%M", time.localtime(m["ts"]))
                    print(f"[{when}] {m['from']}: {m['text']}")
                print("> ", end="", flush=True)
            elif msg_type == MSG:
                data = json.loads(payload)
                print(f"\n{data['from']}: {data['text']}\n> ", end="", flush=True)
            else:
                print(f"\nserver: {payload.decode()}\n> ", end="", flush=True)
    except (OSError, ValueError):
        print("\ndisconnected")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()

    with socket.create_connection((args.host, args.port)) as sock:
        authenticate(sock)
        print("send with: @name message   /send name path   /history name   /group create|join name   #group message   (/quit to leave)")
        threading.Thread(target=receive, args=(sock,), daemon=True).start()
        while True:
            text = input("> ")
            if text == "/quit":
                break
            if text.startswith("/send "):
                parts = text.split(" ", 2)
                if len(parts) == 3 and os.path.isfile(os.path.expanduser(parts[2])):
                    send_file(sock, parts[1], os.path.expanduser(parts[2]))
                else:
                    print("use: /send name path-to-file")
                continue
            if text.startswith("/history "):
                send_frame(sock, HISTORY, json.dumps({"with": text[9:].strip()}).encode())
                continue
            if text.startswith("/group "):
                parts = text.split()
                if len(parts) == 3 and parts[1] in ("create", "join"):
                    data = json.dumps({"action": parts[1], "name": parts[2].lstrip("#")})
                    send_frame(sock, GROUP, data.encode())
                else:
                    print("use: /group create name   or   /group join name")
                continue
            if text.startswith("#") and " " in text:
                to, message = text.split(" ", 1)
                send_frame(sock, MSG, json.dumps({"to": to, "text": message}).encode())
                continue
            if not text.startswith("@") or " " not in text:
                print("use: @name message")
                continue
            to, message = text[1:].split(" ", 1)
            data = json.dumps({"to": to, "text": message})
            send_frame(sock, MSG, data.encode())

if __name__ == "__main__":
    main()
