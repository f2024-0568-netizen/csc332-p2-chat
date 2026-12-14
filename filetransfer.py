import hashlib
import json
import os
import uuid

from protocol import send_frame

FILE_OFFER, FILE_CHUNK, FILE_END = 6, 7, 8
CHUNK_SIZE = 32 * 1024
ID_LEN = 16

def file_hash(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(CHUNK_SIZE):
            digest.update(block)
    return digest.hexdigest()

def send_file(sock, to, path):
    size = os.path.getsize(path)
    transfer_id = uuid.uuid4().hex[:ID_LEN]
    offer = {"id": transfer_id, "to": to, "name": os.path.basename(path),
             "size": size, "sha256": file_hash(path)}
    send_frame(sock, FILE_OFFER, json.dumps(offer).encode())
    sent = 0
    with open(path, "rb") as f:
        while block := f.read(CHUNK_SIZE):
            send_frame(sock, FILE_CHUNK, transfer_id.encode() + block)
            sent += len(block)
            print(f"\rsending {sent * 100 // max(size, 1)}%", end="", flush=True)
    send_frame(sock, FILE_END, transfer_id.encode())
    print()

class FileReceiver:
    def __init__(self, folder="downloads"):
        self.folder = folder
        self.incoming = {}          # transfer id -> details

    def handle(self, msg_type, payload):
        if msg_type == FILE_OFFER:
            info = json.loads(payload)
            os.makedirs(self.folder, exist_ok=True)
            name = os.path.basename(f"{info['id']}_{os.path.basename(info['name'])}")
            path = os.path.join(self.folder, name)
            self.incoming[info["id"]] = {"file": open(path, "wb"), "path": path,
                                         "info": info, "got": 0}
            print(f"\n{info['from']} is sending {info['name']}")
            return
        transfer_id = payload[:ID_LEN].decode()
        item = self.incoming.get(transfer_id)
        if item is None:
            return
        if msg_type == FILE_CHUNK:
            data = payload[ID_LEN:]
            item["file"].write(data)
            item["got"] += len(data)
            percent = item["got"] * 100 // max(item["info"]["size"], 1)
            print(f"\rreceiving {percent}%", end="", flush=True)
        elif msg_type == FILE_END:
            item["file"].close()
            del self.incoming[transfer_id]
            if file_hash(item["path"]) == item["info"]["sha256"]:
                print(f"\nsaved {item['path']} (SHA-256 OK)\n> ", end="", flush=True)
            else:
                os.remove(item["path"])
                print("\nfile damaged, deleted\n> ", end="", flush=True)
