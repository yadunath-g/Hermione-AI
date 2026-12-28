"""Start the real program in a new process, with a stand-in `groq` package."""
import json
import os
import select
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
KEY = "gsk_" + "s" * 40

FAKE_GROQ = '''
import json, time, types

class AuthError(Exception):
    status_code = 401

class Groq:
    def __init__(self, api_key, **kwargs):
        self.key = api_key
        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self.create))

    def create(self, messages, **kwargs):
        if self.key.startswith("gsk_bad"):
            raise AuthError("Invalid API Key")
        last = messages[-1]["content"]
        if last == "slow":
            print("WAITING", flush=True)
            for _ in range(300):  # short sleeps: a signal just before one is not lost
                time.sleep(0.1)
        actions = [{"name": "CREATE_DIR", "args": ["made"]}] if last == "make a folder" else []
        content = json.dumps({"speech": "*nods* fake reply", "actions": actions})
        message = types.SimpleNamespace(content=content)
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=message)])
'''


@unittest.skipUnless(sys.platform.startswith("linux"), "uses Linux paths and terminals")
class LaunchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "fake/groq").mkdir(parents=True)
        (self.root / "fake/groq/__init__.py").write_text(FAKE_GROQ)
        self.env = {"PATH": os.environ.get("PATH", ""), "HOME": str(self.root), "TERM": "xterm",
                    "PYTHONPATH": f"{self.root / 'fake'}{os.pathsep}{REPO}",
                    "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1", "GROQ_API_KEY": KEY}
        self.data = self.root / ".local/share/hermione"

    def launch(self, typed="", args=(), command=None, **env):
        return subprocess.run([sys.executable, *(command or ["-m", "hermione"]), *args], input=typed,
                              env={**self.env, **env}, cwd=self.root, capture_output=True,
                              text=True, timeout=30)

    def test_start_tool_operation_memory_and_exit(self):
        first = self.launch("/remember likes tea\nmake a folder\nexit\n")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("fake reply", first.stdout)
        self.assertIn("Goodbye", first.stdout)
        self.assertTrue((self.data / "hermione_workspace/made").is_dir())
        second = self.launch("/notes\n")  # end of input leaves too
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("likes tea", second.stdout)
        self.assertNotIn(KEY, first.stdout + second.stdout)

    def test_main_py_still_launches(self):
        result = self.launch("exit\n", command=[str(REPO / "main.py")])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Goodbye", result.stdout)

    def test_missing_key(self):
        result = self.launch(GROQ_API_KEY="")
        self.assertEqual(result.returncode, 2)
        self.assertIn("hermione --configure", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_invalid_key_is_explained(self):
        result = self.launch("hi\nexit\n", GROQ_API_KEY="gsk_bad" + "x" * 30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("rejected the API key", result.stdout)

    def test_ctrl_c_in_a_terminal(self):
        import pty

        pid, terminal = pty.fork()
        if pid == 0:
            os.chdir(self.root)
            os.execve(sys.executable, [sys.executable, "-m", "hermione"], self.env)
        seen = bytearray()

        def wait_for(text, start=0):
            end = time.time() + 20
            while text.encode() not in seen[start:]:
                self.assertLess(time.time(), end, f"no {text!r} in {bytes(seen[-500:])!r}")
                if select.select([terminal], [], [], 0.1)[0]:
                    seen.extend(os.read(terminal, 4096))
            return seen.index(text.encode(), start) + len(text.encode())  # just past the match

        try:
            wait_for("/help")
            wait_for("Yadu")
            time.sleep(0.3)
            os.write(terminal, b"slow\r")
            wait_for("WAITING")
            os.kill(pid, signal.SIGINT)
            mark = wait_for("[Cancelled.]")
            wait_for("Yadu", mark)
            time.sleep(0.3)
            os.write(terminal, b"exit\r")
            wait_for("Goodbye", mark)
            _, status = os.waitpid(pid, 0)
            self.assertEqual(os.waitstatus_to_exitcode(status) if hasattr(os, "waitstatus_to_exitcode")
                             else status, 0)
            self.assertNotIn(b"Traceback", seen)
        finally:
            os.close(terminal)
        saved = json.loads((self.data / "hermione_memory.json").read_text())
        self.assertEqual(saved["history"], [])


if __name__ == "__main__":
    unittest.main()
