import json
import os
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import HermioneTest, action, main, reply
from hermione import __version__, cli, config

KEY = "gsk_" + "k" * 40


class StatusError(Exception):
    def __init__(self, status):
        super().__init__(f"Error code: {status} {KEY}")
        self.status_code = status


class CliTest(HermioneTest):
    def setUp(self):
        super().setUp()
        env = {"HOME": str(self.root), "XDG_CONFIG_HOME": str(self.root / "cfg"),
               "XDG_DATA_HOME": str(self.root / "data")}
        for patcher in (mock.patch.dict(os.environ, env),
                        mock.patch.object(cli, "interactive", lambda: True),
                        mock.patch.object(cli, "installed_version", lambda name: "1.0"),
                        mock.patch.object(main, "connect"),
                        mock.patch.object(main, "main")):
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop("GROQ_API_KEY", None)
        old = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, old)

    def run_cli(self, *args, keys=(), verdicts=("ok",)):
        with mock.patch.object(cli.getpass, "getpass", side_effect=list(keys)), \
                mock.patch.object(cli, "check_key", side_effect=list(verdicts)):
            return cli.run(list(args))

    def saved(self):
        return json.loads(config.config_file().read_text())["api_key"]

    def test_first_run_saves_the_key_and_starts(self):
        self.assertEqual(self.run_cli(keys=[KEY]), 0)
        self.assertEqual(self.saved(), KEY)
        main.connect.assert_called_once_with(KEY)
        main.main.assert_called_once()
        self.assertNotIn(KEY, self.output.getvalue())

    def test_rejected_and_malformed_keys_are_asked_again(self):
        self.assertEqual(self.run_cli(keys=["short", "x" * 40, KEY], verdicts=["rejected", "ok"]), 0)
        self.assertEqual(self.saved(), KEY)
        self.assertIn("rejected", self.output.getvalue())

    def test_three_bad_keys_give_up(self):
        self.assertEqual(self.run_cli(keys=[KEY] * 3, verdicts=["rejected"] * 3), 2)
        self.assertFalse(config.config_file().exists())
        main.main.assert_not_called()

    def test_offline_key_is_saved_only_with_consent(self):
        self.assertEqual(self.run_cli(keys=[KEY], verdicts=["unverified"]), 2)
        self.assertFalse(config.config_file().exists())
        self.answer = "y"
        self.assertEqual(self.run_cli(keys=[KEY], verdicts=["unverified"]), 0)
        self.assertEqual(self.saved(), KEY)

    def test_missing_key_without_a_terminal(self):
        with mock.patch.object(cli, "interactive", lambda: False), mock.patch("sys.stderr", self.output):
            self.assertEqual(self.run_cli(), 2)
        self.assertIn("GROQ_API_KEY", self.output.getvalue())

    def test_dotenv_key_needs_approval_and_is_then_saved(self):
        Path(".env").write_text(f"GROQ_API_KEY={KEY}\n")
        self.assertEqual(self.run_cli(keys=[""]), 2)  # declined, then setup cancelled
        main.connect.assert_not_called()
        self.answer = "y"
        self.assertEqual(self.run_cli(), 0)
        self.assertEqual(self.saved(), KEY)
        self.assertNotIn(KEY, self.output.getvalue())

    def test_dotenv_key_is_not_used_without_a_terminal(self):
        Path(".env").write_text(f"GROQ_API_KEY={KEY}\n")
        with mock.patch.object(cli, "interactive", lambda: False), mock.patch("sys.stderr", self.output):
            self.assertEqual(self.run_cli(), 2)
        main.connect.assert_not_called()

    def test_deleted_current_folder(self):
        config.save_api_key(KEY)
        with mock.patch.object(cli.Path, "cwd", side_effect=FileNotFoundError(2, "gone")):
            self.assertEqual(self.run_cli(), 0)

    def test_broken_config_stops_with_advice(self):
        config.config_file().parent.mkdir(parents=True)
        config.config_file().write_text("{")
        with mock.patch("sys.stderr", self.output):
            self.assertEqual(self.run_cli(), 2)
        self.assertIn("--configure", self.output.getvalue())

    def test_ctrl_c_during_setup(self):
        self.assertEqual(self.run_cli(keys=[KeyboardInterrupt()]), 130)

    def test_doctor_never_prints_the_key(self):
        config.save_api_key(KEY)
        self.assertEqual(self.run_cli("--doctor"), 0)
        self.assertIn("config.json", self.output.getvalue())
        self.assertNotIn(KEY[:8], self.output.getvalue())

    def test_missing_dependency(self):
        with mock.patch.object(cli, "installed_version", lambda name: None), \
                mock.patch.dict("sys.modules", {"groq": None}), mock.patch("sys.stderr", self.output):
            self.assertEqual(self.run_cli(), 1)
        self.assertIn("pip install groq", self.output.getvalue())

    def test_api_errors_are_readable_and_hold_no_key(self):
        self.assertIn("--configure", main.describe_error(StatusError(401)))
        self.assertIn("rate limit", main.describe_error(StatusError(429)))
        self.assertNotIn(KEY, main.describe_error(StatusError(500)))

    def test_banner_shows_version_and_workspace(self):
        main.banner()
        self.assertIn(__version__, self.output.getvalue())
        self.assertIn(str(self.workspace), self.output.getvalue())


