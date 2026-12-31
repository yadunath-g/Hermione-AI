"""The `hermione` command: options, first-run setup and diagnostics."""
import argparse
import getpass
import os
import platform
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from hermione import __version__, app, config, engine
from hermione.system import setup_console

KEY_PAGE = "https://console.groq.com/keys"


def interactive():
    return sys.stdin.isatty() and sys.stdout.isatty()


def ask_yes(question):
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def check_key(key):
    """'ok', 'rejected', or 'unverified' (for example when offline)."""
    from groq import Groq

    try:
        Groq(api_key=key, timeout=10, max_retries=0).models.list()  # uses no tokens
    except Exception as e:
        return "rejected" if getattr(e, "status_code", None) in (401, 403) else "unverified"
    return "ok"


def setup():
    """Ask for the API key, check it and save it. Returns the key or None."""
    print(f"\nHermione setup\nCreate a key at {KEY_PAGE}\nIt will be saved in {config.config_file()}")
    for _ in range(3):
        try:
            key = getpass.getpass("Groq API key (input is hidden, Enter to cancel): ").strip()
        except EOFError:
            key = ""
        if not key:
            break
        if len(key) < 20 or not key.isascii() or any(c.isspace() for c in key):
            print("That does not look like an API key. Paste the whole key.")
            continue
        print("Checking the key...")
        verdict = check_key(key)
        if verdict == "rejected":
            print("Groq rejected that key.")
            continue
        if verdict == "unverified" and not ask_yes("The key could not be checked (are you online?). Save it anyway?"):
            break
        try:
            config.save_api_key(key)
        except OSError as e:
            print(f"Could not save the key: {e.strerror}. It will be used for this session only.")
            return key
        print("Key saved.\n")
        return key
    print("Setup cancelled; nothing was saved.")
    return None


def free_name(path, label):
    """A sibling of path that does not exist yet, such as memory.before-import.json."""
    number = 1
    while True:
        extra = label if number == 1 else f"{label}{number}"
        candidate = path.with_name(f"{path.stem}.{extra}{path.suffix}")
        if not os.path.lexists(candidate):
            return candidate
        number += 1


def special_files(folder, names):
    """Pipes, sockets and devices cannot be copied; links are copied as links."""
    paths = ((name, Path(folder) / name) for name in names)
    return [name for name, p in paths if not (p.is_symlink() or p.is_file() or p.is_dir())]


def copy_complete(old, new):
    """Copy to a temporary name and rename, so no partial result is left behind."""
    new.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    holder = Path(tempfile.mkdtemp(dir=new.parent, prefix="import-"))
    try:
        partial = holder / new.name
        if old.is_dir():
            shutil.copytree(old, partial, symlinks=True, ignore=special_files)
        else:
            shutil.copyfile(old, partial)
            os.chmod(partial, 0o600)
        os.replace(partial, new)
    finally:
        shutil.rmtree(holder, ignore_errors=True)


def handled_folders():
    try:
        return (app.MEMORY_FILE.parent / "imported_folders.txt").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return []


def mark_handled(source):
    record = app.MEMORY_FILE.parent / "imported_folders.txt"
    record.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(record, "a", encoding="utf-8") as f:
        f.write(f"{source}\n")


def has_content(path):
    return any(path.iterdir()) if path.is_dir() else path.exists()


def migrate(source, explicit=False):
    """Copy memory and workspace made by older versions. Never moves or deletes.

    explicit is True for --migrate-from, which may import next to newer data.
    Returns False if the folder holds nothing to import.
    """
    source = Path(source).expanduser().resolve()
    found = []
    for old, new in ((source / "hermione_memory.json", app.MEMORY_FILE),
                     (source / "hermione_workspace", app.WORKSPACE)):
        if old.is_symlink():
            # Following it could copy private files into the sandbox.
            print(f"Not copying {old}: it is a link to {os.path.realpath(old)}.")
        elif (old.is_file() or old.is_dir()) and old.resolve() != new.resolve():
            found.append((old, new))
    if not found:
        return False
    if not explicit and str(source) in handled_folders():
        return True

    # cmd.exe does not understand the single quotes a Unix shell expects.
    quoted = (subprocess.list2cmdline([str(source)]) if os.name == "nt"
              else shlex.quote(str(source)))
    later = f"hermione --migrate-from {quoted}"
    plan = []  # (old, destination, where the current file is backed up)
    for old, new in found:
        if not has_content(new):
            plan.append((old, new, None))
        elif not explicit:
            print(f"Older data in {old} was not imported because newer data exists. To import it: {later}")
        elif old.is_dir():
            plan.append((old, free_name(new / "imported", "old"), None))
        else:
            plan.append((old, new, free_name(new, "before-import")))
    if not plan:
        mark_handled(source)
        return True
    if not interactive():
        print(f"Older Hermione data found in {source}. To import it: {later}")
        return True

    print(f"\nHermione data from an older version was found in {source}:")
    for old, new, backup in plan:
        print(f"  {old.name} -> {new}")
        if backup:
            print(f"    replaces your current memory, which is kept as {backup.name}")
    print("The originals stay where they are. Say yes only if these files are yours:\n"
          "saved notes and history are sent to the model.")
    if not ask_yes("Copy them?"):
        print(f"Not copied. To import later: {later}")
        mark_handled(source)
        return True
    complete = True
    for old, new, backup in plan:
        try:
            if backup:
                shutil.copy2(new, backup)
            copy_complete(old, new)
            print(f"Copied {old.name}.")
        except (OSError, shutil.Error):
            complete = False
            print(f"Could not copy {old}. Nothing partial was kept and the original is unchanged.")
    if complete:
        mark_handled(source)
    return True


