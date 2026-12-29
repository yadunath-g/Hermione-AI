import json
import os
import stat
import unittest
from unittest import mock

from tests.helpers import HermioneTest, action, main, needs_safe_writes


@needs_safe_writes
class WriteRaceTest(HermioneTest):
    """Each test changes the filesystem in the gap between a check and the write."""

    def setUp(self):
        super().setUp()
        self.outside = self.root / "outside"
        self.outside.mkdir()
        (self.outside / "f").write_text("victim")
        self.answer = "y"

    def assert_outside_untouched(self):
        self.assertEqual([p.name for p in self.outside.iterdir()], ["f"])
        self.assertEqual((self.outside / "f").read_text(), "victim")

    def write_after(self, name, change):
        """Run change() after the last path validation, just before writing."""
        real = main.anchored_parent

        def swapped(path):
            change()
            return real(path)

        with mock.patch.object(main, "anchored_parent", swapped):
            return main.execute_actions([action("WRITE_FILE", name, "new")])[0]

    def replace_with_link(self, path, target):
        if path.exists():
            path.rename(self.root / "moved")
        path.symlink_to(target)

    def test_parent_folder_swapped_for_link(self):
        for name in ("d/new", "d/f"):
            with self.subTest(name=name):
                folder = self.workspace / "d"
                folder.mkdir()
                ok, _ = self.write_after(name, lambda: self.replace_with_link(folder, self.outside))
                self.assertFalse(ok)
                self.assert_outside_untouched()
                folder.unlink()
                (self.root / "moved").rmdir()

    def test_missing_parent_appears_as_link(self):
        ok, _ = self.write_after("a/b/c", lambda: (self.workspace / "a").symlink_to(self.outside))
        self.assertFalse(ok)
        self.assert_outside_untouched()

    def test_workspace_swapped_for_link(self):
        ok, _ = self.write_after("f", lambda: self.replace_with_link(self.workspace, self.outside))
        self.assertFalse(ok)
        self.assert_outside_untouched()

    def test_new_target_appears_as_link(self):
        for target in (self.outside / "f", self.outside / "absent"):
            with self.subTest(target=target.name):
                link = self.workspace / "g"
                ok, _ = self.write_after("g", lambda: link.symlink_to(target))
                self.assertFalse(ok)
                self.assert_outside_untouched()
                link.unlink()

    def test_existing_target_swapped_for_link(self):
        target = self.workspace / "f"
        target.write_text("old")
        ok, _ = self.write_after("f", lambda: self.replace_with_link(target, self.outside / "f"))
        self.assertFalse(ok)
        self.assert_outside_untouched()

    def test_link_swapped_in_after_the_final_check(self):
        target = self.workspace / "f"
        target.write_text("old")
        real = os.replace

        def late_swap(*args, **kwargs):
            self.replace_with_link(target, self.outside / "f")
            return real(*args, **kwargs)

        with mock.patch.object(main.os, "replace", late_swap):
            main.execute_actions([action("WRITE_FILE", "f", "new")])
        self.assert_outside_untouched()
        self.assertFalse(target.is_symlink())  # the link itself was replaced

    def test_hard_link_to_outside_file(self):
        os.link(self.outside / "f", self.workspace / "h")
        ok, _ = main.execute_actions([action("WRITE_FILE", "h", "new")])[0]
        self.assertTrue(ok)
        self.assertEqual((self.workspace / "h").read_text(), "new")
        self.assert_outside_untouched()

    def test_normal_writes_still_work(self):
        script = self.workspace / "s.sh"
        script.write_text("old")
        script.chmod(0o750)
        (self.workspace / "alias").symlink_to(script)
        results = main.execute_actions([action("WRITE_FILE", "alias", "हि\n"),
                                        action("WRITE_FILE", "x/y/z", "deep")])
        self.assertTrue(all(ok for ok, _ in results), results)
        self.assertEqual(script.read_text(encoding="utf-8"), "हि\n")
        self.assertEqual(stat.S_IMODE(script.stat().st_mode), 0o750)
        self.assertEqual((self.workspace / "x/y/z").read_text(), "deep")
        self.assertEqual(list(self.workspace.rglob("*.tmp")), [])

    def test_failed_replace_keeps_the_original(self):
        (self.workspace / "f").write_text("old")
        with mock.patch.object(main.os, "replace", side_effect=OSError("disk")):
            ok, _ = main.execute_actions([action("WRITE_FILE", "f", "new")])[0]
        self.assertFalse(ok)
        self.assertEqual((self.workspace / "f").read_text(), "old")
        self.assertEqual([p.name for p in self.workspace.iterdir()], ["f"])

    def test_special_file_is_refused_before_asking(self):
        os.mkfifo(self.workspace / "pipe")
        ok, _ = main.execute_actions([action("WRITE_FILE", "pipe", "x")])[0]
        self.assertFalse(ok)
        self.assertEqual(self.prompts, [])


if __name__ == "__main__":
    unittest.main()
