# hermione-engine protocol, version 1 (proposed)

Python starts `hermione-engine`, writes one JSON request per line to its stdin and
reads one JSON response per line from its stdout.

## Trust model

- The engine trusts nothing in a message: every field is validated.
- **User approval lives in Python.** The engine cannot prompt anyone. Python must
  get approval before it sends an action that needs it. There is deliberately no
  `approved` field: a flag set by the sender proves nothing.
- The engine's own limits (allowlist, caps) are compiled in and cannot be changed
  by a request, an environment setting or a config file.
- Process names and command output are untrusted text, written by others.

## Framing

- UTF-8, one JSON object per line, ended by `\n` (a preceding `\r` is accepted).
- Blank lines are ignored. stdout carries responses only.
- Requests run one at a time, in order. Each non-blank line gets one response.
- EOF on stdin: exit 0. EOF inside an unfinished line: that line is discarded.

## Envelope

Request:

    {"v": 1, "id": "req-1", "action": "ping", "params": {}}

Success and failure:

    {"v":1,"id":"req-1","ok":true,"data":{...},"error":null}
    {"v":1,"id":"req-1","ok":false,"data":null,"error":{"code":"invalid_params","message":"..."}}

| Field    | Rule |
|----------|------|
| `v`      | Integer, must be `1` |
| `id`     | 1-64 characters from `A-Z a-z 0-9 . _ -` |
| `action` | One of the four below |
| `params` | Object, required (`{}` if none) |

All four fields are required. Unknown or duplicate fields are rejected, at the top
level and in `params`. A response `id` is `null` when no valid id could be read.
Error messages are fixed text and never echo the input.

## Limits

| Limit | Value | Enforced by |
|---|---|---|
| Request line | 65,536 bytes, newline excluded | Engine: discards to the next newline, answers `message_too_large` |
| Response line | 1,048,576 bytes | Engine; Python also stops reading past it |
| Command timeout | default 5,000 ms, range 100-10,000 | Engine: kills the child |
| stdout / stderr, each | default 16,384 bytes, range 1-65,536 | Engine: reads and drops the excess, sets a flag |
| One request, first byte read to response flushed | 15 s | Engine watchdog: exits with code 2 |
| Waiting for a response | 20 s | Python: kills the engine |

Idle time between requests is not limited. Out-of-range values are rejected, not clamped.

## Actions

| Action | Python approval | Taints the run |
|---|---|---|
| `ping` | No | No |
| `system_info` | No | No |
| `list_processes` | No | Yes (names are untrusted) |
| `run_command` | **Always** | Yes |

### `ping`
`params`: `{}`. `data`:

    {"engine_version":"0.1.0","platform":{"os":"linux","arch":"x86_64"},
     "protocol_versions":[1],
     "capabilities":["ping","system_info","list_processes","run_command"],
     "allowed_commands":[["uname","-a"],["whoami"]]}

### `system_info`
`params`: `{}`. `data`:

    {"os":{"name":"Ubuntu","version":"24.04","arch":"x86_64"},
     "cpu":{"logical_cores":8,"usage_percent":12.5},
     "memory":{"total_bytes":16777216000,"used_bytes":6442450944},
     "uptime_seconds":86400}

`usage_percent` is 0-100 across all cores, sampled over at least 200 ms.
`os.name` and `os.version` may be `null`.

### `list_processes`

| Param | Type | Default | Rule |
|---|---|---|---|
| `limit` | integer | 10 | 1-50 |
| `sort_by` | string | `"cpu"` | `"cpu"` or `"memory"` |
| `name_filter` | string or null | null | 1-64 characters, case-insensitive substring |

    {"processes":[{"pid":4242,"name":"firefox","cpu_percent":142.0,
                   "memory_bytes":524288000}],
     "total_matched":3}

`cpu_percent` is per core, so it can exceed 100. Threads are not listed. Names are
cut to 128 characters and control characters are replaced. Command lines,
environments, paths and user names are never returned.

### `run_command`

| Param | Type | Default | Rule |
|---|---|---|---|
| `argv` | array of strings | required | Must equal an allowlist entry, element for element |
| `timeout_ms` | integer | 5000 | 100-10,000 |
| `max_output_bytes` | integer | 16384 | 1-65,536 |

Allowlist:

| OS | Entries |
|---|---|
| Linux, macOS | `["uname","-a"]`, `["whoami"]`, `["uptime"]`, `["df","-h"]`, `["hostname"]` |
| Windows | `["whoami"]`, `["hostname"]` |

- No shell is ever involved, and no extra or reordered arguments are accepted.
- `argv[0]` maps to a fixed absolute path (`/usr/bin`, `/bin`, or Windows
  `System32`). `PATH` and the current folder are never searched.
- The child gets no stdin, a minimal environment and a fixed working directory.
- `git` is excluded: even `git status` can run programs named in a repository's config.

    {"exit_code":0,"stdout":"yadu\n","stderr":"",
     "stdout_truncated":false,"stderr_truncated":false,"duration_ms":4}

A non-zero exit is still `ok: true`. `exit_code` is `null` if a signal ended the
process. Output that is not UTF-8 is converted with replacement characters.

## Error codes

| Code | Meaning |
|---|---|
| `invalid_json` | Line is not valid UTF-8 JSON |
| `invalid_request` | Envelope is wrong |
| `unsupported_version` | `v` is an integer other than 1 |
| `message_too_large` | Request line over the cap |
| `unknown_action` | Action not listed above |
| `invalid_params` | Wrong type, range or field in `params` |
| `command_not_allowed` | `argv` is not on the allowlist |
| `command_unavailable` | Allowed, but the program is not at its fixed path |
| `timeout` | Child exceeded `timeout_ms` and was killed |
| `spawn_failed` | The operating system could not start it |
| `internal` | Anything else, including a response over its cap |

## Changing the protocol

Any change to fields, actions or meanings, including new optional ones, needs a new
`v`, because unknown fields are rejected. New allowlist entries do not; callers
read them from `ping`.
