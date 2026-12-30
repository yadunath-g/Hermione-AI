//! Envelope parsing, response building and error codes.

use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use serde_json::value::RawValue;
use serde_json::Value;

pub const VERSION: u64 = 1;
pub const MAX_REQUEST_BYTES: usize = 65_536;
pub const MAX_RESPONSE_BYTES: usize = 1_048_576;
pub const ACTIONS: [&str; 4] = ["ping", "system_info", "list_processes", "run_command"];

#[derive(Clone, Copy, Debug, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ErrorCode {
    InvalidJson,
    InvalidRequest,
    UnsupportedVersion,
    MessageTooLarge,
    UnknownAction,
    InvalidParams,
    CommandNotAllowed,
    CommandUnavailable,
    Timeout,
    SpawnFailed,
    Internal,
}

impl ErrorCode {
    /// Fixed text, so a response never echoes what was sent.
    fn message(self) -> &'static str {
        match self {
            Self::InvalidJson => "line is not valid UTF-8 JSON",
            Self::InvalidRequest => "request envelope is wrong",
            Self::UnsupportedVersion => "protocol version is not supported",
            Self::MessageTooLarge => "request line is over the size limit",
            Self::UnknownAction => "unknown action",
            Self::InvalidParams => "params are wrong for this action",
            Self::CommandNotAllowed => "command is not on the allowlist",
            Self::CommandUnavailable => "command is not installed at its fixed path",
            Self::Timeout => "command timed out",
            Self::SpawnFailed => "command could not be started",
            Self::Internal => "internal error",
        }
    }
}

#[derive(Debug)]
pub struct Request<'a> {
    pub id: String,
    pub action: &'static str,
    params: &'a str,
}

impl Request<'_> {
    pub fn params<T: DeserializeOwned>(&self) -> Result<T, ErrorCode> {
        serde_json::from_str(self.params).map_err(|_| ErrorCode::InvalidParams)
    }
}

/// Read first, ignoring other fields, so that errors can carry the id.
#[derive(Deserialize)]
struct Probe<'a> {
    #[serde(borrow)]
    id: Option<&'a RawValue>,
    #[serde(borrow)]
    v: Option<&'a RawValue>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Envelope<'a> {
    #[serde(borrow, rename = "v")]
    _v: &'a RawValue, // checked through Probe
    #[serde(borrow, rename = "id")]
    _id: &'a RawValue,
    #[serde(borrow)]
    action: &'a RawValue,
    #[serde(borrow)]
    params: &'a RawValue,
}

fn valid_id(raw: &RawValue) -> Option<String> {
    let id: String = serde_json::from_str(raw.get()).ok()?;
    let allowed = |b: u8| b.is_ascii_alphanumeric() || b"._-".contains(&b);
    ((1..=64).contains(&id.len()) && id.bytes().all(allowed)).then_some(id)
}

/// serde would also fill a struct from an array, so objects are checked here.
fn is_object(json: &str) -> bool {
    json.trim_start().starts_with('{')
}

pub fn parse(line: &[u8]) -> Result<Request<'_>, (Option<String>, ErrorCode)> {
    let bad_json = (None, ErrorCode::InvalidJson);
    let text = std::str::from_utf8(line).map_err(|_| bad_json.clone())?;
    let whole: &RawValue = serde_json::from_str(text).map_err(|_| bad_json)?;
    if !is_object(whole.get()) {
        return Err((None, ErrorCode::InvalidRequest));
    }
    // Fails only on a repeated id or v.
    let probe: Probe = serde_json::from_str(text).map_err(|_| (None, ErrorCode::InvalidRequest))?;
    let id = probe.id.and_then(valid_id);
    let fail = |code| (id.clone(), code);

    let version = probe
        .v
        .and_then(|v| serde_json::from_str::<Value>(v.get()).ok());
    match version {
        Some(v) if v.as_u64() == Some(VERSION) => {}
        Some(v) if v.is_u64() || v.is_i64() => return Err(fail(ErrorCode::UnsupportedVersion)),
        _ => return Err(fail(ErrorCode::InvalidRequest)),
    }
    let envelope: Envelope =
        serde_json::from_str(text).map_err(|_| fail(ErrorCode::InvalidRequest))?;
    let name: String =
        serde_json::from_str(envelope.action.get()).map_err(|_| fail(ErrorCode::InvalidRequest))?;
    if !is_object(envelope.params.get()) {
        return Err(fail(ErrorCode::InvalidRequest));
    }
    let id = id.clone().ok_or((None, ErrorCode::InvalidRequest))?;
    match ACTIONS.into_iter().find(|a| *a == name) {
        Some(action) => Ok(Request {
            id,
            action,
            params: envelope.params.get(),
        }),
        None => Err((Some(id), ErrorCode::UnknownAction)),
    }
}

