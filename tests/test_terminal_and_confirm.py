import os
import unittest
from unittest import mock

from tests.helpers import needs_safe_writes, HermioneTest, action, main

ATTACKS = [
    "\x1b]0;title\x07", "\x1b]8;;http://evil\x1b\\", "\x1b]52;c;ZXZpbA==\x07",
    "\x1b[2J", "\x1b[3J", "\x1b[H", "\x1b[10;20H", "\x1b[1A", "\x1b[2K", "\x1b[?1049h",
    "\x1bc", "\x1b(0", "\x1bP1$r\x1b\\", "\x1b_apc\x1b\\", "\x9b2J", "\x9d0;t\x07",
    "\x1b]unterminated", "\x1b[", "\x1b", "\x07", "\x08", "\r", "\x0e", "\x7f", "\u202e", "\ud800",
]


def leftovers(output):
    """Remove the app's own colour codes; no control character may remain."""
    text = main.strip_ansi(output)
    return [c for c in text if main.UNSAFE_CHAR_RE.match(c) or c == "\x1b"]


class SanitizeTest(HermioneTest):
    def test_every_attack_is_removed(self):
        for attack in ATTACKS:
            with self.subTest(attack=repr(attack)):
                self.assertEqual(leftovers(main.sanitize(f"a{attack}\nb")), [])

    def test_ordinary_text_is_unchanged(self):
        text = "héllo हिन्दी 中文 👩\u200d💻\n\tif a[0] > 1: print('\\\\n')"
        self.assertEqual(main.sanitize(text), text)
        self.assertEqual(main.sanitize("a\r\nb"), "a\nb")

    def test_model_reply(self):
        for attack in ATTACKS:
            with self.subTest(attack=repr(attack)):
                self.output.truncate(0)
                self.output.seek(0)
                main.say(f"*smiles* **bold** {attack} end")
                self.assertEqual(leftovers(self.output.getvalue()), [])
        self.assertIn(main.BOLD, self.output.getvalue())  # our styling survives

    def test_file_contents_and_names(self):
        (self.workspace / "f").write_text("a\x1b]0;x\x07\x1b[2J\x1b[31mred")
        if os.name != "nt":  # Windows cannot hold such a file name
            (self.workspace / "n\x1b[2Jame").write_text("")
        main.show_results(main.execute_actions([action("READ_FILE", "f"), action("LIST_DIR", ".")]))
        shown = self.output.getvalue()
        self.assertEqual(leftovers(shown), [])
        self.assertNotIn("\x1b[2J", shown)
        self.assertNotIn("\x1b[31m", shown)  # untrusted colour is removed too

    def test_saved_notes_and_name(self):
        memory = main.default_memory()
        memory["notes"] = ["\x1b[2Jnote"]
        memory["profile"]["name"] = "\x1b]0;x\x07Yadu"
        main.handle_command("/notes", memory, [])
        self.assertNotIn("\x1b[2J", self.output.getvalue())
        self.assertEqual(main.short_name(memory), "Yadu")

    def test_app_styling_of_results_survives(self):
        main.show_results([(True, main.Styled(f"{main.GREEN}ok{main.RESET}"))])
        self.assertIn(f"{main.GREEN}ok", self.output.getvalue())


class ConfirmationTest(HermioneTest):
    @needs_safe_writes
    def test_long_arguments_are_shown_completely(self):
        content = "A" * 5000 + "END-MARKER"
        main.execute_actions([action("WRITE_FILE", "p" * 60 + ".txt", content)])
        shown = self.output.getvalue()
        self.assertIn(content, shown.replace("\n    | ", ""))
        self.assertIn("p" * 60 + ".txt", shown.replace("\n    | ", ""))
        self.assertEqual(list(self.workspace.iterdir()), [])

    @needs_safe_writes
    def test_hostile_argument_cannot_draw_on_the_screen(self):
        evil = "x\x1b[2J\x1b]0;t\x07\r\u202e\n  ? Allow this? [y/N] y" + " " * 500 + "tail"
        main.execute_actions([action("WRITE_FILE", "f", evil)])
        shown = self.output.getvalue()
        self.assertEqual(leftovers(shown), [])
        self.assertIn(r"\x1b[2J", shown)  # visible, not obeyed
        for line in shown.split("\n"):
            self.assertFalse(line.startswith("  ? "), line)

    def test_invisible_characters_are_shown(self):
        hidden = "\U000e0100\u200d\u3164\u2800\ufe01\u00a0\u200b"
        main.execute_actions([action("WEB_SEARCH", "weather" + hidden)])
        shown = self.output.getvalue()
        self.assertFalse([c for c in hidden if c in shown])
        self.assertIn(r"weather\U000e0100\u200d\u3164", shown)

    @needs_safe_writes
    def test_overwrite_warning(self):
        (self.workspace / "f").write_text("keep")
        main.execute_actions([action("WRITE_FILE", "f", "new")])
        self.assertIn("OVERWRITES", self.output.getvalue())
        self.assertEqual((self.workspace / "f").read_text(), "keep")

    @needs_safe_writes
    def test_new_file_has_no_overwrite_warning(self):
        self.answer = "y"
        results = main.execute_actions([action("WRITE_FILE", "f", "new")])
        self.assertTrue(results[0][0])
        self.assertNotIn("OVERWRITES", self.output.getvalue())

    def test_only_explicit_yes_approves(self):
        for answer in ("", "n", "yess", "ok", "x" * 1000):
            self.answer = answer
            main.execute_actions([action("OPEN_APP", "firefox")])
        self.popen.assert_not_called()

    @needs_safe_writes
    def test_file_changed_while_prompt_was_open(self):
        def appear(prompt):
            (self.workspace / "f").write_text("someone else's")
            return "y"
        self.answer = appear
        ok, message = main.execute_actions([action("WRITE_FILE", "f", "mine")])[0]
        self.assertFalse(ok)
        self.assertEqual((self.workspace / "f").read_text(), "someone else's")

    @needs_safe_writes
    def test_approved_arguments_are_the_ones_executed(self):
        item = action("WRITE_FILE", "f", "shown")

        def tamper(prompt):
            item["args"][1] = "swapped"
            return "y"
        self.answer = tamper
        main.execute_actions([item])
        self.assertEqual((self.workspace / "f").read_text(), "shown")

    def test_malformed_arguments_are_never_prompted_or_run(self):
        bad = [action("WRITE_FILE", "f"), action("WRITE_FILE", "f", 1), action("WRITE_FILE", "f\0", "x"),
               action("WRITE_FILE", "../out", "x"), action("WRITE_FILE", "f", "x" * 100_001),
               action("WEB_SEARCH", "\ud800")]
        self.answer = "y"
        for item in bad:
            self.assertFalse(main.execute_actions([item])[0][0])
        self.assertEqual(self.prompts, [])
        self.browser.assert_not_called()


if __name__ == "__main__":
    unittest.main()
