//! `system_info`.

use serde_json::{json, Value};
use sysinfo::{System, MINIMUM_CPU_UPDATE_INTERVAL};

use crate::protocol::ErrorCode;

pub fn system_info() -> Result<Value, ErrorCode> {
    let mut system = System::new().map_err(|_| ErrorCode::Internal)?;
    // CPU usage is the difference between two samples.
    system.refresh_cpu_usage();
    std::thread::sleep(MINIMUM_CPU_UPDATE_INTERVAL);
    system.refresh_cpu_usage();
    system.refresh_memory();
    let usage = f64::from(system.global_cpu_usage());
    Ok(json!({
        "os": {
            "name": System::name().ok(),
            "version": System::os_version().ok(),
            "arch": std::env::consts::ARCH,
        },
        "cpu": {
            "logical_cores": system.cpus().len(),
            "usage_percent": (usage.clamp(0.0, 100.0) * 10.0).round() / 10.0,
        },
        "memory": {"total_bytes": system.total_memory(), "used_bytes": system.used_memory()},
        "uptime_seconds": System::uptime().map_err(|_| ErrorCode::Internal)?,
    }))
}