#[derive(Debug, Serialize)]
pub struct ErrorBody {
    pub code: ErrorCode,
    message: &'static str,
}

#[derive(Debug, Serialize)]
pub struct Response {
    v: u64,
    pub id: Option<String>,
    ok: bool,
    pub data: Option<Value>,
    pub error: Option<ErrorBody>,
}

impl Response {
    pub fn success(id: String, data: Value) -> Self {
        Self {
            v: VERSION,
            id: Some(id),
            ok: true,
            data: Some(data),
            error: None,
        }
    }

    pub fn failure(id: Option<String>, code: ErrorCode) -> Self {
        let error = Some(ErrorBody {
            code,
            message: code.message(),
        });
        Self {
            v: VERSION,
            id,
            ok: false,
            data: None,
            error,
        }
    }

    /// The response as one line, replaced by `internal` if it is over the cap.
    pub fn to_line(&self) -> Vec<u8> {
        let mut line = match serde_json::to_vec(self) {
            Ok(line) if line.len() <= MAX_RESPONSE_BYTES => line,
            _ => serde_json::to_vec(&Self::failure(self.id.clone(), ErrorCode::Internal))
                .unwrap_or_default(),
        };
        line.push(b'\n');
        line
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn code(line: &str) -> ErrorCode {
        parse(line.as_bytes()).unwrap_err().1
    }

    #[test]
    fn accepts_a_valid_request() {
        let request = parse(br#"{"v":1,"id":"req-1","action":"ping","params":{}}"#).unwrap();
        assert_eq!((request.id.as_str(), request.action), ("req-1", "ping"));
    }

    #[test]
    fn rejects_broken_json() {
        for line in ["{", "nope", r#"{"v":1} {}"#, "{\"v\":NaN}"] {
            assert_eq!(code(line), ErrorCode::InvalidJson, "{line}");
        }
        assert_eq!(parse(b"\xff\xfe").unwrap_err().1, ErrorCode::InvalidJson);
        let deep = "[".repeat(MAX_REQUEST_BYTES);
        assert_eq!(code(&deep), ErrorCode::InvalidJson);
    }

    #[test]
    fn rejects_wrong_envelopes() {
        for line in [
            "[]",
            r#"[1,"a","ping",{}]"#,
            r#"{"v":1,"id":"a","action":"ping"}"#,
            r#"{"v":1,"id":"a","action":"ping","params":[]}"#,
            r#"{"v":1,"id":"a","action":"ping","params":null}"#,
            r#"{"v":1,"id":"a","action":"ping","params":{},"approved":true}"#,
            r#"{"v":1,"id":"a","action":"ping","action":"run_command","params":{}}"#,
            r#"{"v":1,"id":"a","id":"b","action":"ping","params":{}}"#,
            r#"{"v":"1","id":"a","action":"ping","params":{}}"#,
            r#"{"v":1.0,"id":"a","action":"ping","params":{}}"#,
            r#"{"v":1,"id":"","action":"ping","params":{}}"#,
            r#"{"v":1,"id":"a b","action":"ping","params":{}}"#,
            r#"{"v":1,"id":7,"action":"ping","params":{}}"#,
        ] {
            assert_eq!(code(line), ErrorCode::InvalidRequest, "{line}");
        }
    }

    #[test]
    fn version_and_action_errors_keep_the_id() {
        let newer = br#"{"v":2,"id":"a","action":"ping","params":{},"extra":1}"#;
        assert_eq!(
            parse(newer).unwrap_err(),
            (Some("a".into()), ErrorCode::UnsupportedVersion)
        );
        let unknown = br#"{"v":1,"id":"a","action":"shell","params":{}}"#;
        assert_eq!(
            parse(unknown).unwrap_err(),
            (Some("a".into()), ErrorCode::UnknownAction)
        );
    }

    #[test]
    fn oversized_response_becomes_internal() {
        let huge = Value::String("x".repeat(MAX_RESPONSE_BYTES));
        let line = Response::success("a".into(), huge).to_line();
        let reply: Value = serde_json::from_slice(&line).unwrap();
        assert_eq!(
            (&reply["id"], &reply["error"]["code"]),
            (&"a".into(), &"internal".into())
        );
    }
}
