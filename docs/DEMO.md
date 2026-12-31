# Viva demo script

About 7 minutes, on Linux or macOS. Parts 1-3 need no API key and no network, and
do not depend on what a model decides to say. Part 4 is the live run.

## 0. Before you start

From the project folder, with your virtual environment active:

```bash
pip install .
(cd rust/hermione-engine && cargo build --release --locked)
export HERMIONE_ENGINE="$PWD/rust/hermione-engine/target/release/hermione-engine"
hermione --doctor          # the Engine line must show that path
```

Run the remaining commands from the same folder and terminal.

**Say:** "Python is the assistant and asks me for permission. Rust is a small engine
that only does what is on a fixed list. They exchange one line of JSON each way."

## 1. The engine on its own (normal calls)

```bash
echo '{"v":1,"id":"demo-1","action":"ping","params":{}}' | "$HERMIONE_ENGINE"
```

Expect `"ok":true`, the four capabilities and `allowed_commands`.

```bash
echo 'not json' | "$HERMIONE_ENGINE"
```

Expect `"code":"invalid_json"` and `"id":null`.

**Say:** "Every line gets one structured answer. Errors never echo the input."

## 2. LIST_PROCESSES and RUN_COMMAND, through Python

```bash
python3 -c 'from hermione import app; app.show_results(app.execute_actions([{"name":"LIST_PROCESSES","args":["memory",""]}]))'
```

Expect up to 10 processes (a long list is cut on screen). No prompt appears.

**Say:** "This only reads names and usage, never command lines or environments.
The names are written by other programs, so they are treated as untrusted."

```bash
python3 -c 'from hermione import app; app.show_results(app.execute_actions([{"name":"RUN_COMMAND","args":["uname","-a"]}]))'
```

Expect a prompt showing the exact argv, `["uname", "-a"]`. Type `y`: the output
appears with `(exit 0)`. Run it again and type `n`: `RUN_COMMAND: skipped by user`.

**Say:** "Approval covers one call. There is no 'always allow'."

## 3. Safe rejection: `rm -rf /`

Nothing is executed in either step: the request is only text, checked against the list.

```bash
python3 -c 'from hermione import app; app.show_results(app.execute_actions([{"name":"RUN_COMMAND","args":["rm","-rf","/"]}]))'
```

Expect **no approval prompt**, and:
`RUN_COMMAND failed: command is not on the engine's allowlist [command_not_allowed]`

Now skip Python and ask the engine directly:

```bash
echo '{"v":1,"id":"demo-2","action":"run_command","params":{"argv":["rm","-rf","/"]}}' | "$HERMIONE_ENGINE"
```

Expect `"ok":false` with `"code":"command_not_allowed"`.

**Say:** "Two layers. Even if the Python side were wrong, the engine matches the
whole argument list against commands compiled into it, and never uses a shell."

## 4. Live run (needs a Groq key)

Start `hermione`, then type:

```text
/agent list the processes using the most memory, then create a folder called report
```

The folder prompt appears only because process names were read first: the run is
tainted. Then:

```text
/agent run uname -a and tell me what this machine is
```

Approve it. Point out that the output is sent to Groq, as the prompt warns.

The model chooses its actions, so rehearse this part. If it answers without using
them, or the network fails, go back to parts 2 and 3.

## Likely questions

| Question | Short answer |
|---|---|
| Why Rust for the engine? | A separate process with a narrow interface; the crate forbids `unsafe`, and lints deny `unwrap` and `expect` |
| What if the engine hangs or crashes? | Python kills it after 20 s; the action fails and Hermione keeps running |
| What if it is missing? | The two actions are not offered to the model; everything else works |
| Why no `git` on the allowlist? | `git status` can run programs named in a repository's config |
| What is not done? | `SYS_DIAGNOSTICS` still uses `psutil`; the binary is not bundled; contextual emotion upgrades are deferred |
