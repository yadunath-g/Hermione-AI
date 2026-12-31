# Hermione AI — An Intelligent Terminal Co-Pilot

Hermione is a command-line AI assistant written in Python, with an optional Rust engine for process listing and allowlisted commands. It chats with you, remembers notes between sessions, and carries out small tasks in a sandboxed folder, asking before it writes a file or opens anything. It uses `openai/gpt-oss-120b` through the [Groq API](https://console.groq.com/).

**Version 0.1.0rc1** (release candidate, not yet published to PyPI). Linux is the primary platform; Windows and macOS are experimental.

## Demo

https://github.com/user-attachments/assets/35b4ad4a-09a4-493e-b571-a4f40d7729cf

## Why

Switching from a terminal to a browser tab for a quick question breaks focus. Hermione explores how fast and expressive a terminal-native assistant can feel, without a heavy frontend.

## Features

- **Chat** with coloured, time-aware replies.
- **`/agent` mode:** works on a task step by step, sees the result of each action and continues (up to 6 steps).
- **Actions:** create folders; read, list and write files inside its workspace; show CPU, memory and disk use; open a web search, YouTube search or an app from a fixed list.
- **Confirmation:** file writes, app launches and browser searches ask `[y/N]` first and show exactly what will happen.
- **Memory:** history and `/remember` notes are kept in a local JSON file.
- **Engine actions (optional):** list processes, and run a few fixed commands after you approve each one.

## Architecture

```text
you <-> Hermione (Python) <-> Groq API
             |  chat, memory, file actions, every approval
             |  one JSON line on stdin, one on stdout
             v
        hermione-engine (Rust)
             validates the request, enforces the allowlist and limits
```

| Part | Where | Responsible for |
|---|---|---|
| Assistant | `hermione/` | Chat, `/agent`, memory, workspace files, approvals, taint tracking |
| Engine client | `hermione/engine.py` | One engine process per call, killed after 20 seconds |
| Engine | `rust/hermione-engine/` | `ping`, `system_info`, `list_processes`, `run_command` |

The contract is [docs/PROTOCOL.md](docs/PROTOCOL.md). A walkthrough is in [docs/DEMO.md](docs/DEMO.md).

Python asks you, and the engine checks again. The engine cannot prompt anyone, and no field in a request can mark it as approved. Process names and command output are treated as untrusted, like file contents: after reading them, actions that change the workspace ask too.

### Allowed commands

`RUN_COMMAND` accepts only these, matched argument for argument:

| System | Command |
|---|---|
| Linux, macOS | `uname -a`, `whoami`, `uptime`, `df -h`, `hostname` |
| Windows | `whoami`, `hostname` |

No shell is used, extra or reordered arguments are refused, and programs run from fixed system folders, not your `PATH`. The list is compiled into the engine.

## Requirements

- Python 3.10 or newer (3.10 to 3.14 are tested on Linux and Windows, 3.12 on macOS)
- For the engine only: Rust 1.95 or newer, installed with [rustup](https://rustup.rs/)
- A [Groq API key](https://console.groq.com/keys)
- Git, and an internet connection

Dependencies (`groq`, `psutil`) are installed automatically.

## Install on Linux

```bash
git clone https://github.com/yadunath-g/Hermione-AI.git
cd Hermione-AI
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install .
hermione
```

On Debian or Ubuntu, if creating the environment fails, run `sudo apt install python3-venv` first.

## Install on Windows (experimental)

In PowerShell:

```powershell
git clone https://github.com/yadunath-g/Hermione-AI.git
cd Hermione-AI
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install .
hermione
```

If PowerShell refuses to run the activation script, use Command Prompt and run `.venv\Scripts\activate.bat` instead. **Writing files is disabled on Windows**; see [Known limitations](#known-limitations).

## Install on macOS (experimental)

```bash
git clone https://github.com/yadunath-g/Hermione-AI.git
cd Hermione-AI
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install .
hermione
```

### Without activating an environment

With [pipx](https://pipx.pypa.io/) installed, run `pipx install .` in the project folder, then `hermione` works from anywhere.

## Build the engine (optional)

Everything except `LIST_PROCESSES` and `RUN_COMMAND` works without it. From the project folder:

```bash
cd rust/hermione-engine
cargo build --release --locked
cd ../..
```

`pip install .` does **not** include the binary. An installed `hermione` needs `HERMIONE_ENGINE` set to its full path:

```bash
# Linux and macOS
export HERMIONE_ENGINE="$PWD/rust/hermione-engine/target/release/hermione-engine"
```

```powershell
# Windows PowerShell
$env:HERMIONE_ENGINE = "$PWD\rust\hermione-engine\target\release\hermione-engine.exe"
```

Then check with `hermione --doctor`; the `Engine` line shows what was found.

Hermione looks for the engine in `HERMIONE_ENGINE`, then in `bin/` inside its data folder (see [Where your files are](#where-your-files-are)), then in the source checkout's build folder when run from the checkout. It never searches `PATH`. If `HERMIONE_ENGINE` is set but is not the full path of a file, no other place is tried.

## API configuration

The first run asks for your key (typing is hidden), checks it and saves it. To change it later, run `hermione --configure`.

Hermione looks for a key in this order:

1. The `GROQ_API_KEY` environment variable
2. The saved configuration file
3. A `.env` file in the current folder (it asks before using it, then saves the key)

Set `HERMIONE_MODEL` to use a different Groq model.

### Where your files are

| System | API key (`config.json`) | Memory and workspace |
|---|---|---|
| Linux | `~/.config/hermione/` | `~/.local/share/hermione/` |
| Windows | `%APPDATA%\Hermione\` | `%LOCALAPPDATA%\Hermione\` |
| macOS | `~/Library/Application Support/Hermione/` | same folder |

`hermione --doctor` prints the exact paths.

## Usage

| Command | Does |
|---|---|
| `hermione` | Start a session |
| `hermione --configure` | Set or replace the API key |
| `hermione --doctor` | Check the installation and show file locations |
| `hermione --migrate-from FOLDER` | Copy data from an older checkout |
| `hermione --version` | Show the version |

Inside a session:

| Command | Does |
|---|---|
| `/remember <text>` | Save a note (the latest 20 are sent with each request) |
| `/notes` | List saved notes |
| `/agent <task>` | Work step by step on a task |
| `/clear` | Clear conversation history |
| `/help` | List commands |
| `exit` | Save and leave |

Ctrl+C cancels the current reply.

### Example: approving a file write

```text
  WRITE_FILE - WRITES a file on your computer
  Target:
    | /home/you/.local/share/hermione/hermione_workspace/todo.txt
  path (8 chars):
    | todo.txt
  content (34 chars):
    | 1. Finish report
    | 2. Push to GitHub
  ? Allow this WRITE_FILE? [y/N]
```

Anything other than `y` or `yes` refuses.

### Upgrading from a checkout-based version

Older versions kept memory and the workspace in the folder you ran them from. Start `hermione` in that folder and it offers to copy them. If you already have newer data, run `hermione --migrate-from FOLDER`: the current memory is backed up first, and old workspace files go into an `imported` subfolder. Originals are never moved.

## Troubleshooting

| Problem | What to do |
|---|---|
| `hermione` is not found | Activate the environment again, or use `python -m hermione` |
| `pip install .` finds no `pyproject.toml` | You are not in the project folder, or your branch is older than 0.1.0 |
| Groq rejected the API key | Run `hermione --configure`; check `GROQ_API_KEY` is not overriding the saved key |
| Rate limit messages | Wait, or set `HERMIONE_CONTEXT_CHARS` to a lower value (minimum 10000) |
| An app "was not found" | It must be installed in a usual location (on Linux, on your `PATH`) |
| Anything else | Run `hermione --doctor` |

On Linux, `/agent` can open these only if the command exists: `code`, `subl`, `google-chrome`, `firefox`, `spotify`, `gnome-terminal`, `nautilus`.

## Known limitations

- **`SYS_DIAGNOSTICS` still uses `psutil`**, not the engine. The engine's `system_info` is not used by the assistant yet.
- **The engine is not bundled:** `pip install .` installs Python code only.
- **Emotion colouring is keyword matching.** Understanding the context of a reply is deferred.

- **Windows:** Hermione cannot yet write files there, because it has no safe way to stop a link from redirecting the write. Creating folders, reading and listing still work. Ctrl+Z then Enter ends input (not Ctrl+D).
- **Windows and macOS** have had little testing, and none of app launching on real machines.
- **Context size:** each request is capped at 20,000 characters (not tokens). Groq's free tier limits may still be hit. One file or listing result is capped at 6,000 characters.
- A new installation calls you "Yadu". To change it, edit `profile.name` in `hermione_memory.json` while Hermione is closed.
- Only Groq is supported.

## Security notes

- Messages, saved notes, history, any file or folder listing Hermione reads, process lists and command output are **sent to Groq**. Listing processes does not ask first.
- File contents can contain instructions aimed at the model. Actions that write or open things need your approval, but read the confirmation before answering `y`.
- The API key is stored as plain text. On Linux and macOS only your user can read it; on Windows it relies on your user profile's permissions.
- Apps that Hermione opens inherit your environment, including `GROQ_API_KEY` if you set it there.
- Reading, listing and folder creation check that a path is inside the workspace, but another program that swaps in a link at the same moment could defeat that check.

## Development and testing

```bash
pip install "setuptools>=77" wheel
pip install .
python3 -m unittest               # no key or network needed
python3 tests/smoke_install.py    # runs the installed command against a fake server
```

To include the engine, build it first, then require it so its tests cannot be skipped:

```bash
(cd rust/hermione-engine && cargo clippy --locked --all-targets -- -D warnings && cargo test --locked && cargo build --release --locked)
HERMIONE_REQUIRE_ENGINE=1 python3 -m unittest
```

This needs the `clippy` component (`rustup component add clippy`). In PowerShell, set `$env:HERMIONE_REQUIRE_ENGINE = "1"` and then run `python -m unittest`.

Reinstall with `pip install .` after changing code, so the second command tests your changes. Some tests are skipped on systems where they do not apply. GitHub Actions runs the Python tests on Ubuntu and Windows (3.10 to 3.14) and macOS (3.12), and builds and tests the engine on all three.

`python3 main.py` still works from a checkout with the requirements installed.

## License

[MIT](LICENSE)
