import argparse
import getpass
import json
import socket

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

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()

    with socket.create_connection((args.host, args.port)) as sock:
        authenticate(sock)
        print("type /quit to leave")
        while True:
            text = input("> ")
            if text == "/quit":
                break
            send_frame(sock, MSG, text.encode())
            _, payload = recv_frame(sock)
            print("server:", payload.decode())

if __name__ == "__main__":
    main()
