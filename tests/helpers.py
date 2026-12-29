"""Import main.py with a fake Groq package: no key, network or API calls."""
import contextlib
import io
import json
import os
import platform
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock



def home_env(root):
    """Point every per-user location, on any system, inside root."""
    return {"HOME": str(root), "USERPROFILE": str(root),
            "APPDATA": str(root / "appdata"), "LOCALAPPDATA": str(root / "localappdata"),
            "XDG_CONFIG_HOME": str(root / "cfg"), "XDG_DATA_HOME": str(root / "data")}


# Older Pythons on Windows start a process the first time this is asked. Ask now,
# so the answer is cached before tests replace subprocess.Popen.
platform.uname()

fake_groq = types.ModuleType("groq")
fake_groq.Groq = lambda **kwargs: None

with mock.patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), \
        mock.patch.dict(sys.modules, {"groq": fake_groq}):
    import main


def action(name, *args):
    return {"name": name, "args": list(args)}


def reply(actions=(), done=False, speech="*nods* ok"):
    return json.dumps({"speech": speech, "actions": list(actions), "done": done})


class FakeClient:
    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []
        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self.create))

    def create(self, **request):
        self.requests.append(json.loads(json.dumps(request)))
        content = self.replies.pop(0)
        message = types.SimpleNamespace(content=content)
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=message)])


# Hermione refuses to write files where it cannot do so safely (Windows), so
# tests of what a successful write does cannot run there.
needs_safe_writes = unittest.skipUnless(main.SAFE_WRITES, "file writes are disabled on this system")


class HermioneTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.workspace = self.root / "hermione_workspace"
        self.workspace.mkdir()
        self.browser = mock.Mock()
        self.popen = mock.Mock()
        self.prompts = []
        self.answer = "n"
        self.output = io.StringIO()
        for patcher in (
            mock.patch.object(main, "WORKSPACE", self.workspace),
            # App launching is the same on every test machine unless a test
            # chooses another system.
            mock.patch.object(main.system, "PLATFORM", "linux"),
            mock.patch.object(main, "MEMORY_FILE", self.root / "hermione_memory.json"),
            mock.patch.object(main.webbrowser, "open", self.browser),
            mock.patch.object(main.subprocess, "Popen", self.popen),
            mock.patch.object(main, "Spinner", contextlib.nullcontext),
            mock.patch.object(main, "flush_input", lambda: None),
            mock.patch("builtins.input", self.fake_input),
            mock.patch("time.sleep", lambda seconds: None),
            contextlib.redirect_stdout(self.output),
        ):
            patcher.__enter__()
            self.addCleanup(patcher.__exit__, None, None, None)

    def fake_input(self, prompt=""):
        self.prompts.append(prompt)
        return self.answer(prompt) if callable(self.answer) else self.answer

    def agent(self, *replies):
        client = FakeClient(*replies)
        history = []
        with mock.patch.object(main, "client", client):
            main.run_agent("do the task", main.default_memory(), history)
        return client
