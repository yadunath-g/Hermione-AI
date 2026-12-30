//! `list_processes`: names and usage only, never command lines or environments.

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sysinfo::MINIMUM_CPU_UPDATE_INTERVAL;
use sysinfo::{ProcessRefreshKind, ProcessesToUpdate, System, ThreadKind};

use crate::protocol::ErrorCode;
use crate::security;

fn default_limit() -> u64 {
    security::PROCESS_COUNT.default
}

fn default_sort() -> String {
    "cpu".into()
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ListParams {
    #[serde(default = "default_limit")]
    limit: u64,
    #[serde(default = "default_sort")]
    sort_by: String,
    name_filter: Option<String>,
}

#[derive(Serialize)]
struct Entry {
    pid: u32,
    name: String,
    cpu_percent: f32,
    memory_bytes: u64,
}

/// Filters, sorts (largest first, then by pid) and cuts to the limit.
fn select(mut all: Vec<Entry>, by_memory: bool, filter: Option<&str>, limit: usize) -> Value {
    if let Some(filter) = filter.map(str::to_lowercase) {
        all.retain(|p| p.name.to_lowercase().contains(&filter));
    }
    all.sort_by(|a, b| {
        let order = if by_memory {
            b.memory_bytes.cmp(&a.memory_bytes)
        } else {
            b.cpu_percent.total_cmp(&a.cpu_percent)
        };
        order.then(a.pid.cmp(&b.pid))
    });
    let total = all.len();
    all.truncate(limit);
    json!({"processes": all, "total_matched": total})
}

pub fn list_processes(params: ListParams) -> Result<Value, ErrorCode> {
    let limit = security::PROCESS_COUNT.check(params.limit)? as usize;
    let filter = security::check_filter(params.name_filter)?;
    let by_memory = match params.sort_by.as_str() {
        "cpu" => false,
        "memory" => true,
        _ => return Err(ErrorCode::InvalidParams),
    };
    let kind = ProcessRefreshKind::nothing()
        .with_cpu()
        .with_memory()
        .without_tasks();
    let mut system = System::new().map_err(|_| ErrorCode::Internal)?;
    system.refresh_processes_specifics(ProcessesToUpdate::All, true, kind);
    std::thread::sleep(MINIMUM_CPU_UPDATE_INTERVAL);
    system.refresh_processes_specifics(ProcessesToUpdate::All, true, kind);
    let all = system
        .processes()
        .values()
        .filter(|p| !matches!(p.thread_kind(), Some(ThreadKind::Userland)))
        .map(|p| Entry {
            pid: p.pid().as_u32(),
            name: security::clean_name(&p.name().to_string_lossy()),
            cpu_percent: (p.cpu_usage() * 10.0).round() / 10.0,
            memory_bytes: p.memory(),
        })
        .collect();
    Ok(select(all, by_memory, filter.as_deref(), limit))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn entry(pid: u32, name: &str, cpu_percent: f32, memory_bytes: u64) -> Entry {
        Entry {
            pid,
            name: name.into(),
            cpu_percent,
            memory_bytes,
        }
    }

    #[test]
    fn selects_filters_sorts_and_bounds() {
        let all = || {
            vec![
                entry(1, "Firefox", 1.0, 30),
                entry(2, "firefox-bin", 9.0, 10),
                entry(3, "bash", 50.0, 99),
            ]
        };
        let found = select(all(), false, Some("FIRE"), 1);
        assert_eq!(
            (&found["total_matched"], &found["processes"][0]["pid"]),
            (&json!(2), &json!(2))
        );
        assert_eq!(select(all(), true, None, 10)["processes"][0]["pid"], 3);
    }

    #[test]
    fn lists_real_processes_and_rejects_bad_params() {
        let run = |text: &str| list_processes(serde_json::from_str(text).unwrap());
        let found = run(r#"{"limit":3,"sort_by":"memory"}"#).unwrap();
        assert!(
            (1..=3).contains(&found["processes"].as_array().unwrap().len()),
            "{found}"
        );
        for bad in [
            r#"{"limit":0}"#,
            r#"{"sort_by":"pid"}"#,
            r#"{"name_filter":""}"#,
        ] {
            assert_eq!(run(bad), Err(ErrorCode::InvalidParams), "{bad}");
        }
    }
}
