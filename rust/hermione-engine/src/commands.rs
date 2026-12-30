//! Action router and the controlled `run_command`.

use std::io::{self, Read};
use std::path::Path;
use std::process::{Command, Stdio};
use std::sync::mpsc::{self, Receiver};
use std::thread;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

use crate::protocol::{self, ErrorCode, Request, Response, ACTIONS, VERSION};
use crate::{process, security, system};

pub fn handle(line: &[u8]) -> Response {
    match protocol::parse(line) {
        Ok(request) => match route(&request) {
            Ok(data) => Response::success(request.id, data),
            Err(code) => Response::failure(Some(request.id), code),
        },
        Err((id, code)) => Response::failure(id, code),
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct NoParams {}

fn route(request: &Request) -> Result<Value, ErrorCode> {
    match request.action {
        "ping" => request.params::<NoParams>().map(|_| ping()),
        "system_info" => {
            request.params::<NoParams>()?;
            system::system_info()
        }
        "list_processes" => process::list_processes(request.params()?),
        "run_command" => run_command(request.params()?),
        _ => Err(ErrorCode::UnknownAction),
    }
}

fn ping() -> Value {
    json!({
        "engine_version": env!("CARGO_PKG_VERSION"),
        "platform": {"os": std::env::consts::OS, "arch": std::env::consts::ARCH},
        "protocol_versions": [VERSION],
        "capabilities": ACTIONS,
        "allowed_commands": security::allowed_commands(),
    })
}

fn default_timeout() -> u64 {
    security::TIMEOUT_MS.default
}

fn default_output() -> u64 {
    security::OUTPUT_BYTES.default
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RunParams {
    argv: Vec<String>,
    #[serde(default = "default_timeout")]
    timeout_ms: u64,
    #[serde(default = "default_output")]
    max_output_bytes: u64,
}

fn run_command(params: RunParams) -> Result<Value, ErrorCode> {
    let timeout = Duration::from_millis(security::TIMEOUT_MS.check(params.timeout_ms)?);
    let cap = security::OUTPUT_BYTES.check(params.max_output_bytes)? as usize;
    let entry = security::check_argv(&params.argv)?;
    let (name, args) = entry.split_first().ok_or(ErrorCode::CommandNotAllowed)?;
    let output = run(&security::program_path(name)?, args, timeout, cap)?;
    serde_json::to_value(output).map_err(|_| ErrorCode::Internal)
}

#[derive(Serialize)]
struct Output {
    exit_code: Option<i32>,
    stdout: String,
    stderr: String,
    stdout_truncated: bool,
    stderr_truncated: bool,
    duration_ms: u64,
}

/// Keeps the first `cap` bytes and reads the rest away, so the child never
/// blocks on a full pipe.
fn read_capped(mut source: impl Read, cap: usize) -> (Vec<u8>, bool) {
    let (mut kept, mut truncated) = (Vec::new(), false);
    let mut chunk = [0u8; 8192];
    loop {
        match source.read(&mut chunk) {
            Ok(0) => break,
            Ok(n) => {
                let take = n.min(cap - kept.len());
                kept.extend_from_slice(chunk.get(..take).unwrap_or_default());
                truncated |= take < n;
            }
            Err(e) if e.kind() == io::ErrorKind::Interrupted => {}
            Err(_) => break,
        }
    }
    (kept, truncated)
}

fn drain(source: Option<impl Read + Send + 'static>, cap: usize) -> Receiver<(Vec<u8>, bool)> {
    let (sender, receiver) = mpsc::channel();
    if let Some(source) = source {
        // The receiver may have given up already; then there is nobody to tell.
        thread::spawn(move || drop(sender.send(read_capped(source, cap))));
    }
    receiver
}

/// Text cut to `cap` bytes again, because replacement characters can grow it.
fn text(bytes: &[u8], cap: usize) -> (String, bool) {
    let mut text = String::from_utf8_lossy(bytes).into_owned();
    let mut end = text.len().min(cap);
    while !text.is_char_boundary(end) {
        end -= 1;
    }
    let cut = end < text.len();
    text.truncate(end);
    (text, cut)
}

/// Runs a program the caller has already approved. No shell is involved.
fn run(program: &Path, args: &[&str], timeout: Duration, cap: usize) -> Result<Output, ErrorCode> {
    let mut command = Command::new(program);
    command
        .args(args)
        .env_clear()
        .env("LANG", "C")
        .env("LC_ALL", "C");
    if cfg!(windows) {
        command
            .env("SystemRoot", security::WINDOWS_ROOT)
            .current_dir(security::WINDOWS_ROOT);
    } else {
        command.current_dir("/");
    }
    command
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    let started = Instant::now();
    let mut child = command.spawn().map_err(|_| ErrorCode::SpawnFailed)?;
    let stdout = drain(child.stdout.take(), cap);
    let stderr = drain(child.stderr.take(), cap);
    let status = loop {
        let waited = child.try_wait();
        if let Ok(Some(status)) = waited {
            break status;
        }
        if waited.is_err() || started.elapsed() >= timeout {
            // Reap it; if it has just exited, kill fails harmlessly.
            let _ = child.kill();
            let _ = child.wait();
            return Err(if waited.is_err() {
                ErrorCode::Internal
            } else {
                ErrorCode::Timeout
            });
        }
        thread::sleep(Duration::from_millis(10));
    };
    let duration_ms = started.elapsed().as_millis() as u64;
    // Something the child started may still hold a pipe open.
    let collect = |pipe: Receiver<(Vec<u8>, bool)>| {
        let left = timeout.saturating_sub(started.elapsed());
        pipe.recv_timeout(left).map_err(|_| ErrorCode::Timeout)
    };
    let (out, out_cut) = collect(stdout)?;
    let (err, err_cut) = collect(stderr)?;
    let (stdout, out_grew) = text(&out, cap);
    let (stderr, err_grew) = text(&err, cap);
    Ok(Output {
        exit_code: status.code(),
        stdout,
        stderr,
        stdout_truncated: out_cut || out_grew,
        stderr_truncated: err_cut || err_grew,
        duration_ms,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn call(action: &str, params: Value) -> Value {
        let line = json!({"v": 1, "id": "t", "action": action, "params": params}).to_string();
        serde_json::from_slice(&handle(line.as_bytes()).to_line()).unwrap()
    }

    #[test]
    fn ping_and_system_info_answer() {
        assert_eq!(
            call("ping", json!({}))["data"]["capabilities"],
            json!(ACTIONS)
        );
        let info = call("system_info", json!({}));
        assert!(
            info["data"]["memory"]["total_bytes"].as_u64().unwrap() > 0,
            "{info}"
        );
    }

    #[test]
    fn rejects_bad_params_and_commands() {
        for (action, params) in [
            ("ping", json!({"x": 1})),
            ("run_command", json!({})),
            ("run_command", json!({"argv": "whoami"})),
            ("run_command", json!({"argv": ["whoami"], "shell": true})),
            (
                "run_command",
                json!({"argv": ["whoami"], "timeout_ms": 60000}),
            ),
            (
                "run_command",
                json!({"argv": ["whoami"], "timeout_ms": null}),
            ),
            (
                "run_command",
                json!({"argv": ["whoami"], "max_output_bytes": -1}),
            ),
        ] {
            let reply = call(action, params);
            assert_eq!(reply["error"]["code"], "invalid_params", "{reply}");
        }
        let reply = call("run_command", json!({"argv": ["sh", "-c", "id"]}));
        assert_eq!(reply["error"]["code"], "command_not_allowed");
        assert_eq!(reply["data"], Value::Null);
    }

    #[test]
    fn every_allowed_command_runs_on_this_system() {
        for entry in security::allowed_commands() {
            let reply = call("run_command", json!({"argv": entry}));
            assert_eq!(reply["ok"], true, "{entry:?}: {reply}");
        }
    }

    #[test]
    fn output_is_capped() {
        // The test program listing its own tests is a portable source of text.
        let me = std::env::current_exe().unwrap();
        let output = run(&me, &["--list"], Duration::from_secs(10), 10).unwrap();
        assert_eq!((output.stdout.len(), output.stdout_truncated), (10, true));
    }

    #[test]
    fn slow_command_is_killed() {
        let (program, args): (_, &[&str]) = if cfg!(windows) {
            (r"C:\Windows\System32\ping.exe", &["-n", "30", "127.0.0.1"])
        } else {
            ("/bin/sleep", &["30"])
        };
        let started = Instant::now();
        let result = run(Path::new(program), args, Duration::from_millis(200), 100);
        assert_eq!(result.err(), Some(ErrorCode::Timeout));
        assert!(started.elapsed() < Duration::from_secs(5));
    }

    #[test]
    fn invalid_utf8_cannot_exceed_the_cap() {
        let (shown, cut) = text(&[0xff; 10], 10);
        assert!(shown.len() <= 10 && cut);
    }
}
