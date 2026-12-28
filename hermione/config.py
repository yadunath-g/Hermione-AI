"""Where Hermione keeps user files, and how it finds the API key."""
import json
import os
import sys
import tempfile
from pathlib import Path


class ConfigError(Exception):
    pass


def _user_dir(windows_variable, windows_default, xdg_variable, xdg_default):
    home = Path.home()
    if os.name == "nt":
        return Path(os.environ.get(windows_variable) or home / windows_default) / "Hermione"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "Hermione"
    base = os.environ.get(xdg_variable, "")
    # The XDG rules say to ignore relative values.
    return (Path(base) if os.path.isabs(base) else home / xdg_default) / "hermione"


def config_dir():
    return _user_dir("APPDATA", "AppData/Roaming", "XDG_CONFIG_HOME", ".config")


def data_dir():
    return _user_dir("LOCALAPPDATA", "AppData/Local", "XDG_DATA_HOME", ".local/share")


def config_file():
    return config_dir() / "config.json"


def read_config():
    path = config_file()
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        # The reason is left out: parser messages can quote the file.
        raise ConfigError(f"{path} is unreadable or not valid JSON") from None
    if not isinstance(data, dict) or not isinstance(data.get("api_key", ""), str):
        raise ConfigError(f"{path} does not have the expected layout")
    return data


def save_api_key(key):
    """Write the key to a file only this user can read."""
    try:
        data = read_config()
    except ConfigError:
        data = {}  # the user is replacing a broken file
    data["api_key"] = key
    path = config_file()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")  # mode 0600
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    return path


def env_file_key(path):
    """The GROQ_API_KEY line of a .env file (the pre-0.3 setup method)."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return None
    for line in lines:
        line = line.strip()
        if line.startswith("GROQ_API_KEY="):
            return line.split("=", 1)[1].strip("'\" ") or None
    return None


def find_api_key():
    """Return (key, where it came from): environment, saved config, then ./.env."""
    key = os.environ.get("GROQ_API_KEY")
    if key:
        return key, "GROQ_API_KEY environment variable"
    key = read_config().get("api_key")
    if key:
        return key, str(config_file())
    key = env_file_key(Path(".env"))
    if key:
        return key, str(Path(".env").resolve())
    return None, None
