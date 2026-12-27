import os
import tempfile
import unittest

import auth
import storage

class AuthTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "users.json")

    def tearDown(self):
        self.dir.cleanup()

    def test_register_then_login(self):
        self.assertTrue(auth.register(self.path, "azfar", "secret"))
        self.assertTrue(auth.check_login(self.path, "azfar", "secret"))

    def test_wrong_password_and_unknown_user(self):
        auth.register(self.path, "azfar", "secret")
        self.assertFalse(auth.check_login(self.path, "azfar", "wrong"))
        self.assertFalse(auth.check_login(self.path, "nobody", "secret"))

    def test_duplicate_and_empty_rejected(self):
        auth.register(self.path, "azfar", "secret")
        self.assertFalse(auth.register(self.path, "azfar", "other"))
        self.assertFalse(auth.register(self.path, "", "x"))
        self.assertFalse(auth.register(self.path, "x", ""))

    def test_password_is_not_stored_in_clear(self):
        auth.register(self.path, "azfar", "secret")
        with open(self.path) as f:
            self.assertNotIn("secret", f.read())

    def test_same_password_gives_different_hashes(self):
        auth.register(self.path, "a", "same")
        auth.register(self.path, "b", "same")
        users = auth.load_users(self.path)
        self.assertNotEqual(users["a"]["hash"], users["b"]["hash"])

class StorageTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.dir.name, "chat.db")
        storage.init(self.db)

    def tearDown(self):
        self.dir.cleanup()

    def test_offline_messages_delivered_once_in_order(self):
        storage.save_message(self.db, "a", "b", "first", delivered=False)
        storage.save_message(self.db, "a", "b", "second", delivered=False)
        texts = [m["text"] for m in storage.take_pending(self.db, "b")]
        self.assertEqual(texts, ["first", "second"])
        self.assertEqual(storage.take_pending(self.db, "b"), [])

    def test_delivered_messages_are_not_pending(self):
        storage.save_message(self.db, "a", "b", "hi", delivered=True)
        self.assertEqual(storage.take_pending(self.db, "b"), [])

    def test_history_shows_both_directions(self):
        storage.save_message(self.db, "a", "b", "hi", delivered=True)
        storage.save_message(self.db, "b", "a", "hello", delivered=True)
        storage.save_message(self.db, "a", "c", "other chat", delivered=True)
        texts = [m["text"] for m in storage.history(self.db, "a", "b")]
        self.assertEqual(texts, ["hi", "hello"])

    def test_sql_injection_text_is_stored_as_text(self):
        storage.save_message(self.db, "a", "b", "x'); DROP TABLE messages;--", delivered=True)
        self.assertEqual(len(storage.history(self.db, "a", "b")), 1)

    def test_groups(self):
        self.assertTrue(storage.create_group(self.db, "team", "a"))
        self.assertFalse(storage.create_group(self.db, "team", "b"))
        self.assertTrue(storage.join_group(self.db, "team", "b"))
        self.assertFalse(storage.join_group(self.db, "nope", "b"))
        self.assertEqual(sorted(storage.group_members(self.db, "team")), ["a", "b"])

if __name__ == "__main__":
    unittest.main()
