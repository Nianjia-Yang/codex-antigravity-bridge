"""Zero-dependency stdio MCP server for local Codex Desktop threads."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import history  # noqa: E402

SERVER_INFO = {"name": "codex-chat", "version": "1.2.0"}
SUPPORTED_PROTOCOL_VERSIONS = (
    "2025-11-25",
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)
DEFAULT_PROTOCOL_VERSION = "2025-03-26"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "codex_projects",
        "description": "List registered local Codex Desktop project names and root directory paths.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "search": {
                    "type": "string",
                    "description": "Optional case-insensitive substring filter on project name or path.",
                },
            },
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "codex_list",
        "description": (
            "List chats in a local Codex Desktop project, optionally filtered by title substring. "
            "Pass either `project` (absolute root directory path) or `project_name`."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {
                    "type": "string",
                    "description": "Absolute project root directory path (mutually exclusive with project_name).",
                },
                "project_name": {
                    "type": "string",
                    "description": "Exact local Codex project name (mutually exclusive with project).",
                },
                "search": {
                    "type": "string",
                    "description": "Optional case-insensitive title search keyword.",
                },
            },
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "codex_read",
        "description": (
            "Read recent messages from a local Codex Desktop chat thread, with pagination via `before`. "
            "Pass either `project` or `project_name`."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {
                    "type": "string",
                    "description": "Exact chat title or thread ID.",
                },
                "project": {
                    "type": "string",
                    "description": "Absolute project root directory path (mutually exclusive with project_name).",
                },
                "project_name": {
                    "type": "string",
                    "description": "Exact local Codex project name (mutually exclusive with project).",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "default": 10,
                    "description": "Maximum number of messages to return (positive integer, default 10).",
                },
                "before": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Pagination cursor from `next_before` of a previous read.",
                },
            },
            "required": ["target"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "codex_send",
        "description": (
            "Queue a message into an existing local Codex Desktop chat thread (delivered once per call). "
            "Pass either `project` or `project_name`."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {
                    "type": "string",
                    "description": "Exact chat title or thread ID.",
                },
                "message": {
                    "type": "string",
                    "description": "Full message body to send to Codex (supports multiline text and quotes).",
                },
                "project": {
                    "type": "string",
                    "description": "Absolute project root directory path (mutually exclusive with project_name).",
                },
                "project_name": {
                    "type": "string",
                    "description": "Exact local Codex project name (mutually exclusive with project).",
                },
            },
            "required": ["target", "message"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
    },
    {
        "name": "codex_create",
        "description": "Create a Codex Desktop chat and start its first turn. Omit project and project_name for a standalone chat.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "project": {"type": "string", "description": "Absolute registered project root."},
                "project_name": {"type": "string", "description": "Registered project name."},
                "title": {"type": "string", "minLength": 1},
                "message": {"type": "string", "minLength": 1},
                "model": {"type": "string", "minLength": 1, "description": "Optional Codex model ID."},
                "effort": {"type": "string", "minLength": 1, "description": "Optional reasoning effort supported by the selected Codex model."},
            },
            "required": ["title", "message"],
        },
        "annotations": {"readOnlyHint": False, "idempotentHint": False, "destructiveHint": False},
    },
]


def open_codex_db() -> sqlite3.Connection:
    db_path = history.codex_dir() / "state_5.sqlite"
    if not db_path.is_file():
        raise ValueError(f"Local Codex state database not found: {db_path}")
    uri = db_path.as_uri() + "?mode=ro"
    db = sqlite3.connect(uri, uri=True, timeout=5.0)
    db.row_factory = sqlite3.Row
    return db


def validate_scope(
    project: str | None,
    project_name: str | None,
) -> tuple[str | None, str | None]:
    project_str = project.strip() if isinstance(project, str) and project.strip() else None
    name_str = (
        project_name.strip()
        if isinstance(project_name, str) and project_name.strip()
        else None
    )
    if project_str and name_str:
        raise ValueError("Provide either `project` or `project_name`, not both.")
    if not project_str and not name_str:
        raise ValueError(
            "Provide either `project` (absolute root path) or `project_name`. "
            "Call `codex_projects` first to inspect registered local projects."
        )
    return project_str, name_str


def resolve_project(
    db: sqlite3.Connection,
    project: str | None,
    project_name: str | None,
) -> Path:
    project_str, name_str = validate_scope(project, project_name)
    if name_str is not None:
        matches = db.execute(
            "SELECT DISTINCT r.path COLLATE NOCASE FROM projects p "
            "JOIN project_roots r ON r.project_id = p.id "
            "WHERE p.name = ? COLLATE NOCASE ORDER BY r.path",
            (name_str,),
        ).fetchall()
        if not matches:
            raise ValueError(
                "Local Codex project not found. Call `codex_projects` or pass `project` with an absolute path."
            )
        if len(matches) > 1:
            raise ValueError(
                "Project name maps to multiple directories; pass `project` explicitly: "
                + ", ".join(history.regular_path(row[0]) for row in matches)
            )
        target_path = Path(history.regular_path(matches[0][0]))
    else:
        target_path = Path(project_str)
    resolved = target_path.resolve(strict=True)
    if not resolved.is_dir():
        raise ValueError("`project` must point to an existing directory.")
    return resolved


def handle_codex_projects(args: dict[str, Any]) -> list[dict[str, Any]]:
    search = str(args.get("search") or "").strip().casefold()
    db = open_codex_db()
    try:
        rows = db.execute(
            "SELECT DISTINCT p.name, r.path FROM projects p "
            "JOIN project_roots r ON r.project_id = p.id "
            "ORDER BY p.name COLLATE NOCASE, r.path COLLATE NOCASE"
        ).fetchall()
        grouped: dict[str, list[str]] = {}
        for row in rows:
            name = row["name"] or ""
            path = history.regular_path(row["path"])
            grouped.setdefault(name, [])
            if path not in grouped[name]:
                grouped[name].append(path)
        result = [{"name": name, "paths": paths} for name, paths in grouped.items()]
        if search:
            result = [
                item
                for item in result
                if search in item["name"].casefold()
                or any(search in p.casefold() for p in item["paths"])
            ]
        return result
    finally:
        db.close()


def handle_codex_list(args: dict[str, Any]) -> list[dict[str, Any]]:
    validate_scope(args.get("project"), args.get("project_name"))
    search = str(args.get("search") or "")
    db = open_codex_db()
    try:
        project = resolve_project(db, args.get("project"), args.get("project_name"))
        rows = history.find_chats(db, project)
        chats = (history.chat_summary(row) for row in rows)
        needle = search.casefold()
        return [chat for chat in chats if needle in chat["title"].casefold()]
    finally:
        db.close()


def handle_codex_read(args: dict[str, Any]) -> dict[str, Any]:
    target = args.get("target")
    if not isinstance(target, str) or not target.strip():
        raise ValueError("Missing valid `target` (exact chat title or thread ID).")
    limit = args.get("limit", 10)
    before = args.get("before")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("`limit` must be a positive integer.")
    if before is not None and (
        isinstance(before, bool) or not isinstance(before, int) or before < 0
    ):
        raise ValueError("`before` must be a non-negative integer.")
    validate_scope(args.get("project"), args.get("project_name"))
    db = open_codex_db()
    try:
        project = resolve_project(db, args.get("project"), args.get("project_name"))
        rows = history.find_chats(db, project)
        row = history.select_chat(rows, target)
        messages = history.visible_messages(history.stored_file(row))
        if not messages:
            raise ValueError("No readable text messages found in this chat yet.")
        end = len(messages) if before is None else min(before, len(messages))
        start = max(0, end - limit)
        return {
            **history.chat_summary(row),
            "total_messages": len(messages),
            "next_before": start or None,
            "messages": messages[start:end],
        }
    finally:
        db.close()


def handle_codex_send(args: dict[str, Any]) -> dict[str, Any]:
    target = args.get("target")
    message = args.get("message")
    if not isinstance(target, str) or not target.strip():
        raise ValueError("Missing valid `target` (exact chat title or thread ID).")
    if not isinstance(message, str) or not message.strip():
        raise ValueError("Message body is empty.")
    validate_scope(args.get("project"), args.get("project_name"))
    db = open_codex_db()
    try:
        project = resolve_project(db, args.get("project"), args.get("project_name"))
        rows = history.find_chats(db, project)
        row = history.select_chat(rows, target)
        summary = history.chat_summary(row)
        thread_id = row["id"]
    finally:
        db.close()

    receipt = subprocess.run(
        [
            str(history.desktop_cli()),
            "queue",
            "--thread",
            thread_id,
            "--message=" + message,
            "--resume",
        ],
        cwd=project,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    stdout_text = receipt.stdout.strip()
    stderr_text = receipt.stderr.strip()
    if receipt.returncode != 0:
        detail = "\n".join(part for part in (stderr_text, stdout_text) if part)
        raise RuntimeError(
            f"codex queue failed (exit code {receipt.returncode})"
            + (f": {detail}" if detail else ".")
        )
    result: dict[str, Any] = {**summary, "status": "queued"}
    if stdout_text:
        result["receipt"] = stdout_text
    if stderr_text:
        result["warning"] = stderr_text
    return result


def handle_codex_create(args: dict[str, Any]) -> dict[str, Any]:
    from create_chat import launch

    title, message = args.get("title"), args.get("message")
    if not all(isinstance(value, str) and value.strip() for value in (title, message)):
        raise ValueError("Provide a title and the first message.")
    model, effort = args.get("model"), args.get("effort")
    for field in (model, effort):
        if field is not None and (not isinstance(field, str) or not field.strip()):
            raise ValueError("Model and effort must be nonempty strings.")
    if "project" not in args and "project_name" not in args:
        return launch(None, None, title.strip(), message, model, effort)
    project, name = validate_scope(args.get("project"), args.get("project_name"))
    if project and not Path(project).is_absolute():
        raise ValueError("Provide an absolute project root.")
    db = open_codex_db()
    try:
        root = resolve_project(db, project, name)
        matches = {
            pid for pid, path, label in db.execute(
                "SELECT r.project_id,r.path,p.name FROM project_roots r JOIN projects p ON r.project_id=p.id"
            ) if Path(history.regular_path(path)).resolve() == root
            and (name is None or label.casefold() == name.casefold())
        }
    finally:
        db.close()
    if len(matches) != 1:
        raise ValueError("Could not identify a unique registered project. Check codex_projects.")
    return launch(root, matches.pop(), title.strip(), message, model, effort)


TOOL_HANDLERS = {
    "codex_create": handle_codex_create,
    "codex_projects": handle_codex_projects,
    "codex_list": handle_codex_list,
    "codex_read": handle_codex_read,
    "codex_send": handle_codex_send,
}


def write_message(payload: dict[str, Any]) -> None:
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


def send_result(req_id: Any, result: Any) -> None:
    write_message({"jsonrpc": "2.0", "id": req_id, "result": result})


def send_error(req_id: Any, code: int, message: str) -> None:
    write_message({"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}})


def handle_request(req: dict[str, Any]) -> None:
    method = req.get("method")
    has_id = "id" in req
    req_id = req.get("id")
    params = req.get("params") or {}

    if not isinstance(method, str):
        if has_id:
            send_error(req_id, -32600, "Invalid Request: missing method")
        return

    # JSON-RPC notifications (no id) require no response.
    if not has_id:
        return

    if method == "initialize":
        requested = params.get("protocolVersion") if isinstance(params, dict) else None
        negotiated = (
            requested
            if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS
            else DEFAULT_PROTOCOL_VERSION
        )
        send_result(
            req_id,
            {
                "protocolVersion": negotiated,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            },
        )
        return

    if method == "ping":
        send_result(req_id, {})
        return

    if method == "tools/list":
        send_result(req_id, {"tools": TOOLS})
        return

    if method == "tools/call":
        if not isinstance(params, dict):
            send_error(req_id, -32602, "Invalid params")
            return
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(name, str) or name not in TOOL_HANDLERS:
            send_error(req_id, -32602, f"Unknown tool: {name}")
            return
        if not isinstance(arguments, dict):
            send_error(req_id, -32602, "Tool arguments must be an object")
            return
        try:
            output = TOOL_HANDLERS[name](arguments)
            send_result(
                req_id,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(output, ensure_ascii=False, indent=2),
                        }
                    ],
                    "isError": False,
                },
            )
        except (OSError, sqlite3.Error, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
            send_result(
                req_id,
                {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                },
            )
        return

    send_error(req_id, -32601, f"Method not found: {method}")


def main() -> None:
    stdin = sys.stdin.buffer
    while True:
        raw_line = stdin.readline()
        if not raw_line:
            break
        line = raw_line.strip()
        if not line:
            continue
        try:
            message = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            send_error(None, -32700, f"Parse error: {exc}")
            continue
        if not isinstance(message, dict):
            send_error(None, -32600, "Invalid Request: expected JSON object")
            continue
        handle_request(message)


if __name__ == "__main__":
    main()