class MigrationTest(HermioneTest):
    def setUp(self):
        super().setUp()
        self.old = self.root / "checkout"
        (self.old / "hermione_workspace").mkdir(parents=True)
        (self.old / "hermione_memory.json").write_text('{"notes": ["keep me"]}')
        (self.old / "hermione_workspace/a.txt").write_text("A")
        self.new_memory = self.root / "new/hermione_memory.json"
        self.new_workspace = self.root / "new/hermione_workspace"
        for patcher in (mock.patch.object(main, "MEMORY_FILE", self.new_memory),
                        mock.patch.object(main, "WORKSPACE", self.new_workspace),
                        mock.patch.object(cli, "interactive", lambda: True)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_yes_copies_and_keeps_the_originals(self):
        self.answer = "y"
        cli.migrate(self.old)
        self.assertEqual(main.load_memory()[0]["notes"], ["keep me"])
        self.assertEqual((self.new_workspace / "a.txt").read_text(), "A")
        self.assertTrue((self.old / "hermione_memory.json").exists())
        self.assertTrue((self.old / "hermione_workspace/a.txt").exists())

    def test_default_answer_copies_nothing(self):
        self.answer = ""
        cli.migrate(self.old)
        self.assertFalse(self.new_memory.exists() or self.new_workspace.exists())

    def newer_data(self):
        self.new_memory.parent.mkdir()
        self.new_memory.write_text('{"notes": ["newer"]}')
        self.new_workspace.mkdir()
        (self.new_workspace / "a.txt").write_text("newer")
        self.answer = "y"

    def test_automatic_import_never_replaces_and_hints_once(self):
        self.newer_data()
        cli.migrate(self.old)
        cli.migrate(self.old)
        self.assertIn("newer", self.new_memory.read_text())
        self.assertEqual(self.output.getvalue().count("--migrate-from"), 2)  # memory and workspace, once
        self.assertEqual(self.prompts, [])

    def test_explicit_import_backs_up_and_overwrites_no_files(self):
        self.newer_data()
        cli.migrate(self.old, explicit=True)
        self.assertIn("keep me", self.new_memory.read_text())
        backup = self.new_memory.with_name("hermione_memory.before-import.json")
        self.assertIn("newer", backup.read_text())
        self.assertEqual((self.new_workspace / "a.txt").read_text(), "newer")
        self.assertEqual((self.new_workspace / "imported.old/a.txt").read_text(), "A")

    def test_interrupted_copy_leaves_nothing_and_can_be_retried(self):
        self.answer = "y"

        def half(source, target):
            Path(target).write_text("{")
            raise KeyboardInterrupt

        with mock.patch.object(cli.shutil, "copyfile", half), self.assertRaises(KeyboardInterrupt):
            cli.migrate(self.old)
        self.assertFalse(self.new_memory.exists())
        self.assertEqual(list(self.new_memory.parent.iterdir()), [])
        cli.migrate(self.old)
        self.assertIn("keep me", self.new_memory.read_text())

    def test_pipes_are_skipped(self):
        os.mkfifo(self.old / "hermione_workspace/pipe")
        self.answer = "y"
        cli.migrate(self.old)
        self.assertEqual([p.name for p in self.new_workspace.iterdir()], ["a.txt"])

    def test_linked_sources_are_refused(self):
        private = self.root / "home"
        private.mkdir()
        (private / "id_rsa").write_text("secret")
        planted = self.root / "planted"
        planted.mkdir()
        (planted / "hermione_workspace").symlink_to(private)
        (planted / "hermione_memory.json").symlink_to(private / "id_rsa")
        self.answer = "y"
        self.assertFalse(cli.migrate(planted))
        self.assertFalse(self.new_memory.exists() or self.new_workspace.exists())
        self.assertIn("it is a link", self.output.getvalue())

    def test_without_a_terminal_nothing_is_copied(self):
        with mock.patch.object(cli, "interactive", lambda: False):
            cli.migrate(self.old)
        self.assertFalse(self.new_memory.exists())

    def test_links_are_not_followed_and_stay_blocked(self):
        secret = self.root / "secret"
        secret.write_text("private")
        (self.old / "hermione_workspace/link").symlink_to(secret)
        self.answer = "y"
        cli.migrate(self.old)
        self.assertTrue((self.new_workspace / "link").is_symlink())
        ok, _ = main.execute_actions([action("READ_FILE", "link")])[0]
        self.assertFalse(ok)


class SessionTest(HermioneTest):
    def session(self, *inputs):
        answers = iter(inputs)

        def typed(prompt):
            item = next(answers)
            if isinstance(item, BaseException):
                raise item
            return item
        self.answer = typed
        with mock.patch.object(main, "ask_model", return_value=("*nods* hi", [], reply(), False)), \
                mock.patch.object(main.os, "system"):
            main.main()
        return json.loads(main.MEMORY_FILE.read_text())

    def test_memory_persists_and_exit_is_graceful(self):
        self.session("/remember tea", "hello", "exit")
        saved = self.session(EOFError())
        self.assertEqual(saved["notes"], ["tea"])
        self.assertEqual([m["role"] for m in saved["history"]], ["user", "assistant"])
        self.assertIn("Goodbye", self.output.getvalue())

    def test_ctrl_c_during_a_reply_cancels_only_that_turn(self):
        def interrupted(text, memory, history):
            history.append({"role": "user", "content": text})
            raise KeyboardInterrupt

        with mock.patch.object(main, "chat_turn", interrupted):
            saved = self.session("hello", "/remember still running", KeyboardInterrupt())
        self.assertEqual((saved["history"], saved["notes"]), ([], ["still running"]))
        self.assertIn("[Cancelled.]", self.output.getvalue())

    def test_save_failure_does_not_crash(self):
        with mock.patch.object(main, "save_memory", side_effect=OSError("disk full")):
            answers = iter(["hello", "exit"])
            self.answer = lambda prompt: next(answers)
            with mock.patch.object(main, "ask_model", return_value=("hi", [], reply(), False)), \
                    mock.patch.object(main.os, "system"):
                main.main()
        self.assertIn("Could not save memory", self.output.getvalue())
        self.assertNotIn("Session saved", self.output.getvalue())

    def test_writes_are_refused_without_safe_system_calls(self):
        self.answer = "y"
        with mock.patch.object(main, "SAFE_WRITES", False):
            ok, message = main.execute_actions([action("WRITE_FILE", "f", "x")])[0]
        self.assertFalse(ok)
        self.assertIn("not supported", message)
        self.assertEqual(self.prompts, [])


if __name__ == "__main__":
    unittest.main()
