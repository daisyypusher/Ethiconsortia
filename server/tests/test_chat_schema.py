from pathlib import Path
import unittest


class ChatSchemaMigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        migrations = Path(__file__).resolve().parents[1] / "migrations"
        cls.migration = (migrations / "20261205_chat_media_and_security.sql").read_text(encoding="utf-8").lower()
        cls.reply_migration = (migrations / "20261209_replies_forwarding.sql").read_text(encoding="utf-8").lower()
        cls.forward_migration = (migrations / "20261209_forwarded_message_metadata.sql").read_text(encoding="utf-8").lower()
        cls.forward_default_migration = (migrations / "20261210_forward_permission_default.sql").read_text(encoding="utf-8").lower()

    def test_all_runtime_chat_tables_are_created(self):
        for table in (
            "message_attachments",
            "dm_message_attachments",
            "message_reactions",
            "dm_message_reactions",
            "dm_message_tag_edits",
        ):
            with self.subTest(table=table):
                self.assertIn(f"create table if not exists {table}", self.migration)

    def test_all_new_chat_tables_have_rls_enabled(self):
        for table in (
            "message_attachments",
            "dm_message_attachments",
            "message_reactions",
            "dm_message_reactions",
            "dm_message_tag_edits",
        ):
            with self.subTest(table=table):
                self.assertIn(f"alter table {table} enable row level security", self.migration)

    def test_reply_notifications_and_forwarding_permissions_are_migrated(self):
        self.assertIn("add column if not exists can_forward_messages boolean", self.reply_migration)
        self.assertIn("add column if not exists reply_to_message_id bigint", self.reply_migration)
        self.assertIn("create table if not exists message_reply_notifications", self.reply_migration)
        self.assertIn("create table if not exists dm_reply_notifications", self.reply_migration)
        self.assertIn("alter table message_reply_notifications enable row level security", self.reply_migration)
        self.assertIn("alter table dm_reply_notifications enable row level security", self.reply_migration)
        self.assertIn("add column if not exists forwarded_from_name text", self.forward_migration)
        self.assertIn("add column if not exists forwarded_from_message_id bigint", self.forward_migration)
        self.assertIn("set can_forward_messages = false", self.forward_default_migration)
        self.assertIn("rr.system_key is not null", self.forward_default_migration)

    def test_attachment_ids_are_global_across_room_and_dm_tables(self):
        self.assertIn("create sequence if not exists public.chat_attachment_id_seq", self.migration)
        self.assertIn("alter column attachment_id drop identity if exists", self.migration)
        self.assertEqual(self.migration.count("nextval('public.chat_attachment_id_seq')"), 5)
        self.assertIn("select setval(", self.migration)
        self.assertIn("update dm_message_attachments d", self.migration)

    def test_existing_attachment_tables_are_reconciled(self):
        self.assertIn("alter table message_attachments", self.migration)
        self.assertIn("message_attachments_type_size_check", self.migration)
        self.assertIn("dm_message_attachments_type_size_check", self.migration)
        self.assertIn("on delete set null", self.migration)
        self.assertIn("do $$", self.migration)
        self.assertIn("end\n$$;", self.migration)

    def test_default_chat_bucket_is_private_and_size_limited(self):
        self.assertIn("'chat-attachments', 'chat-attachments', false, 52428800", self.migration)
        self.assertIn("allowed_mime_types = excluded.allowed_mime_types", self.migration)


if __name__ == "__main__":
    unittest.main()
