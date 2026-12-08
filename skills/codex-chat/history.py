"""Read or queue messages to an existing local Codex Desktop chat thread."""

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path


def codex_dir() -> Path:
    override = os.environ.get("CODEX_HOME")
    return Path(override) if override else Path.home() / ".codex"


CODEX_DIR = codex_dir()


def regular_path(value):
    value = str(value)
    if value.startswith("\\\\?\\UNC\\"):
        return "\\\\" + value[8:]
    return value.removeprefix("\\\\?\\")


def find_chats(db, project):
    root = regular_path(project)
    extended = "\\\\?\\UNC\\" + root[2:] if root.startswith("\\\\") else "\\\\?\\" + root
    query = """
        SELECT id, name, title, updated_at, archived, rollout_path
        FROM threads
        WHERE (thread_source = 'user' OR
               (thread_source IS NULL AND source IN ('cli', 'vscode', 'appServer', 'exec')))
          AND (project_id IN (SELECT project_id FROM project_roots
                              WHERE path COLLATE NOCASE IN (?, ?))
               OR (project_id IS NULL AND cwd COLLATE NOCASE IN (?, ?)))
    """
    params = [root, extended, root, extended]
    return db.execute(query + " ORDER BY updated_at DESC, id", params)


def chat_title(row):
    name = row["name"] or row["title"] or row["id"]
    return name.strip().splitlines()[0] if name.strip() else row["id"]


def chat_summary(row):
    return {
        "id": row["id"],
        "title": chat_title(row),
        "updated": datetime.fromtimestamp(row["updated_at"]).astimezone().isoformat(timespec="seconds"),
        "archived": bool(row["archived"]),
    }


def stored_file(row):
    if not row["rollout_path"]:
        raise ValueError("This chat has no readable local rollout log yet.")
    path = Path(regular_path(row["rollout_path"])).resolve()
    base = codex_dir()
    roots = [Path(regular_path((base / label).resolve())) for label in ("sessions", "archived_sessions")]
    if not any(path.is_relative_to(folder) for folder in roots):
        raise ValueError("Chat rollout file is outside the local Codex sessions directory.")
    if not path.name.endswith(row["id"] + ".jsonl"):
        raise ValueError("Chat rollout filename does not match the selected thread ID.")
    return path


def visible_messages(path):
    turns = []
    completed, legacy = [], []
    with path.open("rb") as stream:
        for line in stream:
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                if not line.endswith(b"\n"):
                    break  # A running chat can be in the middle of an append.
                raise
            if record.get("type") != "event_msg":
                continue
            event = record["payload"]
            kind = event.get("type")
            if kind == "task_started":
                if completed or legacy:
                    turns.append(completed or legacy)
                completed, legacy = [], []
            elif kind == "thread_rolled_back":
                if completed or legacy:
                    turns.append(completed or legacy)
                completed, legacy = [], []
                count = event.get("num_turns", 0)
                if count > 0:
                    del turns[-count:]
            elif kind == "item_completed":
                item = event.get("item", {})
                role = {"UserMessage": "user", "AgentMessage": "assistant"}.get(item.get("type"))
                if role:
                    body = "\n".join(part["text"] for part in item.get("content", [])
                                     if part.get("type") in ("text", "Text") and part.get("text"))
                    if body:
                        completed.append(message(record, role, body, item.get("phase")))
            elif kind in ("user_message", "agent_message") and event.get("message"):
                role = "user" if kind == "user_message" else "assistant"
                legacy.append(message(record, role, event["message"], event.get("phase")))
    return [item for turn in [*turns, completed or legacy] for item in turn]


def message(record, role, body, phase):
    result = {"time": record.get("timestamp"), "role": role, "text": body}
    if phase:
        result["phase"] = phase
    return result


def select_chat(rows, target):
    matches = []
    for row in rows:
        if row["id"] == target:
            return row
        if chat_title(row).casefold() == target.casefold():
            matches.append(row)
    if not matches:
        raise ValueError("No matching chat found in this project. Use codex_list with search first.")
    if len(matches) > 1:
        ids = ", ".join(row["id"] for row in matches)
        raise ValueError("Multiple chats share this title; specify the thread ID: " + ids)
    return matches[0]


