import argparse
import socket
import threading

from protocol import recv_frame, send_frame

def handle_client(conn, addr):
    print("connected:", addr)
    with conn:
        try:
            while True:
                msg_type, payload = recv_frame(conn)
                send_frame(conn, msg_type, payload)   # echo for now
        except (ConnectionError, ValueError) as e:
            print("disconnected:", addr, e)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()

    with socket.create_server((args.host, args.port)) as server:
        print("listening on", args.host, args.port)
        while True:
            conn, addr = server.accept()
            threading.Thread(target=handle_client, args=(conn, addr), daemon=True).start()

if __name__ == "__main__":
    main()
