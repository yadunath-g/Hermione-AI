# Hermione — AI-Powered Linux Terminal Assistant

A lightweight command-line AI assistant built in Python, powered by `openai/gpt-oss-120b` via the Groq API, featuring local JSON context persistence, autonomous workspace actions, and sentiment-mapped 24-bit ANSI terminal formatting.

## Demo



https://github.com/user-attachments/assets/35b4ad4a-09a4-493e-b571-a4f40d7729cf



## Motivation

Switching from a Linux terminal workflow to a browser tab just to run a quick query breaks focus. I built **Hermione** to explore how fast and expressive a pure terminal-native assistant could feel—combining low-latency LLM inference via Groq, transparent local JSON memory, autonomous workspace actions, and sentiment-mapped 24-bit ANSI colors without heavy frontend overhead.

## Current Features
- **LLM Inference:** Fast conversational responses using `openai/gpt-oss-120b` (configurable via `HERMIONE_MODEL`) through the Groq Cloud API.
- **Autonomous `/agent` Mode:** Multi-step task execution inside a sandboxed workspace (a per-user folder) with `[y/N]` user confirmation prompts for file writes and app launches.
- **Aura Engine (Terminal UI):** Maps response sentiment to 24-bit TrueColor ANSI terminal styling with time-aware session greetings.
- **Persistent Context:** Stores conversation history, preferences, and `/remember` notes locally in a structured JSON file (`hermione_memory.json`).

## Tech Stack
- **Language:** Python 3
- **LLM API:** Groq Cloud API (`openai/gpt-oss-120b`)
- **Storage:** Local JSON (`hermione_memory.json`)

## Context limits
Each request to the model is capped at 20,000 **characters** (set `HERMIONE_CONTEXT_CHARS`, minimum 10,000). This is not a token count: English averages about 4 characters per token, while code and non-Latin scripts use more tokens, so lower the value if you hit rate limits. One tool result is capped at 6,000 characters; omitted text is marked `[[OMITTED ...]]`.

## Quick Start

Needs Python 3.9 or newer and a [Groq API key](https://console.groq.com/keys). Linux is the supported platform.

```bash
git clone https://github.com/yadunath-g/Hermione-AI.git
cd Hermione-AI
python3 -m venv .venv
source .venv/bin/activate
pip install .
hermione
```

The first run asks for your API key. To run `hermione` without activating the environment, install it with [pipx](https://pipx.pypa.io/) instead: `pipx install .`

| Command | Does |
|---|---|
| `hermione` | Start a session |
| `hermione --configure` | Set or replace the API key |
| `hermione --doctor` | Check the installation and show file locations |
| `hermione --migrate-from FOLDER` | Copy data from an older checkout |
| `hermione --version` | Show the version |

`python3 main.py` still works from a checkout with the requirements installed.

## Where your files are (Linux)
| What | Location |
|---|---|
| API key | `~/.config/hermione/config.json` (readable only by you) |
| Memory | `~/.local/share/hermione/hermione_memory.json` |
| Workspace | `~/.local/share/hermione/hermione_workspace/` |

`GROQ_API_KEY` in the environment overrides the saved key. If neither exists, Hermione asks before using a `.env` file in the current folder, then saves that key.

Older versions kept memory and the workspace in the folder you ran them from. Start `hermione` in that folder first and it offers to copy them. If you already have newer data, run `hermione --migrate-from FOLDER`: your current memory is backed up before it is replaced, and old workspace files go into an `imported` subfolder.

## Other platforms
Windows and macOS are **not tested**. File writing is disabled where the system lacks the calls needed to do it safely (including Windows), and `OPEN_APP` knows Linux command names only.

## Running the tests
```bash
python3 -m unittest
```
