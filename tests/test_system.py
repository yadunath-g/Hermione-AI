"""Platform differences, checked on any machine by naming the system in a mock."""
import io
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import HermioneTest, action, main
from hermione import system


class WindowsAppTest(HermioneTest):
    def setUp(self):
        super().setUp()
        self.bin = self.root / "bin"
        self.project = self.root / "project"
        self.bin.mkdir()
        self.project.mkdir()
        old = os.getcwd()
        os.chdir(self.project)
        self.addCleanup(os.chdir, old)
        for patcher in (mock.patch.object(main.system, "PLATFORM", "windows"),
                        mock.patch.dict(os.environ, {"PATH": str(self.bin), "ProgramFiles": str(self.root / "pf")},
                                        clear=True)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def put(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
        return str(path)

    def open(self, name):
        self.answer = "y"
        return main.execute_actions([action("OPEN_APP", name)])[0]

    def test_finds_an_app_on_path(self):
        program = self.put(self.bin / "code.cmd")
        self.assertTrue(self.open("vscode")[0])
        self.assertEqual(self.popen.call_args.args[0], [program])

    def test_never_runs_a_program_from_the_current_folder(self):
        self.put(self.project / "code.cmd")
        for path in (".", "", str(self.project)):
            with self.subTest(path=path), mock.patch.dict(os.environ, {"PATH": path}):
                self.assertIsNone(system.find_windows_app("vscode"))
        self.popen.assert_not_called()

    def test_finds_an_app_in_its_install_folder(self):
        program = self.put(self.root / "pf/Mozilla Firefox/firefox.exe")
        self.assertTrue(self.open("firefox")[0])
        self.assertEqual(self.popen.call_args.args[0], [program])

    def test_missing_app_is_reported(self):
        ok, message = self.open("chrome")
        self.assertFalse(ok)
        self.assertIn("not found", message)
        self.popen.assert_not_called()

    def test_terminal_gets_its_own_window(self):
        system_root = self.root / "windows"
        self.put(system_root / "System32/cmd.exe")
        with mock.patch.dict(os.environ, {"SystemRoot": str(system_root)}):
            self.assertTrue(self.open("terminal")[0])
        self.assertNotIn("stdout", self.popen.call_args.kwargs)

    def test_names_outside_the_list_are_still_refused(self):
        ok, _ = self.open("powershell")
        self.assertFalse(ok)
        self.popen.assert_not_called()


class WindowsPathTest(HermioneTest):
    def test_network_and_drive_paths_are_refused_before_being_resolved(self):
        paths = (r"\\evil\share\x", "//evil/share/x", r"\\?\UNC\evil\share", r"C:\x", "C:x", r"\x", "/etc")
        with mock.patch.object(main.system, "PLATFORM", "windows"), \
                mock.patch.object(main.Path, "resolve") as resolve:
            for path in paths:
                for name in ("READ_FILE", "LIST_DIR", "CREATE_DIR"):
                    with self.subTest(path=path, name=name):
                        ok, message = main.execute_actions([action(name, path)])[0]
                        self.assertFalse(ok)
                        self.assertIn("escapes workspace", message)
            resolve.assert_not_called()
        self.assertEqual(self.prompts, [])


class MacAppTest(HermioneTest):
    def open(self, returncode, answer="y"):
        self.answer = answer
        with mock.patch.object(main.system, "PLATFORM", "macos"), \
                mock.patch.object(main.system.subprocess, "run",
                                  return_value=subprocess.CompletedProcess([], returncode)) as run:
            results = main.execute_actions([action("OPEN_APP", "chrome")])
        return results[0], run

    def test_uses_open_with_a_fixed_application_name(self):
        (ok, _), run = self.open(0)
        self.assertTrue(ok)
        self.assertEqual(run.call_args.args[0], ["/usr/bin/open", "-a", "Google Chrome"])

    def test_a_missing_app_is_a_failure(self):
        (ok, message), _ = self.open(1)
        self.assertFalse(ok)
        self.assertIn("could not be opened", message)

    def test_still_needs_approval(self):
        _, run = self.open(0, answer="n")
        run.assert_not_called()


class AppListTest(unittest.TestCase):
    def test_every_system_offers_the_same_names(self):
        self.assertEqual(set(system.LINUX_APPS), set(system.MAC_APPS))
        self.assertEqual(set(system.LINUX_APPS), set(system.WINDOWS_APPS))


class ConsoleTest(unittest.TestCase):
    def test_a_narrow_encoding_cannot_crash_or_hide_text(self):
        raw = io.BytesIO()
        stream = io.TextIOWrapper(raw, encoding="cp1252")
        with mock.patch.object(sys, "stdout", stream), mock.patch.object(sys, "stderr", stream), \
                mock.patch.object(system, "PLATFORM", "linux"):
            system.setup_console()
            print("bar \u2588 ok", end="", flush=True)
        self.assertEqual(raw.getvalue(), b"bar \\u2588 ok")


class NarrowTerminalTest(unittest.TestCase):
    def test_box_measures_what_will_really_be_printed(self):
        stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        with mock.patch.object(sys, "stdout", stream):
            lines = main.boxed("\u4e2d" * 30, 20).split("\n")
        self.assertTrue(all(line.startswith("    | ") and len(line) <= 26 for line in lines), lines)
        self.assertEqual("".join(line[6:] for line in lines), "\\u4e2d" * 30)


class DiagnosticsTest(HermioneTest):
    def test_reports_the_disk_that_holds_user_files(self):
        fake = mock.Mock()
        fake.virtual_memory.return_value = mock.Mock(percent=50, used=2**30, total=2**31)
        fake.disk_usage.return_value = mock.Mock(percent=10)
        fake.cpu_percent.return_value = 5
        for name, expected in (("linux", "/"), ("macos", str(Path.home())), ("windows", str(Path.home()))):
            with self.subTest(name=name), mock.patch.object(main, "psutil", fake), \
                    mock.patch.object(main.system, "PLATFORM", name):
                main.act_sys_diagnostics()
                fake.disk_usage.assert_called_with(expected)


if __name__ == "__main__":
    unittest.main()
