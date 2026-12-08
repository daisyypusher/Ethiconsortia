import ast
import unittest
from pathlib import Path


SERVER_DIR = Path(__file__).resolve().parents[1]
SQL_SOURCE_DIRS = (SERVER_DIR / "app", SERVER_DIR / "tools")


class SQLConstructionTests(unittest.TestCase):
    def test_room_message_query_marks_the_first_message(self):
        chat_source = (SERVER_DIR / "app" / "chat.py").read_text(encoding="utf-8")
        self.assertIn("as is_first_message", chat_source)
        self.assertIn("first_message.sub_room_id = m.sub_room_id", chat_source)
        self.assertIn('"is_first_message": bool(r.get("is_first_message", False))', chat_source)


    def test_execute_queries_do_not_use_f_strings_or_formatting(self):
        violations = []
        for source_dir in SQL_SOURCE_DIRS:
            for path in sorted(source_dir.glob("*.py")):
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
                for node in ast.walk(tree):
                    if not isinstance(node, ast.Call):
                        continue
                    if not isinstance(node.func, ast.Attribute) or node.func.attr != "execute":
                        continue
                    if not node.args:
                        continue
                    query = node.args[0]
                    for child in ast.walk(query):
                        if isinstance(child, ast.JoinedStr):
                            violations.append(f"{path.relative_to(SERVER_DIR)}:{node.lineno}: f-string SQL")
                        elif (
                            isinstance(child, ast.Call)
                            and isinstance(child.func, ast.Attribute)
                            and child.func.attr == "format"
                        ):
                            violations.append(f"{path.relative_to(SERVER_DIR)}:{node.lineno}: .format() SQL")

        self.assertEqual(
            violations,
            [],
            "Build SQL with fixed query strings and pass user values as parameters.",
        )


if __name__ == "__main__":
    unittest.main()
