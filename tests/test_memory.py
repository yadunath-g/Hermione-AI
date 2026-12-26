import json
import unittest
from unittest import mock

from tests.helpers import HermioneTest, main

VALID = {"profile": {"name": "Asha", "age": 21}, "people": {"a": "b"}, "projects": {"p": {"x": 1}},
         "preferences": {"tea": True}, "notes": ["one", "दो"], "vault": {"kept": 1},
         "history": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "{}"}]}


class MemoryTest(HermioneTest):
    def load(self, content):
        main.MEMORY_FILE.write_bytes(content if isinstance(content, bytes) else json.dumps(content).encode())
        memory, history = main.load_memory()
        main.build_system_prompt(memory)
        main.short_name(memory)
        return memory, history

    def backups(self):
        return sorted(self.root.glob("*.corrupt*.json"))

    def test_valid_memory_round_trip(self):
        memory, history = self.load(VALID)
        main.save_memory(memory, history)
        self.assertEqual(json.loads(main.MEMORY_FILE.read_text(encoding="utf-8")), VALID)
        self.assertEqual(self.backups(), [])

    def test_missing_fields(self):
        memory, history = self.load({"notes": ["x"]})
        self.assertEqual((memory["notes"], history), (["x"], []))
        self.assertEqual(self.backups(), [])

    def test_null_fields(self):
        for key in main.default_memory():
            with self.subTest(key=key):
                memory, _ = self.load({**VALID, key: None})
                self.assertEqual(memory[key], main.default_memory()[key])
                other = "notes" if key != "notes" else "people"
                self.assertEqual(memory[other], VALID[other])
        self.load({"profile": {"name": None}, "notes": [None]})

    def test_wrong_types_are_backed_up_and_other_fields_kept(self):
        for key in main.default_memory():
            with self.subTest(key=key):
                original = {**VALID, key: 5}
                memory, _ = self.load(original)
                self.assertEqual(memory[key], main.default_memory()[key])
                self.assertIn(original, [json.loads(b.read_text()) for b in self.backups()])

    def test_text_note_is_kept(self):
        memory, _ = self.load({"notes": "buy milk"})
        self.assertEqual(memory["notes"], ["buy milk"])

    def test_bad_history_entries(self):
        good = {"role": "user", "content": "hi"}
        _, history = self.load({"history": [good, None, {"role": "user"}, {"role": "system", "content": "x"}]})
        self.assertEqual(history, [good])
        self.assertEqual(len(self.backups()), 1)

    def test_corrupt_files(self):
        for number, content in enumerate((b"{bad", b"\xff\xfe\x00", b"[1,2]", b"", b"[" * 100_000), 1):
            with self.subTest(content=content[:8]):
                memory, _ = self.load(content)
                self.assertEqual(memory, main.default_memory())
                self.assertEqual(len(self.backups()), number)  # earlier backups survive
                self.assertIn(content, [b.read_bytes() for b in self.backups()])

    def test_byte_order_mark_is_accepted(self):
        memory, _ = self.load(b"\xef\xbb\xbf" + json.dumps(VALID).encode())
        self.assertEqual(memory["notes"], VALID["notes"])

    def test_data_that_cannot_be_saved_is_backed_up(self):
        deep = b'{"vault":' + b"[" * 5000 + b"]" * 5000 + b"}"
        for content in (b'{"notes":["a\\ud800"]}', deep):
            memory, history = self.load(content)
            main.save_memory(memory, history)  # must not raise
            self.assertIn(content, [b.read_bytes() for b in self.backups()])

    def test_no_backup_means_no_overwrite(self):
        with mock.patch.object(main.shutil, "copy2", side_effect=OSError):
            memory, history = self.load(b"{bad")
        main.save_memory(memory, history)
        self.assertEqual(main.MEMORY_FILE.read_bytes(), b"{bad")


if __name__ == "__main__":
    unittest.main()
