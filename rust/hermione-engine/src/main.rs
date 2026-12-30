//! hermione-engine: one JSON request per stdin line, one response per stdout line.
//! The contract is docs/PROTOCOL.md.
#![cfg_attr(test, allow(clippy::unwrap_used, clippy::indexing_slicing))]

mod commands;
mod process;
mod protocol;
mod security;
mod system;

use std::io::{self, BufRead, Write};
use std::sync::mpsc::{self, RecvTimeoutError, Sender};
use std::thread;
use std::time::Duration;

use protocol::{ErrorCode, Response, MAX_REQUEST_BYTES};

const REQUEST_DEADLINE: Duration = Duration::from_secs(15);

#[derive(Debug, PartialEq)]
enum Line {
    Eof,
    TooLong,
    Data(Vec<u8>),
}

/// Reads one line without ever holding more than the cap (plus a `\r`).
/// `started` is called when the first byte of the line arrives.
fn read_line(input: &mut impl BufRead, started: &mut dyn FnMut()) -> io::Result<Line> {
    let mut line = Vec::new();
    let (mut seen, mut too_long) = (false, false);
    loop {
        let buffer = match input.fill_buf() {
            Ok(buffer) => buffer,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(e) => return Err(e),
        };
        if buffer.is_empty() {
            return Ok(Line::Eof); // an unfinished line is discarded
        }
        if !seen {
            seen = true;
            started();
        }
        let newline = buffer.iter().position(|&b| b == b'\n');
        let part = buffer
            .get(..newline.unwrap_or(buffer.len()))
            .unwrap_or(buffer);
        too_long = too_long || line.len() + part.len() > MAX_REQUEST_BYTES + 1;
        if !too_long {
            line.extend_from_slice(part);
        }
        let used = part.len() + usize::from(newline.is_some());
        input.consume(used);
        if newline.is_some() {
            if line.last() == Some(&b'\r') {
                line.pop();
            }
            let too_long = too_long || line.len() > MAX_REQUEST_BYTES;
            return Ok(if too_long {
                Line::TooLong
            } else {
                Line::Data(line)
            });
        }
    }
}

/// Send `true` to start the clock and `false` to stop it. `expired` runs if a
/// started clock is not stopped within `limit`.
fn watchdog(limit: Duration, expired: impl FnOnce() + Send + 'static) -> Sender<bool> {
    let (sender, receiver) = mpsc::channel();
    thread::spawn(move || {
        while let Ok(armed) = receiver.recv() {
            if armed && receiver.recv_timeout(limit) == Err(RecvTimeoutError::Timeout) {
                return expired();
            }
        }
    });
    sender
}

fn serve(mut input: impl BufRead, mut output: impl Write, clock: &Sender<bool>) -> io::Result<()> {
    loop {
        // A send fails only if the watchdog has fired, and then we are exiting.
        let line = read_line(&mut input, &mut || {
            let _ = clock.send(true);
        })?;
        let response = match line {
            Line::Eof => return Ok(()),
            Line::TooLong => Some(Response::failure(None, ErrorCode::MessageTooLarge)),
            Line::Data(data) if data.iter().all(u8::is_ascii_whitespace) => None,
            Line::Data(data) => Some(commands::handle(&data)),
        };
        if let Some(response) = response {
            output.write_all(&response.to_line())?;
            output.flush()?;
        }
        let _ = clock.send(false);
    }
}

fn main() {
    let clock = watchdog(REQUEST_DEADLINE, || std::process::exit(2));
    if serve(io::stdin().lock(), io::stdout().lock(), &clock).is_err() {
        std::process::exit(1); // the pipe to Python broke
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::BufReader;

    fn run(input: &[u8]) -> Vec<serde_json::Value> {
        let mut output = Vec::new();
        let (clock, _keep) = mpsc::channel();
        serve(BufReader::with_capacity(7, input), &mut output, &clock).unwrap();
        String::from_utf8(output)
            .unwrap()
            .lines()
            .map(|l| serde_json::from_str(l).unwrap())
            .collect()
    }

    #[test]
    fn framing_blank_crlf_and_unfinished_lines() {
        let ping = r#"{"v":1,"id":"a","action":"ping","params":{}}"#;
        let replies = run(format!("\n  \r\n{ping}\r\n{ping}").as_bytes());
        assert_eq!(replies.len(), 1);
        assert_eq!(replies[0]["ok"], true);
    }

    #[test]
    fn oversized_line_is_refused_and_the_next_one_still_works() {
        let mut input = vec![b'x'; MAX_REQUEST_BYTES * 2];
        input.extend_from_slice(b"\nnot json\n");
        let replies = run(&input);
        assert_eq!(replies[0]["error"]["code"], "message_too_large");
        assert_eq!(replies[1]["error"]["code"], "invalid_json");
    }

    #[test]
    fn line_cap_is_exact() {
        for (size, fits) in [(MAX_REQUEST_BYTES, true), (MAX_REQUEST_BYTES + 1, false)] {
            let mut input = vec![b'x'; size];
            input.extend_from_slice(b"\r\n");
            let line = read_line(&mut input.as_slice(), &mut || ()).unwrap();
            assert_eq!(line != Line::TooLong, fits);
        }
    }

    #[test]
    fn watchdog_fires_only_when_left_armed() {
        let (fired, result) = mpsc::channel();
        let clock = watchdog(Duration::from_millis(100), move || fired.send(()).unwrap());
        clock.send(true).unwrap();
        clock.send(false).unwrap();
        assert!(result.recv_timeout(Duration::from_millis(300)).is_err());
        clock.send(true).unwrap();
        assert!(result.recv_timeout(Duration::from_secs(5)).is_ok());
    }
}
