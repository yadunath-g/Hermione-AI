"""End-to-end check of an installed `hermione` command on any system.

It runs the real command and the real groq package against a small local server
that stands in for Groq: no API key, no network. Run it after installing:

    python tests/smoke_install.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

KEY = "gsk_" + "0" * 40  # not a real key
requests = []


def answer(messages):
    last = messages[-1]["content"]
    if "make a folder" in last and "ACTION RESULTS" not in last:
        return {"speech": "*nods* making it", "actions": [{"name": "CREATE_DIR", "args": ["made"]}],
                "done": False}
    if "check the system" in last and "ACTION RESULTS" not in last:
        return {"speech": "*nods* checking",
                "actions": [{"name": "SYS_DIAGNOSTICS", "args": []}], "done": False}
    if "write a file" in last and "ACTION RESULTS" not in last:
        return {"speech": "*nods* writing it",
                "actions": [{"name": "WRITE_FILE", "args": ["note.txt", "hello"]}], "done": False}
    return {"speech": "*nods* fake reply", "actions": [], "done": True}


class FakeGroq(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        requests.append(body)
        data = json.dumps({
            "id": "x", "object": "chat.completion", "created": 0, "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant",
                                     "content": json.dumps(answer(body["messages"]))}}],
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def check(condition, what, output=""):
    if not condition:
        sys.exit(f"FAILED: {what}\n{output}")
    print(f"ok: {what}")


def main():
    command = shutil.which("hermione", path=str(Path(sys.executable).parent)) \
        or shutil.which("hermione", path=str(Path(sys.executable).parent / "Scripts")) \
        or shutil.which("hermione")
    check(command, "the hermione command is installed")
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGroq)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as home:
        home = Path(home)
        env = {name: value for name, value in os.environ.items()
               if not name.upper().endswith("_PROXY") and name.upper() not in ("PYTHONPATH", "PYTHONUTF8",
                                                                             "PYTHONIOENCODING")}
        env.update(HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / "appdata"),
                   LOCALAPPDATA=str(home / "localappdata"), XDG_CONFIG_HOME=str(home / "config"),
                   XDG_DATA_HOME=str(home / "data"), GROQ_API_KEY=KEY, NO_PROXY="127.0.0.1",
                   GROQ_BASE_URL=f"http://127.0.0.1:{server.server_port}")

        def run(typed, *args):
            result = subprocess.run([command, *args], input=typed.encode(), env=env, cwd=home,
                                    capture_output=True, timeout=120)
            output = (result.stdout + result.stderr).decode("utf-8", "replace")
            check(result.returncode == 0, f"hermione {' '.join(args)} exits cleanly", output)
            check(KEY not in output and "Traceback" not in output, "no key or traceback shown", output)
            return output

        check("hermione" in run("", "--version").lower(), "--version")
        doctor = run("", "--doctor")
        workspace = Path(doctor.split("Workspace")[1].splitlines()[0].strip())
        check(home.resolve() in workspace.resolve().parents, "user files stay in this user's folders", doctor)

        writes = "available" in doctor.split("File writes")[1]
        # The "y" answers the confirmation that a file write asks for.
        first = run("/remember likes tea\nhello\n/agent check the system\n/agent make a folder\n"
                    f"/agent write a file\n{'y' + chr(10) if writes else ''}exit\n")
        check("fake reply" in first, "chat", first)
        check("CPU" in first and "Disk" in first, "system diagnostics", first)
        check((workspace / "made").is_dir(), "agent creates a folder", first)
        if writes:
            check((workspace / "note.txt").read_text(encoding="utf-8") == "hello",
                  "agent writes an approved file", first)
        else:
            check(not (workspace / "note.txt").exists(), "file writes are refused on this system", first)

        second = run("/notes\nexit\n")
        check("likes tea" in second, "memory persists between runs", second)
    server.shutdown()
    print(f"All checks passed ({len(requests)} requests to the fake server).")


if __name__ == "__main__":
    main()
