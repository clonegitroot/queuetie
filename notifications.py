"""Manager notification history and per-member inbox state."""
from time import time
from uuid import uuid4


def initialize(db):
    db.execute("CREATE TABLE IF NOT EXISTS notification_identity (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
    db.execute("INSERT OR IGNORE INTO notification_identity VALUES('queue',?)", (uuid4().hex,))
    db.execute("CREATE TABLE IF NOT EXISTS notification_reads (member TEXT, event_id INTEGER, PRIMARY KEY(member,event_id))")
    db.execute("""CREATE TABLE IF NOT EXISTS notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, message TEXT NOT NULL,
        job_id TEXT, occurred REAL NOT NULL)""")
    columns = {row[1] for row in db.execute("PRAGMA table_info(notifications)")}
    for name in ("category", "severity"):
        if name not in columns:
            db.execute(f"ALTER TABLE notifications ADD COLUMN {name} TEXT")
    for row in db.execute("SELECT id,kind,message,job_id FROM notifications WHERE category IS NULL OR severity IS NULL").fetchall():
        category, severity = meaning(row[1], row[2], row[3])
        db.execute("UPDATE notifications SET category=?,severity=? WHERE id=?", (category, severity, row[0]))
    db.execute("""CREATE TABLE IF NOT EXISTS notification_members (
        member TEXT PRIMARY KEY, read_through INTEGER NOT NULL DEFAULT 0,
        clear_through INTEGER NOT NULL DEFAULT 0)""")
    db.execute("CREATE TABLE IF NOT EXISTS upload_policy (id INTEGER PRIMARY KEY, scene INTEGER, snapshot INTEGER, reserve INTEGER)")
    db.execute("INSERT OR IGNORE INTO upload_policy VALUES(1,0,0,10)")
    if "recipient" not in columns:
        db.execute("ALTER TABLE notifications ADD COLUMN recipient TEXT")
    db.execute("CREATE TABLE IF NOT EXISTS notification_workers (id TEXT PRIMARY KEY, online INTEGER NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS notification_dismissals (
        member TEXT, event_id INTEGER, PRIMARY KEY(member, event_id))""")


def meaning(kind, message, job_id=None):
    if kind == "finished":
        return "render", "success"
    if kind == "issues":
        return ("render" if job_id else "system"), "error"
    if kind == "workers":
        return "system", ("warning" if "offline" in message else "neutral")
    if "paused" in message or "resumed" in message:
        return "render", "neutral"
    return "info", "neutral"


def record(db, kind, message, job_id=None, *, category=None, severity=None, recipient=None):
    default_category, default_severity = meaning(kind, message, job_id)
    category, severity = category or default_category, severity or default_severity
    if category not in ("render", "system", "info") or severity not in ("neutral", "success", "warning", "error"):
        raise ValueError("Invalid notification meaning")
    db.execute("INSERT INTO notifications(kind,message,job_id,occurred,category,severity,recipient) VALUES(?,?,?,?,?,?,?)",
               (kind, message, job_id, time(), category, severity, recipient))
    db.execute("DELETE FROM notifications WHERE id <= COALESCE((SELECT MAX(id)-1000 FROM notifications),0)")
    db.execute("DELETE FROM notification_dismissals WHERE event_id NOT IN (SELECT id FROM notifications)")
    db.execute("DELETE FROM notification_reads WHERE event_id NOT IN (SELECT id FROM notifications)")


def inbox(db, member, admin=False):
    row = db.execute("SELECT read_through,clear_through FROM notification_members WHERE member=?", (member,)).fetchone()
    read, clear = tuple(row) if row else (0, 0)
    individual = {row[0] for row in db.execute("SELECT event_id FROM notification_reads WHERE member=?", (member,))}
    return [dict(row) | {"unread": row["id"] > read and row["id"] not in individual} for row in db.execute(
        """SELECT id,kind,message,job_id,occurred,category,severity FROM notifications WHERE id>? AND (recipient IS NULL OR recipient=? OR ?) AND id NOT IN
        (SELECT event_id FROM notification_dismissals WHERE member=?) ORDER BY id DESC""", (clear, member, admin, member))]


def update(db, member, action, through):
    maximum = db.execute("SELECT COALESCE(MAX(id),0) FROM notifications").fetchone()[0]
    through = max(0, min(through, maximum))
    db.execute("INSERT OR IGNORE INTO notification_members(member) VALUES(?)", (member,))
    if action == "read_one":
        db.execute("INSERT OR IGNORE INTO notification_reads VALUES(?,?)", (member, through))
    elif action == "dismiss":
        db.execute("INSERT OR IGNORE INTO notification_dismissals VALUES(?,?)", (member, through))
    else:
        column = {"read": "read_through", "clear": "clear_through"}[action]
        db.execute(f"UPDATE notification_members SET {column}=MAX({column},?) WHERE member=?", (through, member))


def observe_workers(db, workers):
    for worker in workers:
        identity, online = worker["id"], bool(worker["online"])
        old = db.execute("SELECT online FROM notification_workers WHERE id=?", (identity,)).fetchone()
        if old is not None and bool(old[0]) == online:
            continue
        if old is not None:
            record(db, "workers", worker.get("name", "Worker") + (" joined" if online else " went offline"))
        db.execute("INSERT OR REPLACE INTO notification_workers VALUES(?,?)", (identity, int(online)))
