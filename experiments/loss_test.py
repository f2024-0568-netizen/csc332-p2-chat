"""Loss experiment: message latency and 10 MB file transfer time under 0%, 5% and 10% packet loss.

Uses Linux traffic control (tc netem) on the loopback interface, so it needs sudo.
Run from the repository root:  python3 experiments/loss_test.py
Output: experiments/results/loss_test.csv
"""
import csv
import os
import statistics
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run_experiments as rx  # noqa: E402

LOSS_PERCENT = [0, 5, 10]
DEVICE = "lo"


def set_loss(percent):
    """Replace the root qdisc on the loopback device with a netem loss rule."""
    subprocess.run(["sudo", "tc", "qdisc", "del", "dev", DEVICE, "root"],
                   stderr=subprocess.DEVNULL)
    if percent > 0:
        subprocess.run(["sudo", "tc", "qdisc", "add", "dev", DEVICE, "root",
                        "netem", "loss", f"{percent}%"], check=True)


def main():
    os.makedirs(rx.RESULTS, exist_ok=True)
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        proc, port = rx.start_server(tmp)
        try:
            for loss in LOSS_PERCENT:
                set_loss(loss)
                for run in range(1, rx.RUNS + 1):
                    tag = f"L{loss}r{run}"
                    lat = rx.latency_run(port, 1, tag)
                    for _, _, sample, ms in lat:
                        rows.append((loss, run, "latency_ms", sample, round(ms, 3)))
                    ft = rx.file_run(port, 10, tag, tmp)
                    rows.append((loss, run, "file10mb_seconds", 0, ft[0][2]))
                    print(f"loss={loss}% run={run} done", flush=True)
        finally:
            set_loss(0)  # always restore the normal loopback
            proc.terminate()
            proc.wait(timeout=10)

    with open(os.path.join(rx.RESULTS, "loss_test.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["loss_percent", "run", "metric", "sample", "value"])
        w.writerows(rows)

    print("\nMean across runs:")
    for loss in LOSS_PERCENT:
        lat = [r[4] for r in rows if r[0] == loss and r[2] == "latency_ms"]
        ft = [r[4] for r in rows if r[0] == loss and r[2] == "file10mb_seconds"]
        print(f"  loss {loss:>2}%: latency {statistics.mean(lat):.2f} ms (median {statistics.median(lat):.2f}), "
              f"10 MB transfer {statistics.mean(ft):.2f} s")


if __name__ == "__main__":
    main()
