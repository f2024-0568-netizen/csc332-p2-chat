# csc332-p2-chat

A LAN chat and file-sharing system for CSC-332 Computer Networks (project P2).
Everything below the user interface is written with plain sockets: our own
message format over TCP, UDP for discovery and presence, and TLS on top.

Authors: Azfar Khan (F2024-0568) and Saad Riaz (F2024-0543), Section B, Group 1.

## Features

- Register and log in (passwords stored as salted `scrypt` hashes)
- One-to-one chat, group chat (`#group`), message history, offline delivery at next login
- File transfer with a progress display and SHA-256 check
- UDP multicast discovery: clients find the server without knowing its address
- UDP heartbeats and a live online list
- TLS between client and server (certificate pinning)
- Typing indicators, delivered and read receipts, with measured delay

## Requirements

- Python 3.10 or newer (standard library only)
- `openssl` command, only to create the TLS certificate
- Linux, macOS or Windows. Multicast discovery needs all machines on one network.

Optional, for the experiment graphs: `pip install -r requirements.txt`

## Run it

Create the certificate once, on the server machine:

    ./make_cert.sh

Start the server (use `0.0.0.0` so other machines can connect):

    python3 server.py --host 0.0.0.0 --port 5050 --cert server.crt --key server.key

Copy `server.crt` to every client machine, then start a client. With no address
it finds the server automatically:

    python3 client.py --cafile server.crt

Or give the address yourself:

    python3 client.py --host 192.168.1.10 --port 5050 --cafile server.crt

Without `--cert` the server runs without TLS (a warning is logged); then leave out
`--cafile` on the clients too.

## Client commands

| Command | What it does |
|---|---|
| `@name text` | send a message to one user |
| `#group text` | send a message to a group |
| `/group create name`, `/group join name` | create or join a group |
| `/send name path` | send a file |
| `/history name` | show the last 20 messages with a user |
| `/online` | list users who are online |
| `/typing name` | tell a user you are typing |
| `Enter` on an empty line | mark received messages as read |
| `/quit` | leave |

## Configuration

Copy `config.example.json` to `config.json` and edit it. No address or port is
hard-coded; every value can be changed there or on the command line.

| Key | Meaning | Default |
|---|---|---|
| `discovery_group` | multicast group used to find the server | `239.1.1.7` |
| `discovery_port` | UDP port for discovery and heartbeats | `5051` |
| `tcp_port` | TCP port of the server (clients use it when `--port` is not given) | `5050` |
| `heartbeat_seconds` | how often a client sends a heartbeat | `5` |
| `offline_after_seconds` | silence after which a user is shown offline | `15` |

Other options: `server.py --users FILE --db FILE --log FILE --config FILE`,
`client.py --delay-log FILE` (records receipt delays as CSV).
Set `SSLKEYLOGFILE=keys.log` before starting to let Wireshark decrypt your own captures.

## Tests

    python3 -m unittest discover -s . -p "test_*.py" -t . -v

The tests cover message framing, password handling, storage, and a robustness
suite that starts the real server and sends it garbage, oversized, truncated and
random frames.

## Files

| File | Purpose |
|---|---|
| `protocol.py` | 8-byte header framing: magic, version, type, length |
| `server.py`, `client.py` | the two programs |
| `auth.py` | registration and login |
| `storage.py` | SQLite: history, offline messages, groups |
| `filetransfer.py` | chunked file sending and receiving |
| `discovery.py`, `config.py` | UDP discovery, presence, configuration |
| `make_cert.sh` | creates the self-signed certificate |
| `tests/` | unit and robustness tests |

## Protocol summary

Every TCP message is an 8-byte header (`P2`, version 1, type, payload length)
followed by the payload: UTF-8 JSON, or a transfer ID plus raw bytes for file
chunks. Payloads over 64 KiB are refused. Full details are in the project report.
