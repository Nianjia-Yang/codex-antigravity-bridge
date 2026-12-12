"""Read or queue messages to an existing local Codex Desktop chat thread."""

import argparse
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path


UUID_PATTERN = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
SEGMENT_NAME = re.compile(rf"(?:^|-)({UUID_PATTERN})_{UUID_PATTERN}\.jsonl(?:\.zst)?\Z")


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


def checked_path(value):
    path = Path(regular_path(value)).resolve()
    base = codex_dir()
    roots = [Path(regular_path((base / label).resolve())) for label in ("sessions", "archived_sessions")]
    if not any(path.is_relative_to(folder) for folder in roots):
        raise ValueError("Chat rollout file is outside the local Codex sessions directory.")
    return path


def stored_file(row):
    if not row["rollout_path"]:
        raise ValueError("This chat has no readable local rollout log yet.")
    path = checked_path(row["rollout_path"])
    # Codex can compress a log before updating its path in the local index.
    if path.suffix == ".jsonl" and not path.exists():
        compressed = path.with_suffix(".jsonl.zst")
        if compressed.is_file():
            path = checked_path(compressed)
    segment = SEGMENT_NAME.search(path.name)
    if segment:
        if segment[1] != row["id"]:
            raise ValueError("Chat segment belongs to a different thread.")
    elif not re.search(rf"(?:^|-){re.escape(row['id'])}\.jsonl(?:\.zst)?\Z", path.name):
        raise ValueError("Chat rollout filename does not match the selected thread ID.")
    return path


@contextmanager
def open_rollout(path):
    if path.suffix != ".zst":
        with path.open("rb") as stream:
            yield stream
        return
    try:
        from compression import zstd
    except ImportError:
        try:
            import zstandard as zstd
        except ImportError as exc:
            raise ValueError("Compressed chats require Python 3.14+ or zstandard.") from exc
    try:
        with io.BufferedReader(zstd.open(path, "rb")) as stream:
            yield stream
    except (zstd.ZstdError, EOFError) as exc:
        raise ValueError("Could not decompress the Codex rollout.") from exc


def base_rollout(path, thread_id):
    # A continued chat may have been reopened on a different day.
    pattern = f"rollout-*-{thread_id}.jsonl"
    matches = [p for suffix in ("", ".zst") for p in path.parent.glob(pattern + suffix)]
    if not matches:
        matches = [
            p
            for folder in ("sessions", "archived_sessions")
            for suffix in ("", ".zst")
            for p in (codex_dir() / folder).rglob(pattern + suffix)
        ]
    if len(matches) != 1:
        raise ValueError("Cannot uniquely identify the original Codex rollout for this segment.")
    return checked_path(matches[0])


def check_metadata(record, thread_id):
    if not isinstance(record, dict) or record.get("type") != "session_meta":
        raise ValueError("Missing Codex session metadata.")
    meta = record.get("payload")
    if not isinstance(meta, dict) or meta.get("id") != thread_id:
        raise ValueError("Codex rollout metadata does not match the selected thread.")
    return meta


def rollout_lines(path):
    segment = SEGMENT_NAME.search(path.name)
    with open_rollout(path) as stream:
        if not segment:
            yield from stream
            return

        thread_id = segment[1]
        header = json.loads(stream.readline())
        meta = check_metadata(header, thread_id)
        # A rewrite starting at ordinal zero already contains the full retained history.
        if "history_base" not in meta and header.get("ordinal") == 0:
            yield from stream
            return
        base = meta.get("history_base")
        if not isinstance(base, dict) or base.get("thread_id") != thread_id:
            raise ValueError("Codex history base does not match the selected thread.")
        count = base.get("end_ordinal_exclusive")
        offset = base.get("end_byte_offset")
        if (type(count) is not int or count < 0 or type(offset) is not int
                or offset < 0 or header.get("ordinal") != count):
            raise ValueError("Invalid Codex history boundary for this segment.")

        # The original file can still contain a discarded turn beyond the cut.
        size = 0
        if count:
            with open_rollout(base_rollout(path, thread_id)) as original:
                for ordinal in range(count):
                    line = original.readline()
                    if not line or size + len(line) > offset:
                        raise ValueError("Codex history ended before the expected boundary.")
                    if ordinal == 0:
                        check_metadata(json.loads(line), thread_id)
                    if ordinal == count - 1 and json.loads(line).get("ordinal") != ordinal:
                        raise ValueError("Codex history ordinal does not match its segment.")
                    size += len(line)
                    yield line
        if size != offset:
            raise ValueError("Codex history byte offset does not match its segment.")
        yield from stream


def visible_messages(path):
    turns = []
    completed, legacy = [], []
    for line in rollout_lines(path):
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
