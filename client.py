import argparse
import getpass
import json
import socket
import threading

from protocol import recv_frame, send_frame

MSG, REGISTER, LOGIN, AUTH_OK, ERROR = 1, 2, 3, 4, 5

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
    try:
        while True:
            msg_type, payload = recv_frame(sock)
            if msg_type == MSG:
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
        print("send with: @name message   (/quit to leave)")
        threading.Thread(target=receive, args=(sock,), daemon=True).start()
        while True:
            text = input("> ")
            if text == "/quit":
                break
            if not text.startswith("@") or " " not in text:
                print("use: @name message")
                continue
            to, message = text[1:].split(" ", 1)
            data = json.dumps({"to": to, "text": message})
            send_frame(sock, MSG, data.encode())

if __name__ == "__main__":
    main()
