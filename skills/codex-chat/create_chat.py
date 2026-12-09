"""Create a persistent Codex Desktop chat and keep its first turn connected."""

import argparse
import json
import subprocess
import sys
import tempfile
import threading
import time
from datetime import date
from pathlib import Path

import history


def launch(project, project_id, title, message, model=None, effort=None):
    # A long first turn must survive the MCP tools/call returning its receipt.
    proc = subprocess.Popen(
        [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), "--worker"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    arguments = [str(project) if project else None, project_id, title, message, model, effort]
    proc.stdin.write(json.dumps(arguments).encode() + b"\n")
    proc.stdin.close()
    line = proc.stdout.readline()
    proc.stdout.close()
    if not line:
        raise RuntimeError("创建进程未返回回执，请先检查项目聊天列表。")
    receipt = json.loads(line)
    if "error" in receipt:
        raise RuntimeError(str(receipt))
    return receipt


def model_choices(rpc):
    models = []
    cursor = None
    while True:
        page = rpc("model/list", {"cursor": cursor})
        models.extend(page["data"])
        cursor = page.get("nextCursor")
        if not cursor:
            return models


def check_selection(catalog, model, effort):
    match = next(
        (entry for entry in catalog if model in (entry.get("id"), entry.get("model"))), None
    )
    if match is None:
        raise ValueError(f"Model {model!r} is not in the Codex account catalog.")
    levels = [item["reasoningEffort"] for item in match["supportedReasoningEfforts"]]
    if effort and effort not in levels:
        raise ValueError(f"{model} supports these effort levels: {', '.join(levels)}")


def set_chat_title(rpc, thread_id, title):
    # The first turn can start before the desktop's rollout metadata reaches disk.
    for delay in (0, 0.2, 0.5, 1, 2):
        if delay:
            time.sleep(delay)
        try:
            rpc("thread/name/set", {"threadId": thread_id, "name": title})
            return None
        except RuntimeError as exc:
            warning = str(exc)
            if not any(word in warning.lower() for word in ("empty", "rollout", "materializ")):
                break
    return warning


def worker(project, project_id, title, message, model=None, effort=None):
    cwd = project
    if project is None:
        parent = Path.home() / "Documents" / "Codex" / date.today().isoformat()
        parent.mkdir(parents=True, exist_ok=True)
        cwd = tempfile.mkdtemp(prefix="standalone-chat-", dir=parent)
    server = subprocess.Popen(
        [str(history.desktop_cli()), "app-server", "--listen", "stdio://"],
        cwd=cwd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    thread_id = None
    reported = False
    seq = 0
    completed = set()

    def send(obj):
        server.stdin.write(json.dumps(obj).encode() + b"\n")
        server.stdin.flush()

    def receive():
        line = server.stdout.readline()
        if not line:
            raise RuntimeError("Codex App Server closed the connection")
        obj = json.loads(line)
        if obj.get("method") == "turn/completed":
            completed.add(obj["params"]["turn"]["id"])
        if "method" in obj and "id" in obj:
            send(
                {
                    "id": obj["id"],
                    "error": {
                        "code": -32601,
                        "message": "Interactive requests require a Codex client.",
                    },
                }
            )
        return obj

    def rpc(method, params):
        nonlocal seq
        seq += 1
        send({"id": seq, "method": method, "params": params})
        while True:
            obj = receive()
            if obj.get("id") == seq and "method" not in obj:
                if obj.get("error"):
                    raise RuntimeError(f"{method}: {obj['error']}")
                return obj["result"]

    timer = threading.Timer(65, server.kill)
    timer.daemon = True
    timer.start()
    try:
        rpc(
            "initialize",
            {
                "clientInfo": {"name": "antigravity_codex_chat", "version": "1.2"},
                "capabilities": {"experimentalApi": True},
            },
        )
        send({"method": "initialized"})
        params = {"threadSource": "user", "ephemeral": False, "historyMode": "paginated"}
        if project_id is not None:
            params.update(cwd=project, projectId=project_id)
        if model or effort:
            catalog = model_choices(rpc)
        if model:
            check_selection(catalog, model, effort)
            params.update(model=model, allowProviderModelFallback=False)
        created = rpc("thread/start", params)
        thread_id = created["thread"]["id"]
        first_turn = {"threadId": thread_id, "input": [{"type": "text", "text": message}]}
        if effort:
            check_selection(catalog, created["model"], effort)
            first_turn["effort"] = effort
        turn = rpc("turn/start", first_turn)
        warning = set_chat_title(rpc, thread_id, title)
        receipt = {
            "id": thread_id,
            "project": project,
            "project_id": project_id,
            "cwd": created["thread"].get("cwd") or cwd,
            "model": created.get("model"),
            "requested_effort": effort,
            "turn_id": turn["turn"]["id"],
            "status": "started",
        }
        if warning:
            receipt.update(requested_title=title, warning=warning)
        else:
            receipt["title"] = title
        print(json.dumps(receipt), flush=True)
        reported = True
        timer.cancel()
        while turn["turn"]["id"] not in completed:
            receive()
    except Exception as exc:
        if not reported:
            print(
                json.dumps(
                    {
                        "id": thread_id,
                        "error": str(exc),
                        "retry": "先检查项目聊天列表，避免重复创建。",
                    }
                ),
                flush=True,
            )
    finally:
        timer.cancel()
        server.stdin.close()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        worker(*json.loads(sys.stdin.buffer.readline()))
    else:
        p = argparse.ArgumentParser()
        scope = p.add_mutually_exclusive_group()
        scope.add_argument("--project")
        scope.add_argument("--project-name")
        p.add_argument("--title", required=True)
        p.add_argument("--message", required=True)
        p.add_argument("--model")
        p.add_argument("--effort")
        from mcp_server import handle_codex_create

        arguments = {k: v for k, v in vars(p.parse_args()).items() if v is not None}
        print(json.dumps(handle_codex_create(arguments), ensure_ascii=False))
