import os
import unittest

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@127.0.0.1:5432/test")

from fastapi import HTTPException

from app.rate_limits import (
    MESSAGE_LIMIT,
    MESSAGE_WINDOW_SECONDS,
    consume_counter,
    enforce_message_rate,
)


class FakeCursor:
    def __init__(self, row):
        self.row = row

    async def fetchone(self):
        return self.row


class FakeConnection:
    def __init__(self, attempts=1, message_count=0):
        self.attempts = attempts
        self.message_count = message_count
        self.queries = []

    async def execute(self, query, params=()):
        self.queries.append((query, params))
        if "returning attempts" in query:
            return FakeCursor({"attempts": self.attempts})
        if "count(*) as n" in query:
            return FakeCursor({"n": self.message_count})
        return FakeCursor(None)


class RateLimitTests(unittest.IsolatedAsyncioTestCase):
    async def test_persistent_counter_returns_only_a_digest(self):
        conn = FakeConnection(attempts=1)
        bucket = await consume_counter(conn, "room-join:42", 20, 600, "Too many attempts.")
        self.assertEqual(len(bucket), 64)
        self.assertNotEqual(bucket, "room-join:42")

    async def test_persistent_counter_rejects_excess_attempts(self):
        conn = FakeConnection(attempts=21)
        with self.assertRaises(HTTPException) as error:
            await consume_counter(conn, "room-join:42", 20, 600, "Too many attempts.")
        self.assertEqual(error.exception.status_code, 429)
        self.assertEqual(error.exception.headers["Retry-After"], "600")

    async def test_room_message_rate_limit_allows_under_limit(self):
        conn = FakeConnection(message_count=MESSAGE_LIMIT - 1)
        await enforce_message_rate(conn, "room", 7, 42)
        self.assertIn("pg_advisory_xact_lock", conn.queries[0][0])
        self.assertIn("from messages", conn.queries[1][0])
        self.assertEqual(conn.queries[1][1], (7, 42, MESSAGE_WINDOW_SECONDS))

    async def test_dm_message_rate_limit_rejects_the_eleventh_message(self):
        conn = FakeConnection(message_count=MESSAGE_LIMIT)
        with self.assertRaises(HTTPException) as error:
            await enforce_message_rate(conn, "dm", 9, 42)
        self.assertEqual(error.exception.status_code, 429)
        self.assertEqual(error.exception.headers["Retry-After"], str(MESSAGE_WINDOW_SECONDS))
        self.assertIn("from dm_messages", conn.queries[1][0])

    async def test_unknown_conversation_type_is_rejected(self):
        with self.assertRaises(ValueError):
            await enforce_message_rate(FakeConnection(), "other", 9, 42)

    async def test_sql_injection_payload_in_selector_is_rejected_before_query(self):
        conn = FakeConnection()
        with self.assertRaises(ValueError):
            await enforce_message_rate(conn, "room; DROP TABLE messages; --", 9, 42)
        self.assertEqual(conn.queries, [])

    async def test_sql_injection_payloads_remain_bound_parameters(self):
        payload = "9); DROP TABLE messages; --"
        conn = FakeConnection()
        await enforce_message_rate(conn, "room", payload, payload)
        query, params = conn.queries[1]
        self.assertNotIn(payload, query)
        self.assertEqual(params, (payload, payload, MESSAGE_WINDOW_SECONDS))


if __name__ == "__main__":
    unittest.main()
