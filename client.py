import argparse
import socket

from protocol import recv_frame, send_frame

MSG = 1

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()

    with socket.create_connection((args.host, args.port)) as sock:
        print("connected, type /quit to leave")
        while True:
            text = input("> ")
            if text == "/quit":
                break
            send_frame(sock, MSG, text.encode())
            _, payload = recv_frame(sock)
            print("server:", payload.decode())

if __name__ == "__main__":
    main()
