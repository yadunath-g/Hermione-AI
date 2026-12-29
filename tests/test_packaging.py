"""Install the project into a throwaway virtual environment and run `hermione`.

Offline: dependencies are not installed. Skipped if setuptools is unavailable.
"""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def has_build_tools():
    """This offline build uses the local setuptools, which must be new enough."""
    if not all(importlib.util.find_spec(name) for name in ("setuptools", "pip")):
        return False
    from importlib.metadata import version

    return int(version("setuptools").split(".")[0]) >= 77


@unittest.skipUnless(os.name == "posix" and has_build_tools(), "needs pip and setuptools 77 or newer")
class PackagingTest(unittest.TestCase):
    def test_installed_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            source = tmp / "source"  # building writes into the source folder
            shutil.copytree(REPO, source, ignore=shutil.ignore_patterns(
                ".git", ".venv", "venv", "build", "*.egg-info", "__pycache__",
                ".env", "hermione_memory*", "hermione_workspace"))

            def run(*command, **kwargs):
                return subprocess.run(command, capture_output=True, text=True, timeout=240, **kwargs)

            wheels = tmp / "wheels"
            built = run(sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation",
                        "--no-index", "-w", str(wheels), str(source))
            if built.returncode and "bdist_wheel" in built.stderr:
                self.skipTest("the wheel package is not installed")
            self.assertEqual(built.returncode, 0, built.stderr)
            self.assertEqual(run(sys.executable, "-m", "venv", str(tmp / "env")).returncode, 0)
            python = tmp / "env/bin/python"
            installed = run(str(python), "-m", "pip", "install", "--no-deps", "--no-index",
                            str(next(wheels.glob("*.whl"))))
            self.assertEqual(installed.returncode, 0, installed.stderr)

            env = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp)}
            command = str(tmp / "env/bin/hermione")
            version = run(command, "--version", env=env, cwd=tmp)
            self.assertIn("Hermione 0.1.0rc1", version.stdout, version.stderr)
            self.assertIn("--configure", run(command, "--help", env=env, cwd=tmp).stdout)
            # Without dependencies it must explain itself, not crash.
            bare = run(command, env=env, cwd=tmp)
            self.assertEqual(bare.returncode, 1)
            self.assertIn("pip install groq", bare.stderr)
            metadata = run(str(python), "-c", "from importlib.metadata import requires;"
                           "print(requires('hermione-ai'))", env=env, cwd=tmp).stdout
            self.assertIn("groq", metadata)
            self.assertIn("psutil", metadata)


if __name__ == "__main__":
    unittest.main()
