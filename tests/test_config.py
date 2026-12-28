import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import main  # noqa: F401  (imports the app with no key or network)
from hermione import config

KEY = "gsk_" + "a" * 40


class ConfigTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        env = {"HOME": str(self.root), "XDG_CONFIG_HOME": str(self.root / "cfg"),
               "XDG_DATA_HOME": str(self.root / "data")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("GROQ_API_KEY", None)
        old = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, old)

    @unittest.skipUnless(os.name == "posix" and os.uname().sysname == "Linux", "Linux paths")
    def test_linux_locations_and_relative_xdg_is_ignored(self):
        self.assertEqual(config.config_file(), self.root / "cfg/hermione/config.json")
        self.assertEqual(config.data_dir(), self.root / "data/hermione")
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": "relative"}):
            self.assertEqual(config.data_dir(), self.root / ".local/share/hermione")

    def test_key_persists_privately(self):
        path = config.save_api_key(KEY)
        self.assertEqual(config.find_api_key(), (KEY, str(path)))
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(list(path.parent.glob("*.tmp")), [])

    def test_saving_keeps_other_settings(self):
        path = config.save_api_key(KEY)
        path.write_text(json.dumps({"api_key": "old", "other": 1}))
        config.save_api_key(KEY)
        self.assertEqual(json.loads(path.read_text()), {"api_key": KEY, "other": 1})

    def test_precedence_environment_then_config_then_dotenv(self):
        Path(".env").write_text('GROQ_API_KEY="from-dotenv"\n')
        self.assertEqual(config.find_api_key()[0], "from-dotenv")
        config.save_api_key(KEY)
        self.assertEqual(config.find_api_key()[0], KEY)
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "from-env"}):
            self.assertEqual(config.find_api_key()[0], "from-env")

    def test_nothing_configured(self):
        self.assertEqual(config.find_api_key(), (None, None))

    def test_broken_config_is_reported_without_its_content(self):
        path = config.config_file()
        path.parent.mkdir(parents=True)
        for content in ("{" + KEY, "[1]", '{"api_key": 5}', "\udcff"):
            with self.subTest(content=content[:6]):
                path.write_bytes(content.encode("utf-8", "surrogateescape"))
                with self.assertRaises(config.ConfigError) as caught:
                    config.find_api_key()
                self.assertNotIn(KEY, str(caught.exception))
        config.save_api_key(KEY)  # configuring again repairs it
        self.assertEqual(config.find_api_key()[0], KEY)


if __name__ == "__main__":
    unittest.main()
