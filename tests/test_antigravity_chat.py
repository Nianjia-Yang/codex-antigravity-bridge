import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from unittest.mock import patch

import install_antigravity_chat as installer


SCRIPT = installer.SOURCE / "scripts/chat.py"
spec = importlib.util.spec_from_file_location("antigravity_chat", SCRIPT)
chat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chat)


class AntigravityChatTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_install_twice_preserves_unrelated_settings(self):
        config = self.root / "config"
        config.mkdir()
        prefs = config / "config.json"
        prefs.write_text('{"plugins":{"existing":1},"sidecars":{"another":{"enabled":true}}}')
        server = self.root / "App with spaces" / "language_server.exe"
        server.parent.mkdir()
        server.touch()
        skill = installer.install(self.root / "codex", config, server)
        first = prefs.read_bytes()
        installer.install(self.root / "codex", config, server)
        self.assertEqual(prefs.read_bytes(), first)
        settings = json.loads(first)
        self.assertTrue(settings["sidecars"]["another"]["enabled"])
        self.assertEqual(settings["plugins"], {"existing": 1})
        self.assertTrue(settings["sidecars"][installer.SIDECAR]["enabled"])
        manifest = json.loads(
            (config / "sidecars" / installer.SIDECAR / "sidecar.json").read_bytes()
        )
        self.assertEqual(manifest["env"]["ANTIGRAVITY_CHAT_LANGUAGE_SERVER"], str(server))
        self.assertEqual(Path(manifest["args"][3]).read_bytes(), SCRIPT.read_bytes())
        self.assertEqual(manifest["args"][4:], ["worker", "--protocol", "3"])
        self.assertTrue((skill / "SKILL.md").is_file())

    def test_project_selection_and_visible_messages(self):
        ids = [str(uuid.uuid4()) for _ in range(3)]
        db = sqlite3.connect(self.root / "conversation_summaries.db")
        with db:
            db.execute(
                "CREATE TABLE conversation_summaries (conversation_id, title, project_id, "
                "workspace_uris,last_modified_time,source,parent_conversation_id)"
            )
            db.executemany(
                "INSERT INTO conversation_summaries VALUES (?,'Review',?,'[]',1,?,NULL)",
                [
                    (ids[0], "p", ""),
                    (ids[1], "q", ""),
                    (ids[2], "p", "CORTEX_TRAJECTORY_SOURCE_CLI"),
                ],
            )
        db.close()
        log = self.root / "brain" / ids[0] / ".system_generated/logs/transcript_full.jsonl"
        log.parent.mkdir(parents=True)
        events = [
            ("USER_INPUT", "USER_EXPLICIT", "<USER_REQUEST>Check the figure</USER_REQUEST>"),
            ("TOOL_RESULT", "TOOL", "ignore this"),
            ("PLANNER_RESPONSE", "MODEL", "Done"),
        ]
        log.write_text(
            "".join(
                json.dumps(dict(type=k, source=s, content=t, status="DONE")) + "\n"
                for k, s, t in events
            )
            + '{"partial',
            encoding="utf-8",
        )
        with patch.object(chat, "APP", self.root), patch.object(
            chat, "project_map", return_value={"p": "Paper"}
        ):
            with self.assertRaises(ValueError):
                chat.resolve(chat.chats(None), "Review")
            row = chat.resolve(chat.chats("Paper"), "Review")
            self.assertEqual(row["id"], ids[0])
            last = chat.read_chat(row, 1, None)
            self.assertEqual(last["messages"][0]["text"], "Done")
            self.assertEqual(
                chat.read_chat(row, 1, last["next_before"])["messages"][0]["text"],
                "Check the figure",
            )

    def test_thinking_level_and_exact_variant(self):
        self.assertEqual(chat.app_model("gemini-4-hydrogen", "low"), "gemini-4-hydrogen-low")
        self.assertEqual(chat.app_model("example-variant", None), "example-variant")
        with self.assertRaises(ValueError):
            chat.app_model("gemini-4-carbon", "xhigh")

    def test_worker_routes_message_to_exact_id_and_returns_receipt(self):
        broker = self.root / "queue.sqlite"
        observed = self.root / "call.json"
        # The real queue and worker run in separate processes. Replace only Google's executable.
        worker = """
import json, os, runpy, subprocess, sys
from pathlib import Path
from unittest.mock import patch
fn = runpy.run_path(sys.argv[1])['worker']
fn.__globals__['BROKER'] = Path(sys.argv[2])
os.environ['ANTIGRAVITY_LS_ADDRESS'] = 'test'
def agentapi(args, **kwargs):
    Path(sys.argv[3]).write_text(json.dumps(args), encoding='utf-8')
    if args[2] == 'new-conversation':
        return subprocess.CompletedProcess(args, 0, json.dumps({'conversationId':sys.argv[4]}).encode(), b'')
    return subprocess.CompletedProcess(args, 0, b'{}', b'')
with patch.object(subprocess, 'run', agentapi), patch.object(subprocess,'CREATE_NO_WINDOW',0,create=True):
    fn()
"""
        with patch.object(chat, "BROKER", broker):
            row = dict(id=str(uuid.uuid4()), title="Review")
            body = 'A quote " & a newline\n第二行'
            with self.assertRaises(ValueError):
                chat.request("send", row, body)
            proc = subprocess.Popen(
                [sys.executable, "-c", worker, str(SCRIPT), str(broker), str(observed), row["id"]]
            )
            try:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if broker.is_file():
                        with chat.closing(chat.queue_db("ro")) as db:
                            try:
                                if db.execute("SELECT heartbeat FROM health").fetchone():
                                    break
                            except sqlite3.OperationalError:
                                pass
                    time.sleep(0.05)
                result = chat.request("send", row, body)
                self.assertEqual(result["status"], "submitted")
                self.assertEqual(
                    json.loads(observed.read_text(encoding="utf-8"))[1:],
                    ["agentapi", "send-message", "--as-user", row["id"], body],
                )
                with chat.closing(chat.queue_db("ro")) as db:
                    self.assertEqual(
                        db.execute(
                            "SELECT chat,status,body FROM jobs WHERE id=?", (result["receipt"],)
                        ).fetchone(),
                        (row["id"], "submitted", None),
                    )
                variant = "gemini-4-hydrogen-low"
                create = chat.request("create", {"title": "Review"}, json.dumps(dict(title="Review", message=body, model=variant)))
                self.assertEqual(create["id"], row["id"])
                self.assertEqual(json.loads(observed.read_text(encoding="utf-8"))[2:],
                                 ["new-conversation", "--title=Review", "--model=" + variant, "--", body])
                chat.request("send_selected", row, json.dumps(dict(message=body, model=variant)))
                self.assertEqual(json.loads(observed.read_text(encoding="utf-8"))[2:],
                                 ["send-message", "--as-user", "--model=" + variant, row["id"], body])
            finally:
                proc.terminate()
                proc.wait(timeout=10)
