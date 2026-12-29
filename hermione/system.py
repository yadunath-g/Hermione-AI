"""What differs between operating systems: the console and launching apps."""
import os
import shutil
import subprocess
import sys

if sys.platform.startswith("win"):
    PLATFORM = "windows"
elif sys.platform == "darwin":
    PLATFORM = "macos"
else:
    PLATFORM = "linux"


def setup_console():
    """Stop unusual characters or colour codes from breaking the display."""
    for stream in (sys.stdout, sys.stderr):
        # A redirected Windows stream often cannot encode box or emoji
        # characters. Showing them as \uXXXX neither crashes nor hides them.
        try:
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, OSError, ValueError):
            pass
    if PLATFORM == "windows":
        enable_windows_colors()


def enable_windows_colors():
    """Ask the Windows console to interpret ANSI codes."""
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.GetStdHandle.restype = ctypes.c_void_p
        for number in (-11, -12):  # stdout, stderr
            handle = ctypes.c_void_p(kernel32.GetStdHandle(number))
            mode = ctypes.c_ulong()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except (AttributeError, OSError):
        pass


# The names the model may ask for are the same everywhere; only these fixed
# entries are ever started, and nothing from a reply becomes part of a command.
LINUX_APPS = {
    "vscode": "code",
    "sublime": "subl",
    "chrome": "google-chrome",
    "firefox": "firefox",
    "spotify": "spotify",
    "terminal": "gnome-terminal",
    "files": "nautilus",
}
MAC_APPS = {
    "vscode": "Visual Studio Code",
    "sublime": "Sublime Text",
    "chrome": "Google Chrome",
    "firefox": "Firefox",
    "spotify": "Spotify",
    "terminal": "Terminal",
    "files": "Finder",
}
# name: (program names to find on PATH, usual install locations)
WINDOWS_APPS = {
    "vscode": (("code",), (r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
                           r"%ProgramFiles%\Microsoft VS Code\Code.exe")),
    "sublime": (("subl",), (r"%ProgramFiles%\Sublime Text\sublime_text.exe",)),
    "chrome": (("chrome",), (r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
                             r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
                             r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe")),
    "firefox": (("firefox",), (r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
                               r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe")),
    "spotify": (("spotify",), (r"%APPDATA%\Spotify\Spotify.exe",)),
    "terminal": (("wt",), (r"%SystemRoot%\System32\cmd.exe",)),
    "files": ((), (r"%SystemRoot%\explorer.exe",)),
}


def expand(template):
    """Fill in %NAME% parts; None if one is unset or the result is not absolute."""
    parts = template.split("%")
    for i in range(1, len(parts), 2):
        value = os.environ.get(parts[i])
        if not value:
            return None
        parts[i] = value
    path = "".join(parts).replace("\\", os.sep)
    return path if os.path.isabs(path) else None


def find_on_windows_path(name):
    """Like shutil.which, but never from the current folder. Windows would
    otherwise run a code.cmd planted in whatever project Hermione started in."""
    here = os.path.normcase(os.path.realpath(os.getcwd()))
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        folder = folder.strip('"')
        if not os.path.isabs(folder) or os.path.normcase(os.path.realpath(folder)) == here:
            continue
        for extension in (".exe", ".cmd"):
            path = os.path.join(folder, name + extension)
            if os.path.isfile(path):
                return path
    return None


def find_windows_app(key):
    names, locations = WINDOWS_APPS[key]
    for name in names:
        found = find_on_windows_path(name)
        if found:
            return found
    for template in locations:
        path = expand(template)
        if path and os.path.isfile(path):
            return path
    return None


def launch_app(key):
    """Start the app listed under key, or raise if it cannot be started."""
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if PLATFORM == "macos":
        # "open" exits with an error when the app is not installed.
        if subprocess.run(["/usr/bin/open", "-a", MAC_APPS[key]], timeout=30, **quiet).returncode:
            raise FileNotFoundError(f"{MAC_APPS[key]} could not be opened; is it installed?")
    elif PLATFORM == "windows":
        program = find_windows_app(key)
        if not program:
            raise FileNotFoundError(f"{key} not found on this system")
        if os.path.basename(program).lower() == "cmd.exe":
            # It needs its own window; redirected output would leave it blank.
            subprocess.Popen([program], creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        else:
            subprocess.Popen([program], **quiet)
    else:
        program = shutil.which(LINUX_APPS[key])
        if not program:
            raise FileNotFoundError(f"{LINUX_APPS[key]} not found on this system")
        subprocess.Popen([program], **quiet)
