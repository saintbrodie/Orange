import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from fastapi import HTTPException

from app.api.admin import _html_safe_log, _safe_workflow_filename
from app.core import access, budgets, database, media_jobs, team
from app.core.config import is_reserved_workflow_file


class AdminSafetyTests(unittest.TestCase):
    def test_usage_prompt_is_html_escaped(self):
        row = {
            "prompt": '<img src=x onerror="alert(1)">',
            "client_ip": "127.0.0.1",
            "tool_id": "z-image",
        }

        safe = _html_safe_log(row)

        self.assertNotIn("<img", safe["prompt"])
        self.assertIn("&lt;img", safe["prompt"])
        self.assertIn("&quot;", safe["prompt"])
        self.assertEqual(row["prompt"], '<img src=x onerror="alert(1)">')

    def test_reserved_workflow_files_blocked_case_insensitively(self):
        for name in ("Workflows-Config.json", "SETUP-STATE.JSON", "personalization.json"):
            self.assertTrue(is_reserved_workflow_file(name))
            with self.assertRaises(HTTPException) as exc:
                _safe_workflow_filename(name)
            self.assertEqual(exc.exception.status_code, 400)

    def test_list_completed_preserves_prompt_id_without_usage_row(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "usage.db")
            with patch.object(database, "DB_PATH", db_path):
                database.init_db()
                with closing(sqlite3.connect(db_path)) as conn, conn:
                    conn.execute(
                        "INSERT INTO media_jobs (id, provider, model, output_type, status, created, updated, timeout, outputs) "
                        "VALUES (?, 'openai', 'gpt-image-1.5', 'image', 'completed', 100.0, 100.0, 900.0, ?)",
                        ("api-11111111111111111111111111111111", '[{"filename": "out.png"}]'),
                    )
                rows = media_jobs.list_completed()
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["prompt_id"], "api-11111111111111111111111111111111")
                items = [{"analytics": rows[0]}, {"analytics": {"timestamp": "2026-01-01 00:00:00"}}, {"analytics": None}]
                items.sort(key=lambda item: (item.get("analytics") or {}).get("timestamp") or "", reverse=True)

    def test_operator_budget_report_hides_owners_and_other_operators_and_remove_user_purges(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            access_db = os.path.join(tmpdir, "access.db")
            usage_db = os.path.join(tmpdir, "usage.db")
            with patch.object(access, "JOB_ACCESS_PATH", access.Path(access_db)), \
                 patch.object(database, "DB_PATH", usage_db):
                team.init_team()
                budgets.init_budgets()
                database.init_db()
                team.bootstrap_owner("owner", "a-long-test-password")
                with access.job_db() as conn:
                    owner_id = team.list_users(conn)[0]["id"]
                op1 = team.create_user(owner_id, "op-one", "a-long-test-password", "operator")["id"]
                op2 = team.create_user(owner_id, "op-two", "a-long-test-password", "operator")["id"]
                member = team.create_user(owner_id, "member-one", "a-long-test-password", "member")["id"]
                with access.job_db() as conn:
                    conn.execute("UPDATE team_users SET password_hash='x' WHERE id IN (?, ?, ?)", (op1, op2, member))
                budgets.set_workspace_limit(owner_id, 5_000_000)
                budgets.set_member_limit(owner_id, member, 1_000_000)

                report = budgets.report({"id": op1, "role": "operator"}, [])
                ids = {item["id"] for item in report["members"]}
                self.assertEqual(ids, {op1, member})
                self.assertNotIn(owner_id, ids)
                self.assertNotIn(op2, ids)

                with access.job_db() as conn:
                    access.insert_owned_generation(conn, "gen-1", member, "comfy", "comfyui", "image", settings={"prompt": "x"})
                team.remove_user(owner_id, member)
                with access.job_db() as conn:
                    self.assertIsNone(conn.execute("SELECT 1 FROM generation_access WHERE id='gen-1'").fetchone())
                    self.assertIsNone(conn.execute("SELECT 1 FROM team_member_budgets WHERE user_id=?", (member,)).fetchone())


if __name__ == "__main__":
    unittest.main()
