#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"


def normalize_path(value: str, base: Path) -> Path:
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = (base / candidate).resolve()
    else:
        candidate = candidate.resolve()
    return candidate


def shell_join(parts: list[str]) -> str:
    return " ".join(shlex.quote(part) for part in parts)


@dataclass
class AppState:
    cwd: Path = field(default_factory=lambda: ROOT)
    selected: str | None = None
    history: list[str] = field(default_factory=lambda: [str(ROOT)])
    history_index: int = 0
    events: list[dict[str, Any]] = field(default_factory=list)
    shell_log: list[dict[str, Any]] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def add_event(self, kind: str, message: str, command: str | None = None) -> None:
        event = {
            "id": int(time.time() * 1000),
            "ts": time.strftime("%H:%M:%S"),
            "kind": kind,
            "message": message,
            "command": command,
        }
        self.events.append(event)
        self.events = self.events[-80:]

    def add_shell_entry(self, command: str, output: str, cwd_before: str, cwd_after: str) -> None:
        entry = {
            "id": int(time.time() * 1000),
            "ts": time.strftime("%H:%M:%S"),
            "command": command,
            "output": output.strip(),
            "cwdBefore": cwd_before,
            "cwdAfter": cwd_after,
        }
        self.shell_log.append(entry)
        self.shell_log = self.shell_log[-80:]

    def set_cwd(self, path: Path, *, push_history: bool = True) -> None:
        resolved = path.resolve()
        self.cwd = resolved
        if push_history:
            trimmed = self.history[: self.history_index + 1]
            trimmed.append(str(resolved))
            self.history = trimmed[-100:]
            self.history_index = len(self.history) - 1

    def can_go_back(self) -> bool:
        return self.history_index > 0

    def can_go_forward(self) -> bool:
        return self.history_index < len(self.history) - 1


STATE = AppState()


def prune_history(paths: list[Path]) -> None:
    removed = {str(path.resolve()) for path in paths}
    filtered: list[str] = []
    current_entry = STATE.history[STATE.history_index] if STATE.history else str(STATE.cwd)
    for entry in STATE.history:
        if any(entry == path or entry.startswith(f"{path}{os.sep}") for path in removed):
            continue
        filtered.append(entry)
    if not filtered:
        filtered = [str(ROOT)]
    if current_entry in filtered:
        STATE.history_index = filtered.index(current_entry)
    else:
        STATE.history_index = len(filtered) - 1
    STATE.history = filtered


