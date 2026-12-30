//! The compiled-in allowlist and every limit on what a request may ask for.
//! Nothing here can be changed by a request, the environment or a file.

use std::path::{Path, PathBuf};

use crate::protocol::ErrorCode;

const UNIX_COMMANDS: &[&[&str]] = &[
    &["uname", "-a"],
    &["whoami"],
    &["uptime"],
    &["df", "-h"],
    &["hostname"],
];
const WINDOWS_COMMANDS: &[&[&str]] = &[&["whoami"], &["hostname"]];
const UNIX_FOLDERS: [&str; 2] = ["/usr/bin", "/bin"];
// Fixed, not read from %SystemRoot%: a Windows installed elsewhere gets
// `command_unavailable`.
pub const WINDOWS_ROOT: &str = r"C:\Windows";

pub const TIMEOUT_MS: Limit = Limit {
    min: 100,
    max: 10_000,
    default: 5_000,
};
pub const OUTPUT_BYTES: Limit = Limit {
    min: 1,
    max: 65_536,
    default: 16_384,
};
pub const PROCESS_COUNT: Limit = Limit {
    min: 1,
    max: 50,
    default: 10,
};
const NAME_CHARS: usize = 128;
const FILTER_CHARS: usize = 64;

pub struct Limit {
    min: u64,
    max: u64,
    pub default: u64,
}

impl Limit {
    /// Out-of-range values are rejected, not clamped.
    pub fn check(&self, value: u64) -> Result<u64, ErrorCode> {
        (self.min..=self.max)
            .contains(&value)
            .then_some(value)
            .ok_or(ErrorCode::InvalidParams)
    }
}

pub fn allowed_commands() -> &'static [&'static [&'static str]] {
    if cfg!(windows) {
        WINDOWS_COMMANDS
    } else {
        UNIX_COMMANDS
    }
}

/// Returns the allowlist's own copy of the entry, so that nothing from the
/// request is ever passed to the operating system.
pub fn check_argv(argv: &[String]) -> Result<&'static [&'static str], ErrorCode> {
    allowed_commands()
        .iter()
        .copied()
        .find(|entry| argv.iter().map(String::as_str).eq(entry.iter().copied()))
        .ok_or(ErrorCode::CommandNotAllowed)
}

/// Looks only in the fixed system folders, never in `PATH` or the current one.
pub fn program_path(name: &str) -> Result<PathBuf, ErrorCode> {
    let found = if cfg!(windows) {
        let path = Path::new(WINDOWS_ROOT)
            .join("System32")
            .join(format!("{name}.exe"));
        path.is_file().then_some(path)
    } else {
        UNIX_FOLDERS
            .iter()
            .map(|f| Path::new(f).join(name))
            .find(|p| p.is_file())
    };
    found.ok_or(ErrorCode::CommandUnavailable)
}

pub fn check_filter(filter: Option<String>) -> Result<Option<String>, ErrorCode> {
    match filter {
        Some(f) if !(1..=FILTER_CHARS).contains(&f.chars().count()) => {
            Err(ErrorCode::InvalidParams)
        }
        other => Ok(other),
    }
}

/// Process names are written by others: bound them and drop control characters.
pub fn clean_name(name: &str) -> String {
    name.chars()
        .take(NAME_CHARS)
        .map(|c| if c.is_control() { '\u{FFFD}' } else { c })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn argv(parts: &[&str]) -> Vec<String> {
        parts.iter().map(|p| p.to_string()).collect()
    }

    #[test]
    fn every_allowlist_entry_matches_itself() {
        for entry in allowed_commands() {
            assert_eq!(check_argv(&argv(entry)), Ok(*entry));
        }
    }

    #[test]
    fn rejects_anything_that_is_not_an_exact_entry() {
        let attempts: &[&[&str]] = &[
            &[],
            &[""],
            &["sh", "-c", "id"],
            &["cmd", "/c", "dir"],
            &["git", "status"],
            &["whoami", "--help"],
            &["whoami; id"],
            &["whoami "],
            &["whoami\0"],
            &["WHOAMI"],
            &["/usr/bin/whoami"],
            &["./whoami"],
            &["uname"],
            &["uname", "-a", "-r"],
            &["uname -a"],
            &["df", "-h", "/"],
        ];
        for attempt in attempts {
            assert_eq!(
                check_argv(&argv(attempt)),
                Err(ErrorCode::CommandNotAllowed),
                "{attempt:?}"
            );
        }
    }

    #[test]
    fn limits_reject_out_of_range_values() {
        for (limit, low, high) in [
            (&TIMEOUT_MS, 99, 10_001),
            (&OUTPUT_BYTES, 0, 65_537),
            (&PROCESS_COUNT, 0, 51),
        ] {
            assert!(limit.check(low).is_err() && limit.check(high).is_err());
            assert!(limit.check(low + 1).is_ok() && limit.check(high - 1).is_ok());
            assert!(limit.check(limit.default).is_ok());
        }
    }

    #[test]
    fn filters_and_names_are_bounded() {
        assert!(check_filter(Some(String::new())).is_err());
        assert!(check_filter(Some("é".repeat(FILTER_CHARS + 1))).is_err());
        assert!(check_filter(Some("é".repeat(FILTER_CHARS))).is_ok());
        assert_eq!(clean_name("a\x1b[2J\nb"), "a\u{FFFD}[2J\u{FFFD}b");
        assert_eq!(clean_name(&"x".repeat(500)).len(), NAME_CHARS);
    }
}
