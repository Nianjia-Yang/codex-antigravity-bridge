"""Install the Windows Codex skill and its Antigravity delivery sidecar."""

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile


SOURCE = Path(__file__).resolve().parent / "skills/antigravity-chat"
SIDECAR = "codex-chat-delivery"


def write_file(path, content):
    if path.is_file() and path.read_bytes() == content:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp_path = Path(tmp.name)
        try:
            tmp.write(content)
            tmp.close()
            os.replace(temp_path, path)
        finally:
            temp_path.unlink(missing_ok=True)


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def install(codex_home, config_dir, language_server):
    server = language_server.resolve(strict=True)
    if not server.is_file():
        raise ValueError("Expected the installed Antigravity language_server.exe")
    skill = codex_home.resolve() / "skills/antigravity-chat"
    script = skill / "scripts/chat.py"
    config = config_dir / "config.json"
    original = config.read_bytes() if config.is_file() else None
    settings = {} if original is None else json.loads(original.decode("utf-8-sig"))
    registration = settings.setdefault("sidecars", {}).setdefault(SIDECAR, {})
    registration["enabled"] = True
    definition = {
        "display_name": "Codex chat delivery",
        "description": "Create Antigravity App chats and deliver messages to existing chats.",
        "command": sys.executable,
        "args": ["-B", "-X", "utf8", str(script), "worker", "--protocol", "3"],
        "env": {"ANTIGRAVITY_CHAT_LANGUAGE_SERVER": str(server)},
        "restart_policy": "on-failure",
    }
    for relative in ("scripts/chat.py", "SKILL.md"):
        write_file(skill / relative, (SOURCE / relative).read_bytes())
    write_file(config_dir / "sidecars" / SIDECAR / "sidecar.json", json_bytes(definition))
    current = config.read_bytes() if config.is_file() else None
    if current != original:
        raise ValueError(
            "Antigravity settings changed during installation. Run the installer again."
        )
    if original is None or settings != json.loads(original.decode("utf-8-sig")):
        write_file(config, json_bytes(settings))
    return skill


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--language-server",
        type=Path,
        default=Path.home()
        / "AppData/Local/Programs/antigravity/resources/bin/language_server.exe",
        help="Path to language_server.exe in a custom Antigravity App installation",
    )
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("Background delivery currently supports Windows.")
    codex_home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        skill = install(codex_home, Path.home() / ".gemini/config", args.language_server)
    except (OSError, ValueError, AttributeError) as exc:
        sys.exit(f"Installation failed: {exc}")
    print(f"Installed antigravity-chat in {skill}")


if __name__ == "__main__":
    main()