def desktop_cli():
    if os.name != "nt":
        candidate = shutil.which("codex")
        if candidate:
            return Path(candidate).resolve()
        raise ValueError("Could not find the `codex` CLI on PATH.")

    # Host apps may inherit a different PATH from Codex Desktop.
    candidate = shutil.which("codex.exe")
    apps = Path(os.environ["ProgramFiles"]) / "WindowsApps"
    if candidate:
        exe = Path(candidate).resolve()
        if (exe.is_relative_to(apps) and exe.relative_to(apps).parts[0].startswith("OpenAI.Codex_")
                and exe.parts[-3:] == ("app", "resources", "codex.exe")):
            return exe
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    package = subprocess.check_output(
        [str(shell), "-NoProfile", "-NonInteractive", "-Command",
         "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); "
         "(Get-AppxPackage -Name OpenAI.Codex -ErrorAction Stop).InstallLocation"],
        encoding="utf-8",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).strip()
    if package:
        exe = Path(package) / "app/resources/codex.exe"
        if exe.is_file():
            return exe
    raise ValueError("Could not locate the installed Codex Desktop CLI (`OpenAI.Codex`).")


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--project", type=Path, default=Path.cwd())
    scope.add_argument("--project-name", help="Exact local Codex project name")
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list")
    listing.add_argument("--search", default="")
    reading = commands.add_parser("read")
    reading.add_argument("target")
    reading.add_argument("--limit", type=int, default=10)
    reading.add_argument("--before", type=int)
    sending = commands.add_parser("send")
    sending.add_argument("target", help="Exact chat title or ID")
    sending.add_argument("--message", required=True)
    args = parser.parse_args()
    uri = (codex_dir() / "state_5.sqlite").as_uri() + "?mode=ro"
    db = sqlite3.connect(uri, uri=True)
    try:
        db.row_factory = sqlite3.Row
        project = args.project
        if args.project_name is not None:
            matches = db.execute(
                "SELECT DISTINCT r.path COLLATE NOCASE FROM projects p JOIN project_roots r "
                "ON r.project_id=p.id WHERE p.name = ? COLLATE NOCASE ORDER BY r.path",
                (args.project_name,),
            ).fetchall()
            if not matches:
                raise ValueError("Codex project not found. Use --project with an absolute directory path.")
            if len(matches) > 1:
                raise ValueError("Project name maps to multiple directories; specify --project: " +
                                 ", ".join(regular_path(row[0]) for row in matches))
            project = Path(regular_path(matches[0][0]))
        project = project.resolve(strict=True)
        if not project.is_dir():
            raise ValueError("Please specify a valid project root directory.")
        rows = find_chats(db, project)
        if args.command == "list":
            chats = (chat_summary(row) for row in rows)
            return [chat for chat in chats if args.search.casefold() in chat["title"].casefold()]
        row = select_chat(rows, args.target)
        if args.command == "send":
            if not args.message.strip():
                raise ValueError("Message body is empty.")
            receipt = subprocess.run(
                [str(desktop_cli()), "queue", "--thread", row["id"], "--message=" + args.message, "--resume"],
                cwd=project,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if receipt.returncode:
                sys.exit(receipt.returncode)
            return {**chat_summary(row), "status": "queued"}
        if args.limit < 1 or (args.before is not None and args.before < 0):
            raise ValueError("limit must be a positive integer and before must be non-negative.")
        history = visible_messages(stored_file(row))
        if not history:
            raise ValueError("No readable text messages found in this chat yet.")
        end = len(history) if args.before is None else min(args.before, len(history))
        start = max(0, end - args.limit)
        return {**chat_summary(row), "total_messages": len(history),
                "next_before": start or None, "messages": history[start:end]}
    finally:
        db.close()


if __name__ == "__main__":
    try:
        print(json.dumps(run(), ensure_ascii=False))
    except (OSError, sqlite3.Error, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
