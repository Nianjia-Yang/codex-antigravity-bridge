"""Unit and stdio JSON-RPC integration tests for the Codex Chat MCP server."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
SERVER_DIR = REPO_ROOT / "skills" / "codex-chat"
SERVER_SCRIPT = SERVER_DIR / "mcp_server.py"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

import history  # noqa: E402
import mcp_server  # noqa: E402
import create_chat  # noqa: E402


def create_mock_codex_home(root: Path) -> tuple[Path, Path]:
    """Create a realistic mock ~/.codex layout and sample project folder."""
    project_dir = root / "demo-project"
    project_dir.mkdir(parents=True, exist_ok=True)

    codex_home = root / ".codex"
    sessions = codex_home / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)

    rollout = sessions / "rollout-thread-1.jsonl"
    events = [
        {
            "type": "event_msg",
            "timestamp": "2026-12-05T10:00:00Z",
            "payload": {"type": "task_started"},
        },
        {
            "type": "event_msg",
            "timestamp": "2026-12-05T10:00:01Z",
            "payload": {
                "type": "item_completed",
                "item": {
                    "type": "UserMessage",
                    "content": [{"type": "text", "text": "First prompt"}],
                },
            },
        },
        {
            "type": "event_msg",
            "timestamp": "2026-12-05T10:00:02Z",
            "payload": {
                "type": "item_completed",
                "item": {
                    "type": "AgentMessage",
                    "content": [{"type": "text", "text": "First reply"}],
                },
            },
        },
        {
            "type": "event_msg",
            "timestamp": "2026-12-05T10:01:00Z",
            "payload": {"type": "task_started"},
        },
        {
            "type": "event_msg",
            "timestamp": "2026-12-05T10:01:01Z",
            "payload": {"type": "user_message", "message": "Second prompt"},
        },
        {
            "type": "event_msg",
            "timestamp": "2026-12-05T10:01:05Z",
            "payload": {"type": "agent_message", "message": "Second reply"},
        },
    ]
    rollout.write_text(
        "\n".join(json.dumps(item) for item in events) + "\n",
        encoding="utf-8",
    )

    db = sqlite3.connect(codex_home / "state_5.sqlite")
    db.executescript(
        """
        CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT);
        CREATE TABLE project_roots (project_id TEXT, path TEXT);
        CREATE TABLE threads (
            id TEXT PRIMARY KEY,
            name TEXT,
            title TEXT,
            updated_at INTEGER,
            archived INTEGER,
            rollout_path TEXT,
            thread_source TEXT,
            source TEXT,
            project_id TEXT,
            cwd TEXT
        );
        """
    )
    db.execute("INSERT INTO projects VALUES (?, ?)", ("p1", "DemoProject"))
    db.execute("INSERT INTO project_roots VALUES (?, ?)", ("p1", str(project_dir)))
    db.execute(
        "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "thread-1",
            "Sample Thread",
            "Sample Thread",
            1764900000,
            0,
            str(rollout),
            "user",
            "appServer",
            "p1",
            str(project_dir),
        ),
    )
    db.commit()
    db.close()
    return codex_home, project_dir


class TestCodexDesktopMCP(unittest.TestCase):
    def test_stdio_protocol_and_read_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            codex_home, project_dir = create_mock_codex_home(root)
            env = dict(os.environ, CODEX_HOME=str(codex_home))

            requests = [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "unittest", "version": "0.1"},
                    },
                },
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "ping"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "codex_projects", "arguments": {}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {
                        "name": "codex_list",
                        "arguments": {"project_name": "DemoProject"},
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {
                        "name": "codex_read",
                        "arguments": {
                            "project": str(project_dir),
                            "target": "Sample Thread",
                            "limit": 2,
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tools/call",
                    "params": {
                        "name": "codex_read",
                        "arguments": {
                            "project": str(project_dir),
                            "target": "thread-1",
                            "limit": 2,
                            "before": 2,
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 8,
                    "method": "tools/call",
                    "params": {"name": "codex_list", "arguments": {}},
                },
            ]

            proc = subprocess.Popen(
                [sys.executable, "-X", "utf8", "-u", str(SERVER_SCRIPT)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
            )
            payload = ("\n".join(json.dumps(r) for r in requests) + "\n").encode("utf-8")
            stdout, stderr = proc.communicate(payload, timeout=10)

            self.assertEqual(proc.returncode, 0, stderr.decode("utf-8", "replace"))
            self.assertEqual(stderr, b"")

            responses = [json.loads(line) for line in stdout.decode("utf-8").splitlines()]
            self.assertEqual([r["id"] for r in responses], [1, 2, 3, 4, 5, 6, 7, 8])

            # tools/list
            tool_names = [t["name"] for t in responses[2]["result"]["tools"]]
            self.assertEqual(
                tool_names,
                ["codex_projects", "codex_list", "codex_read", "codex_send", "codex_create"],
            )

            # codex_projects
            projects = json.loads(responses[3]["result"]["content"][0]["text"])
            self.assertEqual(len(projects), 1)
            self.assertEqual(projects[0]["name"], "DemoProject")

            # codex_list
            chats = json.loads(responses[4]["result"]["content"][0]["text"])
            self.assertEqual(chats[0]["id"], "thread-1")

            # codex_read latest 2
            latest = json.loads(responses[5]["result"]["content"][0]["text"])
            self.assertEqual(latest["total_messages"], 4)
            self.assertEqual(latest["next_before"], 2)
            self.assertEqual([m["text"] for m in latest["messages"]], ["Second prompt", "Second reply"])

            # codex_read earlier page
            earlier = json.loads(responses[6]["result"]["content"][0]["text"])
            self.assertIsNone(earlier["next_before"])
            self.assertEqual([m["text"] for m in earlier["messages"]], ["First prompt", "First reply"])

            # missing scope returns MCP tool error
            self.assertTrue(responses[7]["result"]["isError"])

    def test_send_captures_receipt_and_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            codex_home, project_dir = create_mock_codex_home(root)
            fake_completed = subprocess.CompletedProcess(
                args=["codex", "queue"],
                returncode=0,
                stdout="Queued item #42\n",
                stderr="Warning: desktop waking thread\n",
            )
            with (
                mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}),
                mock.patch.object(history, "desktop_cli", return_value=Path("codex.exe")),
                mock.patch.object(subprocess, "run", return_value=fake_completed) as mock_run,
            ):
                result = mcp_server.handle_codex_send(
                    {
                        "project": str(project_dir),
                        "target": "Sample Thread",
                        "message": "Line 1\nLine 2 with 'quotes'",
                    }
                )

            self.assertEqual(result["status"], "queued")
            self.assertEqual(result["id"], "thread-1")
            self.assertEqual(result["receipt"], "Queued item #42")
            self.assertEqual(result["warning"], "Warning: desktop waking thread")
            called_cmd = mock_run.call_args.args[0]
            self.assertIn("--thread", called_cmd)
            self.assertIn("thread-1", called_cmd)
            self.assertIn("--resume", called_cmd)

    def test_create_standalone_and_registered_project(self):
        args = dict(title="Review", message="Read this", model="test-model", effort="low")
        with tempfile.TemporaryDirectory() as tmp:
            codex_home, project_dir = create_mock_codex_home(Path(tmp))
            with mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}), mock.patch.object(create_chat, "launch") as launch:
                mcp_server.handle_codex_create(args)
                launch.assert_called_once_with(None, None, "Review", "Read this", "test-model", "low")
                mcp_server.handle_codex_create(dict(args, project_name="DemoProject"))
                launch.assert_called_with(project_dir, "p1", "Review", "Read this", "test-model", "low")
                for scope in ({"project": tmp}, {"project_name": "absent"}, {"project": tmp, "project_name": "DemoProject"}):
                    with self.assertRaises(ValueError):
                        mcp_server.handle_codex_create(dict(args, **scope))
                self.assertEqual(launch.call_count, 2)

    def test_model_catalog_and_title_retry(self):
        model = {"id": "swift", "model": "swift", "supportedReasoningEfforts": [{"reasoningEffort": "low"}]}
        rpc = mock.Mock(side_effect=[{"data": [], "nextCursor": "2"}, {"data": [model]}])
        catalog = create_chat.model_choices(rpc)
        create_chat.check_selection(catalog, "swift", "low")
        for choice in (("absent", "low"), ("swift", "xhigh")):
            with self.assertRaises(ValueError):
                create_chat.check_selection(catalog, *choice)
        rpc = mock.Mock(side_effect=[RuntimeError("rollout is empty"), {}])
        with mock.patch.object(create_chat.time, "sleep"):
            self.assertIsNone(create_chat.set_chat_title(rpc, "id", "Review"))
        self.assertEqual(rpc.call_args_list, [mock.call("thread/name/set", {"threadId": "id", "name": "Review"})] * 2)
        self.assertIn("denied", create_chat.set_chat_title(mock.Mock(side_effect=RuntimeError("denied")), "id", "Review"))


if __name__ == "__main__":
    unittest.main()
