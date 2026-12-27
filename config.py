import json
import os

DEFAULTS = {
    "discovery_group": "239.1.1.7",   # multicast group clients use to find the server
    "discovery_port": 5051,           # UDP port for discovery and heartbeats
    "tcp_port": 5050,                 # TCP port of the chat server
    "heartbeat_seconds": 5,
    "offline_after_seconds": 15,
}

def load_config(path="config.json"):
    config = dict(DEFAULTS)
    if os.path.exists(path):
        with open(path) as f:
            config.update(json.load(f))
    return config
