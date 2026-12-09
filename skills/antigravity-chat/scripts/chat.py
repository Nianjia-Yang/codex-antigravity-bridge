"""Read, create, and message Antigravity App conversations."""

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path
from contextlib import closing
from urllib.parse import unquote


GEMINI = Path.home() / ".gemini"
APP = GEMINI / "antigravity"
BROKER = APP / "sidecar_data" / "codex-chat-delivery" / "data" / "delivery.sqlite"
CODE = Path(
    os.environ.get(
        "ANTIGRAVITY_CHAT_LANGUAGE_SERVER",
        Path.home() / "AppData/Local/Programs/antigravity/resources/bin/language_server.exe",
    )
)


def emit(data):
    print(json.dumps(data, ensure_ascii=False), flush=True)


def project_map():
    projects = {}
    for path in (GEMINI / "config/projects").glob("*.json"):
        cfg = json.loads(path.read_text(encoding="utf-8-sig"))
        projects[cfg.get("id") or path.stem] = cfg.get("name") or path.stem
    return projects


def index_state(path):
    # Some sandbox configurations cannot create SQLite's WAL shared-memory file.
    # A checkpointed index can be read directly if it stays unchanged throughout.
    stat = path.stat()
    wal_size = sum(entry.stat().st_size for entry in path.parent.glob(path.name + "-wal"))
    return stat.st_ino, stat.st_size, stat.st_mtime_ns, wal_size


def index_rows(path, query):
    uri = path.as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True)) as db:
            return db.execute(query).fetchall()
    except sqlite3.OperationalError as error:
        if getattr(error, "sqlite_errorcode", None) != getattr(
            sqlite3, "SQLITE_CANTOPEN", 14
        ) and "unable to open database file" not in str(error):
            raise
        before = index_state(path)
        if before[-1]:
            raise
        with closing(sqlite3.connect(uri + "&immutable=1", uri=True)) as db:
            rows = db.execute(query).fetchall()
        if index_state(path) != before:
            raise ValueError("聊天索引刚刚更新，请重新读取。") from error
        return rows


def chats(project, search=""):
    projects = project_map()
    summary = APP / "conversation_summaries.db"
    query = """SELECT conversation_id, title, project_id, workspace_uris, last_modified_time
               FROM conversation_summaries WHERE coalesce(source, '') NOT LIKE '%CLI%'
               AND coalesce(parent_conversation_id,'')='' ORDER BY last_modified_time DESC"""
    rows = index_rows(summary, query)
    result = []
    for cid, title, pid, uris, updated in rows:
        folders = [
            unquote(u).removeprefix("file:///").replace("/", "\\") for u in json.loads(uris or "[]")
        ]
        label = projects.get(pid) or pid or "outside-of-project"
        names = {str(n).casefold() for n in [label, pid, *folders] if n}
        if project and project.casefold() not in names:
            continue
        if search.casefold() in (title or "").casefold():
            result.append(dict(id=cid, title=title or "", project=label, updated=updated))
    return result


def resolve(rows, target):
    matches = [r for r in rows if r["id"] == target or r["title"].casefold() == target.casefold()]
    if len(matches) != 1:
        raise ValueError(
            "未找到唯一的 App 聊天，请用 list 搜索后指定 ID。" + " ".join(r["id"] for r in matches)
        )
    uuid.UUID(matches[0]["id"])
    return matches[0]


def read_chat(row, limit, before):
    log = APP / "brain" / row["id"] / ".system_generated/logs/transcript_full.jsonl"
    messages = []
    with log.open(encoding="utf-8") as f:
        for line in f:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                if not line.endswith("\n"):
                    break
                raise
            if event.get("status") != "DONE" or not event.get("content"):
                continue
            kind = event.get("type"), event.get("source")
            if kind == ("USER_INPUT", "USER_EXPLICIT"):
                body = re.search(r"<USER_REQUEST>(.*?)</USER_REQUEST>", event["content"], re.S)
                if not body:
                    continue
                role, text = "user", body.group(1).strip()
            elif kind == ("PLANNER_RESPONSE", "MODEL"):
                role, text = "assistant", event["content"]
            else:
                continue
            message = dict(role=role, text=text, time=event.get("created_at"))
            if role == "assistant" and event.get("model"):
                message["model"] = event["model"]
            messages.append(message)
    if limit <= 0 or (before is not None and before < 0):
        raise ValueError("分页范围无效。")
    end = len(messages) if before is None else min(len(messages), before)
    start = max(0, end - limit)
    return dict(**row, total=len(messages), next_before=start or None, messages=messages[start:end])


