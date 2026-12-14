import hashlib
import hmac
import json
import os
import threading

LOCK = threading.Lock()

def hash_password(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1).hex()

def load_users(path):
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return json.load(f)

def register(path, username, password):
    with LOCK:
        users = load_users(path)
        if not username or not password or username in users:
            return False
        salt = os.urandom(16)
        users[username] = {"salt": salt.hex(), "hash": hash_password(password, salt)}
        with open(path, "w") as f:
            json.dump(users, f)
        return True

def check_login(path, username, password):
    with LOCK:
        user = load_users(path).get(username)
    if user is None:
        return False
    attempt = hash_password(password, bytes.fromhex(user["salt"]))
    return hmac.compare_digest(attempt, user["hash"])
