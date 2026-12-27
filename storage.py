import sqlite3
import threading
import time

LOCK = threading.Lock()

def init(path):
    with LOCK, sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender TEXT NOT NULL, recipient TEXT NOT NULL, text TEXT NOT NULL,
            ts REAL NOT NULL, delivered INTEGER NOT NULL DEFAULT 0)""")
        db.execute("CREATE TABLE IF NOT EXISTS group_members "
                   "(grp TEXT NOT NULL, user TEXT NOT NULL, PRIMARY KEY (grp, user))")

def save_message(path, sender, recipient, text, delivered):
    with LOCK, sqlite3.connect(path) as db:
        db.execute("INSERT INTO messages (sender, recipient, text, ts, delivered) VALUES (?,?,?,?,?)",
                   (sender, recipient, text, time.time(), int(delivered)))

def take_pending(path, user):
    """Return messages waiting for user and mark them delivered."""
    with LOCK, sqlite3.connect(path) as db:
        rows = db.execute("SELECT id, sender, text, ts FROM messages "
                          "WHERE recipient=? AND delivered=0 ORDER BY id", (user,)).fetchall()
        db.executemany("UPDATE messages SET delivered=1 WHERE id=?", [(r[0],) for r in rows])
    return [{"from": r[1], "text": r[2], "ts": r[3]} for r in rows]

def history(path, a, b, limit=20):
    with LOCK, sqlite3.connect(path) as db:
        rows = db.execute("SELECT sender, text, ts FROM messages WHERE "
                          "(sender=? AND recipient=?) OR (sender=? AND recipient=?) "
                          "ORDER BY id DESC LIMIT ?", (a, b, b, a, limit)).fetchall()
    return [{"from": r[0], "text": r[1], "ts": r[2]} for r in reversed(rows)]

def create_group(path, name, user):
    """Create a group with user as first member. False if the name is taken."""
    with LOCK, sqlite3.connect(path) as db:
        if db.execute("SELECT 1 FROM group_members WHERE grp=?", (name,)).fetchone():
            return False
        db.execute("INSERT INTO group_members (grp, user) VALUES (?,?)", (name, user))
    return True

def join_group(path, name, user):
    """Add user to an existing group. False if the group does not exist."""
    with LOCK, sqlite3.connect(path) as db:
        if not db.execute("SELECT 1 FROM group_members WHERE grp=?", (name,)).fetchone():
            return False
        db.execute("INSERT OR IGNORE INTO group_members (grp, user) VALUES (?,?)", (name, user))
    return True

def group_members(path, name):
    with LOCK, sqlite3.connect(path) as db:
        rows = db.execute("SELECT user FROM group_members WHERE grp=?", (name,)).fetchall()
    return [r[0] for r in rows]