def confirm_dotenv(key, origin):
    """A .env in the current folder may not be the user's: ask before trusting it."""
    if not interactive():
        print(f"Not using the key in {origin} without your approval. "
              "Run hermione in a terminal once, or set GROQ_API_KEY.", file=sys.stderr)
        return None
    print(f"\nAn API key was found in {origin}\n"
          "Your messages, saved notes and history would be sent to that key's Groq account.")
    if not ask_yes("Is this your key? Use it and save it"):
        return None
    try:
        config.save_api_key(key)
    except OSError as e:
        print(f"Could not save the key: {e.strerror}")
    return key


def installed_version(package):
    try:
        from importlib.metadata import version

        return version(package)
    except Exception:
        return None


def doctor():
    """Print what Hermione found. Never prints the key."""
    system = platform.system()
    support = "primary platform" if system == "Linux" else "experimental on this platform"
    healthy = sys.version_info >= (3, 9)
    print(f"Hermione {__version__}")
    print(f"Python      {platform.python_version()}")
    print(f"System      {system} ({support})")
    for package in ("groq", "psutil"):
        found = installed_version(package)
        healthy = healthy and (bool(found) or package != "groq")
        print(f"{package:<11} {found or 'MISSING (pip install ' + package + ')'}")
    try:
        key, origin = config.find_api_key()
        print(f"API key     {'found in ' + origin if key else 'NOT SET (run: hermione --configure)'}")
        healthy = healthy and bool(key)
    except config.ConfigError as e:
        print(f"API key     ERROR: {e}")
        healthy = False
    print(f"Config      {config.config_file()}")
    print(f"Memory      {app.MEMORY_FILE}")
    print(f"Workspace   {app.WORKSPACE}")
    print(f"Engine      {engine.find_engine() or 'not found (process list and commands are off)'}")
    print(f"File writes {'available' if app.SAFE_WRITES else 'DISABLED (no safe method on this system)'}")
    return 0 if healthy else 1


def parse(argv):
    parser = argparse.ArgumentParser(
        prog="hermione", description="Hermione AI, an intelligent terminal co-pilot.",
        epilog="Inside Hermione: /help lists commands, Ctrl+C cancels a reply, 'exit', Ctrl+D (Ctrl+Z then Enter on Windows) quits.")
    parser.add_argument("--version", action="version", version=f"Hermione {__version__}")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--configure", action="store_true", help="set or replace the Groq API key")
    group.add_argument("--doctor", action="store_true", help="check the installation and show file locations")
    group.add_argument("--migrate-from", metavar="FOLDER", help="copy memory and workspace from an old project folder")
    return parser.parse_args(argv)


def start(options):
    if options.doctor:
        return doctor()
    if options.migrate_from:
        if not migrate(options.migrate_from, explicit=True):
            print("No older Hermione data found there.")
        return 0
    if installed_version("groq") is None:
        try:
            import groq  # noqa: F401  (source checkouts may have no metadata)
        except ImportError:
            print("Missing dependency: groq. Install it with: pip install groq", file=sys.stderr)
            return 1
    if options.configure:
        if not interactive():
            print("--configure needs a terminal. You can set GROQ_API_KEY instead.", file=sys.stderr)
            return 2
        if os.environ.get("GROQ_API_KEY"):
            print("Note: the GROQ_API_KEY environment variable overrides a saved key.")
        return 0 if setup() else 1

    try:
        key, origin = config.find_api_key()
    except config.ConfigError as e:
        print(f"Configuration problem: {e}\nRun hermione --configure to replace it.", file=sys.stderr)
        return 2
    if key and Path(origin).name == ".env":
        key = confirm_dotenv(key, origin)
        if not key and not interactive():
            return 2
    if not key:
        if not interactive():
            print(f"No Groq API key. Set GROQ_API_KEY or run hermione --configure ({KEY_PAGE}).",
                  file=sys.stderr)
            return 2
        key = setup()
        if not key:
            return 2
    try:
        migrate(Path.cwd())
    except OSError as e:  # for example, the current folder was deleted
        print(f"Skipped looking for older data here: {e.strerror}")
    try:
        app.connect(key)
    except ImportError:
        print("The groq package could not be loaded. Reinstall Hermione.", file=sys.stderr)
        return 1
    app.main()
    return 0


def run(argv=None):
    setup_console()
    options = parse(argv)
    try:
        return start(options)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130
    except OSError as e:
        print(f"Hermione could not access a file: {e}", file=sys.stderr)
        return 1