def queue_db(mode):
    return sqlite3.connect(BROKER.as_uri() + "?mode=" + mode, uri=True, timeout=8)


def app_model(model, effort):
    if effort is None:
        return model
    # agentapi accepts a variant ID, unlike the separate effort flag in the CLI.
    levels = {
        "gemini-4-hydrogen": {"low", "medium", "high", "xhigh"},
        "gemini-4-neon": {"low", "medium", "high", "xhigh"},
        "gemini-4-carbon": {"low", "medium", "high"},
    }
    if model not in levels or effort not in levels[model]:
        raise ValueError("Use a supported Gemini base model and effort, or pass the exact App variant ID with --model alone.")
    return f"{model}-{effort}"


def bound_project(expected):
    config = json.loads((GEMINI / "config/config.json").read_text(encoding="utf-8-sig"))
    pid = config.get("sidecars", {}).get("codex-chat-delivery", {}).get("projectId")
    if not pid:
        raise ValueError("Select a project for the codex-chat-delivery sidecar in Antigravity.")
    label = project_map().get(pid) or pid
    if expected and expected not in (label, pid):
        raise ValueError(f"New chats are created in the sidecar project: {label}.")
    return label


def worker():
    if not os.environ.get("ANTIGRAVITY_LS_ADDRESS"):
        raise ValueError("请由反重力 App 的 sidecar 运行投递程序。")
    BROKER.parent.mkdir(parents=True, exist_ok=True)
    with closing(queue_db("rwc")) as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS health (id INTEGER PRIMARY KEY, heartbeat REAL);
            CREATE TABLE IF NOT EXISTS worker_v3_health (id INTEGER PRIMARY KEY, heartbeat REAL);
            CREATE TABLE IF NOT EXISTS jobs
              (id TEXT PRIMARY KEY, action TEXT, chat TEXT, body TEXT, created REAL, status TEXT, detail TEXT);
        """
        )
        beat = 0
        while True:
            now = time.time()
            if now - beat >= 4:
                with db:
                    db.execute("INSERT OR REPLACE INTO health VALUES (1,?)", (now,))
                    db.execute("INSERT OR REPLACE INTO worker_v3_health VALUES (1,?)", (now,))
                    db.execute(
                        "UPDATE jobs SET status='expired',body=NULL WHERE status='waiting' AND created<?",
                        (now - 60,),
                    )
                    db.execute("DELETE FROM jobs WHERE created<?", (now - 7 * 86400,))
                beat = now
            with db:
                db.execute("BEGIN IMMEDIATE")
                job = db.execute(
                    "SELECT id,action,chat,body FROM jobs WHERE status='waiting' "
                    "AND created>=? ORDER BY created LIMIT 1",
                    (now - 60,),
                ).fetchone()
                if job:
                    db.execute(
                        "UPDATE jobs SET status='dispatching',body=NULL WHERE id=?", (job[0],)
                    )
            if not job:
                time.sleep(1)
                continue
            jid, action, cid, body = job
            try:
                if action != "create":
                    uuid.UUID(cid)
                if action == "probe":
                    args = ["get-conversation-metadata", cid]
                elif action == "send" and isinstance(body, str) and body.strip():
                    args = ["send-message", "--as-user", cid, body]
                elif action in ("create", "send_selected"):
                    spec = json.loads(body)
                    pin = ["--model=" + spec["model"]] if spec.get("model") else []
                    if action == "create":
                        args = ["new-conversation", "--title=" + spec["title"], *pin, "--", spec["message"]]
                    else:
                        args = ["send-message", "--as-user", *pin, cid, spec["message"]]
                else:
                    raise ValueError("无效的投递操作。")
                proc = subprocess.run(
                    [str(CODE), "agentapi", *args],
                    capture_output=True,
                    timeout=22,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                stdout = proc.stdout.decode("utf-8", "replace").strip()
                try:
                    reply = json.loads(stdout)
                except ValueError:
                    reply = {}
                err = reply.get("error") if isinstance(reply, dict) else None
                if proc.returncode or err:
                    state = "error"
                    detail = str(err or proc.stderr.decode("utf-8", "replace") or stdout)[:500]
                else:
                    state = "reachable" if action == "probe" else "submitted"
                    detail = ""
                    if action == "create":
                        value = (reply.get("conversationId") or reply.get("conversation_id")) if isinstance(reply, dict) else None
                        ids = set(re.findall(r"(?i)\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", str(value or stdout)))
                        if len(ids) == 1:
                            cid = ids.pop()
                        else:
                            state, detail = "uncertain", "Check the App list by title before retrying."
            except subprocess.TimeoutExpired:
                state, detail = "uncertain", "agentapi 超时，请核对对话后再决定是否重发。"
            except (KeyError, TypeError, OSError, ValueError) as exc:
                state, detail = "error", str(exc)
            with db:
                db.execute("UPDATE jobs SET chat=?,status=?,detail=? WHERE id=?", (cid, state, detail, jid))


def request(action, row, body):
    if action == "send" and not body.strip():
        raise ValueError("消息不能为空。")
    jid = str(uuid.uuid4())
    if not BROKER.is_file():
        raise ValueError("App 的投递 sidecar 尚未启动。")
    with closing(queue_db("rw")) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            beat = db.execute("SELECT heartbeat FROM health WHERE id=1").fetchone()
            if not beat or time.time() - beat[0] > 30:
                raise ValueError("App 的投递 sidecar 当前离线。")
            if action in ("create", "send_selected"):
                installed = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='worker_v3_health'"
                ).fetchone()
                capable = installed and db.execute("SELECT heartbeat FROM worker_v3_health WHERE id=1").fetchone()
                if not capable or time.time() - capable[0] > 30:
                    raise ValueError("Restart the updated codex-chat-delivery sidecar in Antigravity.")
            db.execute(
                "INSERT INTO jobs VALUES (?,?,?,?,?,'waiting','')",
                (jid, action, row.get("id"), body, time.time()),
            )
        deadline = time.monotonic() + 32
        while time.monotonic() < deadline:
            state, detail, cid = db.execute(
                "SELECT status,detail,chat FROM jobs WHERE id=?", (jid,)
            ).fetchone()
            if state not in ("waiting", "dispatching"):
                if state in ("submitted", "reachable"):
                    return {**row, "id": cid, "receipt": jid, "status": state}
                raise ValueError(f"{jid} {state}: {detail}")
            time.sleep(0.4)
        return dict(**row, receipt=jid, status="pending; check the receipt before retrying")


def run():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--project", help="Exact project name, project ID, or workspace path")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").add_argument("--search", default="")
    for cmd in ["read", "probe", "send", "create"]:
        s = sub.add_parser(cmd)
        if cmd == "create":
            s.add_argument("--title", required=True)
        else:
            s.add_argument("target", help="Exact title or conversation ID")
        if cmd == "read":
            s.add_argument("--limit", type=int, default=10)
            s.add_argument("--before", type=int)
        if cmd in ("create", "send"):
            s.add_argument("--message", required=True)
            s.add_argument("--model", help="Antigravity tier or exact model/variant ID")
            s.add_argument("--effort", choices=("low", "medium", "high", "xhigh"))
    sub.add_parser("receipt").add_argument("id")
    sub.add_parser("worker").add_argument("--protocol", choices=["3"], default="3")
    a = p.parse_args()
    if a.cmd == "worker":
        return worker()
    if a.cmd == "receipt":
        with closing(queue_db("ro")) as db:
            result = db.execute(
                "SELECT chat,status,detail FROM jobs WHERE id=?", (a.id,)
            ).fetchone()
        if not result:
            raise ValueError("找不到此回执。")
        return dict(chat=result[0], status=result[1], detail=result[2])
    if a.cmd in ("create", "send"):
        if not a.message.strip():
            raise ValueError("Provide a nonempty message.")
        model = app_model(a.model, a.effort)
        if a.cmd == "create":
            if not a.title.strip():
                raise ValueError("Provide a nonempty title.")
            row = {"title": a.title, "project": bound_project(a.project), "requested_model": model}
            return request("create", row, json.dumps(dict(title=a.title, message=a.message, model=model)))
    rows = chats(a.project, getattr(a, "search", ""))
    if a.cmd == "list":
        return rows
    row = resolve(rows, a.target)
    if a.cmd == "read":
        return read_chat(row, a.limit, a.before)
    if a.cmd == "send" and model:
        return request("send_selected", {**row, "requested_model": model}, json.dumps(dict(message=a.message, model=model)))
    return request(a.cmd, row, getattr(a, "message", ""))


if __name__ == "__main__":
    try:
        emit(run())
    except (OSError, sqlite3.Error, ValueError) as exc:
        sys.exit(str(exc))
