"""Notification retention and independent member inbox state."""
import sqlite3
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import notifications


class NotificationTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        notifications.initialize(self.db)

    def test_member_clear_and_read_do_not_hide_concurrent_arrivals(self):
        notifications.record(self.db, "finished", "Ready", "job")
        first = notifications.inbox(self.db, "Alice")[0]["id"]
        notifications.update(self.db, "Alice", "read", first)
        self.assertFalse(notifications.inbox(self.db, "Alice")[0]["unread"])
        self.assertTrue(notifications.inbox(self.db, "Bob")[0]["unread"])
        notifications.record(self.db, "issues", "Failed", "job")
        notifications.update(self.db, "Alice", "clear", first)
        self.assertEqual(len(notifications.inbox(self.db, "Alice")), 1)
        self.assertEqual(len(notifications.inbox(self.db, "Bob")), 2)
        notifications.update(self.db, "Bob", "dismiss", first)
        self.assertEqual(len(notifications.inbox(self.db, "Bob")), 1)

    def test_category_backfill_preserves_history_and_member_state(self):
        old = sqlite3.connect(":memory:")
        old.row_factory = sqlite3.Row
        self.addCleanup(old.close)
        old.execute("CREATE TABLE notifications(id INTEGER PRIMARY KEY AUTOINCREMENT,kind TEXT,message TEXT,job_id TEXT,occurred REAL)")
        old.execute("INSERT INTO notifications VALUES(7,'issues','Missing asset','shot',1)")
        notifications.initialize(old)
        notifications.update(old, "member", "read_one", 7)
        notifications.initialize(old)
        event = notifications.inbox(old, "member")[0]
        self.assertEqual((event["id"], event["category"], event["severity"], event["unread"]), (7, "render", "error", False))
        for category in ("render", "system", "info"):
            for severity in ("neutral", "success", "warning", "error"):
                notifications.record(old, "changes", "Example", category=category, severity=severity)
                event = notifications.inbox(old, "member")[0]
                self.assertEqual((event["category"],event["severity"]), (category,severity))

    def test_individual_read_and_queue_identity(self):
        identity = self.db.execute("SELECT value FROM notification_identity WHERE name='queue'").fetchone()[0]
        notifications.initialize(self.db)
        self.assertEqual(self.db.execute("SELECT value FROM notification_identity WHERE name='queue'").fetchone()[0], identity)
        notifications.record(self.db, "finished", "First")
        notifications.record(self.db, "finished", "Second")
        newest = notifications.inbox(self.db, "team:one")[0]["id"]
        notifications.update(self.db, "team:one", "read_one", newest)
        self.assertEqual([row["unread"] for row in notifications.inbox(self.db, "team:one")], [False, True])
        self.assertTrue(all(row["unread"] for row in notifications.inbox(self.db, "team:two")))

    def test_unchanged_presence_does_not_write(self):
        worker = {"id": "worker", "name": "Render station", "online": True}
        notifications.observe_workers(self.db, [worker])
        self.db.commit()
        changes = self.db.total_changes
        notifications.observe_workers(self.db, [worker])
        self.assertEqual(self.db.total_changes, changes)
        self.assertFalse(self.db.in_transaction)

    def test_retention_and_worker_reconnect_deduplication(self):
        worker = {"id":"worker", "name":"Render station", "online":True}
        notifications.observe_workers(self.db, [worker])
        notifications.observe_workers(self.db, [worker])
        self.assertEqual(notifications.inbox(self.db, "Alice"), [])
        worker["online"] = False
        notifications.observe_workers(self.db, [worker])
        notifications.observe_workers(self.db, [worker])
        worker["online"] = True
        notifications.observe_workers(self.db, [worker])
        self.assertEqual(len(notifications.inbox(self.db, "Alice")), 2)
        for index in range(1001):
            notifications.record(self.db, "changes", str(index))
        self.assertEqual(len(notifications.inbox(self.db, "Alice")), 1000)


if __name__ == "__main__":
    unittest.main()