def list_directory(path: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    try:
        children = sorted(path.iterdir(), key=lambda entry: (not entry.is_dir(), entry.name.lower()))
    except OSError:
        return items
    for entry in children:
        stat = entry.stat()
        items.append(
            {
                "name": entry.name,
                "path": str(entry),
                "isDir": entry.is_dir(),
                "size": stat.st_size,
                "mtime": int(stat.st_mtime),
            }
        )
    return items


def build_state_payload() -> dict[str, Any]:
    cwd = STATE.cwd
    return {
        "cwd": str(cwd),
        "selected": STATE.selected,
        "items": list_directory(cwd),
        "events": list(reversed(STATE.events)),
        "shellLog": list(reversed(STATE.shell_log)),
        "history": {
            "index": STATE.history_index,
            "entries": STATE.history,
            "canGoBack": STATE.can_go_back(),
            "canGoForward": STATE.can_go_forward(),
        },
    }


def run_shell_command(command: str) -> dict[str, Any]:
    cwd_before = str(STATE.cwd)
    marker = "__FM_SH_PWD__"
    wrapped = (
        "set +e\n"
        f'cd {shlex.quote(cwd_before)}\n'
        f'eval {shlex.quote(command)}\n'
        f'printf "\\n{marker}%s\\n" "$PWD"\n'
    )
    completed = subprocess.run(
        ["/bin/bash", "--noprofile", "--norc", "-lc", wrapped],
        capture_output=True,
        text=True,
        cwd=cwd_before,
    )
    output = completed.stdout + completed.stderr
    cwd_after = cwd_before
    cleaned_lines: list[str] = []
    for line in output.splitlines():
        if line.startswith(marker):
            cwd_after = line[len(marker) :]
        else:
            cleaned_lines.append(line)
    clean_output = "\n".join(cleaned_lines).strip()
    STATE.set_cwd(Path(cwd_after), push_history=(cwd_after != cwd_before))
    STATE.add_shell_entry(command, clean_output, cwd_before, cwd_after)
    STATE.add_event("shell", f"Commande exécutée: {command}", command)
    return {
        "ok": completed.returncode == 0,
        "returncode": completed.returncode,
        "output": clean_output,
        "cwd": cwd_after,
    }


def do_open(path_value: str) -> dict[str, Any]:
    target = normalize_path(path_value, STATE.cwd)
    if not target.is_dir():
        raise ValueError("Le chemin cible n'est pas un dossier")
    previous = STATE.cwd
    STATE.set_cwd(target, push_history=(target != previous))
    STATE.add_event("nav", f"Navigation vers {target}", f"cd {shlex.quote(str(target))}")
    return {"ok": True}


def do_history(direction: str) -> dict[str, Any]:
    if direction == "back" and STATE.can_go_back():
        STATE.history_index -= 1
    elif direction == "forward" and STATE.can_go_forward():
        STATE.history_index += 1
    else:
        return {"ok": True}
    target = Path(STATE.history[STATE.history_index])
    if not target.exists():
        prune_history([target])
        STATE.cwd = Path(STATE.history[STATE.history_index])
        STATE.add_event("sync", f"Historique nettoyé, cible absente: {target}", None)
        return {"ok": True}
    STATE.cwd = target
    STATE.add_event("nav", f"Historique {direction}: {target}", None)
    return {"ok": True}


def ensure_name_available(name: str) -> None:
    if not name or "/" in name or "\x00" in name:
        raise ValueError("Nom invalide")


def do_create(kind: str, name: str) -> dict[str, Any]:
    ensure_name_available(name)
    target = STATE.cwd / name
    if target.exists():
        raise ValueError("Le chemin existe déjà")
    if kind == "folder":
        target.mkdir()
        command = shell_join(["mkdir", name])
    else:
        target.touch()
        command = shell_join(["touch", name])
    STATE.add_event("fs", f"Création de {target.name}", command)
    return {"ok": True}


def do_rename(source: str, target_name: str) -> dict[str, Any]:
    ensure_name_available(target_name)
    src = normalize_path(source, STATE.cwd)
    dest = src.with_name(target_name)
    src.rename(dest)
    if STATE.selected == str(src):
        STATE.selected = str(dest)
    command = shell_join(["mv", src.name, dest.name])
    STATE.add_event("fs", f"Renommage {src.name} -> {dest.name}", command)
    return {"ok": True}


def do_delete(paths: list[str]) -> dict[str, Any]:
    if not paths:
        raise ValueError("Aucune cible fournie")
    targets = [normalize_path(path, STATE.cwd) for path in paths]
    for target in targets:
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        if STATE.selected == str(target):
            STATE.selected = None
    prune_history(targets)
    if not STATE.cwd.exists():
        STATE.cwd = ROOT
    command = shell_join(["rm", "-rf", *[str(path.name) for path in targets]])
    STATE.add_event("fs", f"Suppression de {len(targets)} élément(s)", command)
    return {"ok": True}


def do_copy_or_move(source: str, destination_dir: str, mode: str) -> dict[str, Any]:
    src = normalize_path(source, STATE.cwd)
    dest_dir = normalize_path(destination_dir, STATE.cwd)
    if not dest_dir.is_dir():
        raise ValueError("Le dossier de destination n'existe pas")
    dest = dest_dir / src.name
    if src == dest:
        raise ValueError("Source et destination identiques")
    if mode == "copy":
        if src.is_dir():
            shutil.copytree(src, dest, dirs_exist_ok=True)
            command = shell_join(["cp", "-R", src.name, str(dest)])
        else:
            shutil.copy2(src, dest)
            command = shell_join(["cp", src.name, str(dest)])
        message = f"Copie de {src.name} vers {dest_dir}"
    else:
        shutil.move(str(src), str(dest))
        command = shell_join(["mv", str(src), str(dest)])
        message = f"Déplacement de {src.name} vers {dest_dir}"
    STATE.add_event("fs", message, command)
    return {"ok": True}


class AppHandler(SimpleHTTPRequestHandler):
    def translate_path(self, path: str) -> str:
        parsed = urlparse(path)
        rel_path = parsed.path.lstrip("/") or "index.html"
        return str((STATIC_DIR / rel_path).resolve())

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/state":
            self.respond_json(build_state_payload())
            return
        super().do_GET()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(length).decode("utf-8") if length else "{}"
        payload = json.loads(raw_body or "{}")

        with STATE.lock:
            try:
                if parsed.path == "/api/select":
                    STATE.selected = payload.get("path")
                    result = {"ok": True}
                elif parsed.path == "/api/open":
                    result = do_open(payload["path"])
                elif parsed.path == "/api/history":
                    result = do_history(payload["direction"])
                elif parsed.path == "/api/create":
                    result = do_create(payload["kind"], payload["name"].strip())
                elif parsed.path == "/api/rename":
                    result = do_rename(payload["source"], payload["targetName"].strip())
                elif parsed.path == "/api/delete":
                    result = do_delete(payload["paths"])
                elif parsed.path == "/api/transfer":
                    result = do_copy_or_move(payload["source"], payload["destinationDir"], payload["mode"])
                elif parsed.path == "/api/shell":
                    result = run_shell_command(payload["command"])
                elif parsed.path == "/api/refresh":
                    STATE.add_event("sync", "Rafraîchissement manuel", "ls")
                    result = {"ok": True}
                else:
                    self.respond_error(HTTPStatus.NOT_FOUND, "Route inconnue")
                    return
            except Exception as exc:
                self.respond_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return

        self.respond_json({**result, "state": build_state_payload()})

    def respond_json(self, payload: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def respond_error(self, status: HTTPStatus, message: str) -> None:
        self.respond_json({"ok": False, "error": message}, status=status)


def main() -> None:
    host = os.environ.get("FM_SH_HOST", "127.0.0.1")
    port = int(os.environ.get("FM_SH_PORT", "8000"))
    server = ThreadingHTTPServer((host, port), AppHandler)
    print(f"fm_sh listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
