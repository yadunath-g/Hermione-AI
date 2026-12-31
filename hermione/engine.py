"""Client for hermione-engine; the contract is docs/PROTOCOL.md.

Each call starts its own engine process, so a hang or crash cannot affect the
next one. Nothing here asks the user: app.py gets approval before calling.
"""
import contextlib
import json
import os
import threading
import uuid
from pathlib import Path
from subprocess import DEVNULL, PIPE, Popen, TimeoutExpired

from hermione import config

DEADLINE = 20  # seconds, then the engine is killed
MAX_REQUEST_BYTES = 65_536
MAX_RESPONSE_BYTES = 1_048_576
NAME = "hermione-engine" + (".exe" if os.name == "nt" else "")
SOURCE_BUILD = Path(__file__).resolve().parent.parent / "rust/hermione-engine/target/release" / NAME
MISSING = ("hermione-engine was not found (build it with `cargo build --release --locked` "
           "in rust/hermione-engine, or set HERMIONE_ENGINE to its full path)")


class EngineError(Exception):
    def __init__(self, code, message):
        super().__init__(f"{message} [{code}]")
        self.code = code


def find_engine():
    """The binary to run, or None. PATH and the current folder are never searched."""
    chosen = os.environ.get("HERMIONE_ENGINE")
    if chosen:
        path = Path(chosen)
        return path if path.is_absolute() and path.is_file() else None
    for path in (config.data_dir() / "bin" / NAME, SOURCE_BUILD):
        if path.is_file():
            return path
    return None


def exchange(command, line, timeout):
    """Send one line and return the engine's first line, within the deadline."""
    env = {k: v for k, v in os.environ.items() if k != "GROQ_API_KEY"}
    try:
        process = Popen(command, stdin=PIPE, stdout=PIPE, stderr=DEVNULL, env=env)
    except OSError:
        raise EngineError("unavailable", "the engine could not be started") from None
    received = []

    def talk():
        with contextlib.suppress(OSError):  # it may die before reading
            process.stdin.write(line)
        with contextlib.suppress(OSError):
            process.stdin.close()
        with contextlib.suppress(OSError, ValueError):
            received.append(process.stdout.readline(MAX_RESPONSE_BYTES + 2))

    worker = threading.Thread(target=talk, daemon=True)
    try:
        worker.start()
        worker.join(timeout)
        if worker.is_alive():
            raise EngineError("engine_timeout", f"no answer within {timeout} seconds; engine killed")
        with contextlib.suppress(TimeoutExpired):
            process.wait(1)
    finally:  # also on Ctrl+C
        if process.poll() is None:
            process.kill()
            process.wait()
        worker.join(1)
        if not worker.is_alive():  # closing under a blocked read would hang
            process.stdout.close()
    reply = received[0] if received else b""
    if len(reply) > MAX_RESPONSE_BYTES + 1:
        raise EngineError("bad_response", "the engine's answer was too large")
    if not reply.endswith(b"\n"):
        raise EngineError("crashed", f"the engine stopped without answering (exit {process.returncode})")
    return reply


def call(action, params=None, command=None, timeout=DEADLINE):
    """Return the response's data, or raise EngineError. command is for tests."""
    if command is None:
        path = find_engine()
        if not path:
            raise EngineError("missing", MISSING)
        command = [str(path)]
    request_id = uuid.uuid4().hex
    line = json.dumps({"v": 1, "id": request_id, "action": action, "params": params or {}}).encode()
    if len(line) > MAX_REQUEST_BYTES:
        raise EngineError("message_too_large", "the request is too large")
    raw = exchange(command, line + b"\n", timeout)
    try:
        reply = json.loads(raw.decode("utf-8"))
        if reply["v"] != 1 or reply["id"] not in (request_id, None):
            raise ValueError("wrong version or id")
        if reply["ok"] is True and reply["id"] == request_id and isinstance(reply["data"], dict):
            return reply["data"]
        if reply["ok"] is not False:
            raise ValueError("neither success nor failure")
        code, message = str(reply["error"]["code"])[:40], str(reply["error"]["message"])[:200]
    except (ValueError, KeyError, TypeError, RecursionError):
        raise EngineError("bad_response", "the engine's answer was not understood") from None
    raise EngineError(code, message)


def check_command(argv):
    """Refuse a command before the user is asked about it. The engine checks again."""
    if list(argv) not in call("ping").get("allowed_commands", []):
        raise EngineError("command_not_allowed", "command is not on the engine's allowlist")


def list_processes(sort_by, name_filter):
    """Process names are untrusted text, written by others."""
    data = call("list_processes", {"sort_by": sort_by or "cpu", "name_filter": name_filter or None})
    try:
        rows = [f"{p['pid']:>7} {p['cpu_percent']:>6.1f}% {p['memory_bytes'] // 2**20:>6} MB  {p['name']}"
                for p in data["processes"]]
        head = f"{len(rows)} of {data['total_matched']} processes, by {sort_by or 'cpu'}:"
    except (KeyError, TypeError, ValueError):
        raise EngineError("bad_response", "the process list was not understood") from None
    return "\n".join([head, *rows])


def run_command(argv):
    """Run an allowlisted command the user has approved. Its output is untrusted."""
    data = call("run_command", {"argv": list(argv)})
    try:
        parts = [f"$ {' '.join(argv)} (exit {data['exit_code']})", data["stdout"].rstrip()]
        if data["stderr"]:
            parts.append("stderr: " + data["stderr"].rstrip())
        if data["stdout_truncated"] or data["stderr_truncated"]:
            parts.append("(output cut at the size limit)")
        text = "\n".join(parts)
        succeeded = data["exit_code"] == 0
    except (KeyError, TypeError, AttributeError):
        raise EngineError("bad_response", "the command result was not understood") from None
    if not succeeded:
        raise RuntimeError(text)
    return text
