"""Benchmarks for the P2 chat system.

Starts the real server on loopback, then measures:
  1. message latency (one-way, sender -> receiver) with 1, 5, 10 and 20 users connected
  2. file transfer throughput for 1, 10 and 100 MB

Each experiment is repeated RUNS times. Results go to experiments/results/*.csv.
Run from the repository root:  python3 experiments/run_experiments.py
"""
import csv
import hashlib
import json
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from protocol import send_frame, recv_frame  # noqa: E402

# Message types (same values as protocol.py / filetransfer.py)
MSG, REGISTER, LOGIN, AUTH_OK, ERROR = 1, 2, 3, 4, 5
FILE_OFFER, FILE_CHUNK, FILE_END = 6, 7, 8

RUNS = 3
LATENCY_SAMPLES = 50
USER_COUNTS = [1, 5, 10, 20]
FILE_SIZES_MB = [1, 10, 100]
RESULTS = os.path.join(ROOT, "experiments", "results")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def connect(port):
    s = socket.create_connection(("127.0.0.1", port))
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return s


def register_and_login(port, name, password="pw-" + "x" * 12):
    s = connect(port)
    send_frame(s, REGISTER, json.dumps({"username": name, "password": password}).encode())
    t, payload = recv_frame(s)
    if t != AUTH_OK:  # name already taken from an earlier run: log in instead
        s.close()
        s = connect(port)
        send_frame(s, LOGIN, json.dumps({"username": name, "password": password}).encode())
        t, payload = recv_frame(s)
    if t != AUTH_OK:
        raise RuntimeError(f"login failed for {name}: {payload!r}")
    return s


def start_server(tmp):
    port = free_port()
    log = open(os.path.join(tmp, "server.log"), "w")
    proc = subprocess.Popen(
        [sys.executable, os.path.join(ROOT, "server.py"), "--host", "127.0.0.1",
         "--port", str(port), "--users", os.path.join(tmp, "users.json"),
         "--db", os.path.join(tmp, "chat.db"), "--config", os.path.join(tmp, "none.json"),
         "--log", os.path.join(tmp, "server.log")],
        stdout=log, stderr=subprocess.STDOUT, cwd=tmp)
    for _ in range(100):  # wait until the port accepts connections
        try:
            connect(port).close()
            return proc, port
        except OSError:
            time.sleep(0.05)
    proc.kill()
    raise RuntimeError("server did not start")


def latency_run(port, users_connected, run_no):
    """Sender 'snd' pings receiver 'rcv' one message at a time; idle users stay connected."""
    idle = [register_and_login(port, f"idle{run_no}_{i}") for i in range(users_connected - 1)]
    snd = register_and_login(port, f"snd{run_no}")
    rcv = register_and_login(port, f"rcv{run_no}")

    arrivals = {}
    got = threading.Event()
    current = {"id": None}

    def reader():
        while True:
            try:
                t, payload = recv_frame(rcv)
            except (ConnectionError, OSError, ValueError):
                return
            if t == MSG:
                data = json.loads(payload)
                if data.get("id") == current["id"]:
                    arrivals[data["id"]] = time.perf_counter()
                    got.set()

    threading.Thread(target=reader, daemon=True).start()
    rows = []
    for i in range(LATENCY_SAMPLES):
        msg_id = os.urandom(4).hex()
        current["id"] = msg_id
        got.clear()
        t0 = time.perf_counter()
        send_frame(snd, MSG, json.dumps({"to": f"rcv{run_no}", "text": "ping", "id": msg_id}).encode())
        if not got.wait(5):
            raise RuntimeError(f"message {msg_id} never arrived")
        rows.append((users_connected, run_no, i, (arrivals[msg_id] - t0) * 1000))
        time.sleep(0.01)  # avoid queueing effects between samples

    for s in idle + [snd, rcv]:
        s.close()
    return rows


def file_run(port, size_mb, run_no, tmp):
    """Sends one file from 'fsnd' to 'frcv' and times until the receiver has all of it."""
    path = os.path.join(tmp, f"payload_{size_mb}mb_{run_no}.bin")
    if not os.path.exists(path):
        with open(path, "wb") as f:
            f.write(os.urandom(size_mb * 1024 * 1024))
    expected = hashlib.sha256(open(path, "rb").read()).hexdigest()

    snd = register_and_login(port, f"fsnd{size_mb}_{run_no}")
    rcv = register_and_login(port, f"frcv{size_mb}_{run_no}")
    done = threading.Event()
    result = {"ok": False}

    def reader():
        h = hashlib.sha256()
        while True:
            t, payload = recv_frame(rcv)
            if t == FILE_CHUNK:
                h.update(payload[16:])  # 16-byte transfer ID, then raw bytes
            elif t == FILE_END:
                result["ok"] = h.hexdigest() == expected
                done.set()
                return

    threading.Thread(target=reader, daemon=True).start()
    from filetransfer import CHUNK_SIZE, file_hash  # noqa: E402
    size = os.path.getsize(path)
    transfer_id = os.urandom(8).hex()
    offer = {"id": transfer_id, "to": f"frcv{size_mb}_{run_no}", "name": os.path.basename(path),
             "size": size, "sha256": file_hash(path)}
    t0 = time.perf_counter()
    send_frame(snd, FILE_OFFER, json.dumps(offer).encode())
    with open(path, "rb") as f:
        while block := f.read(CHUNK_SIZE):
            send_frame(snd, FILE_CHUNK, transfer_id.encode() + block)
    send_frame(snd, FILE_END, transfer_id.encode())
    if not done.wait(600):
        raise RuntimeError("file transfer did not finish")
    elapsed = time.perf_counter() - t0
    snd.close()
    rcv.close()
    if not result["ok"]:
        raise RuntimeError("received file hash does not match")
    mb_per_s = size / (1024 * 1024) / elapsed
    return [(size_mb, run_no, round(elapsed, 3), round(mb_per_s, 2))]


def main():
    os.makedirs(RESULTS, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        proc, port = start_server(tmp)
        try:
            lat_rows = []
            for n in USER_COUNTS:
                for run in range(1, RUNS + 1):
                    lat_rows += latency_run(port, n, f"{n}r{run}")
                    print(f"latency users={n} run={run} done", flush=True)
            with open(os.path.join(RESULTS, "latency.csv"), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["users_connected", "run", "sample", "latency_ms"])
                w.writerows(lat_rows)

            file_rows = []
            for mb in FILE_SIZES_MB:
                for run in range(1, RUNS + 1):
                    file_rows += file_run(port, mb, run, tmp)
                    print(f"file {mb} MB run={run} done", flush=True)
            with open(os.path.join(RESULTS, "file_throughput.csv"), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["size_mb", "run", "seconds", "mb_per_s"])
                w.writerows(file_rows)
        finally:
            proc.terminate()
            proc.wait(timeout=10)

    # Summary: mean and standard deviation across the 3 runs
    print("\nLatency (ms), mean of 50 samples per run:")
    for n in USER_COUNTS:
        per_run = [statistics.mean(r[3] for r in lat_rows if r[0] == n and r[1] == f"{n}r{k}")
                   for k in range(1, RUNS + 1)]
        print(f"  {n:>2} users: {statistics.mean(per_run):.3f} ± {statistics.pstdev(per_run):.3f}")
    print("\nFile throughput (MB/s):")
    for mb in FILE_SIZES_MB:
        vals = [r[3] for r in file_rows if r[0] == mb]
        print(f"  {mb:>3} MB: {statistics.mean(vals):.2f} ± {statistics.pstdev(vals):.2f}")


if __name__ == "__main__":
    main()
