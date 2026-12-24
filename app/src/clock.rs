// SPDX-License-Identifier: FSL-1.1-MIT
//! One clock for everything: QueryPerformanceCounter, which Python calls `time.perf_counter_ns()`.

use std::sync::OnceLock;

use windows::Win32::System::Performance::{QueryPerformanceCounter, QueryPerformanceFrequency};

use crate::anim::Time;

pub fn nanos() -> u64 {
    static FREQUENCY: OnceLock<i64> = OnceLock::new();
    let (mut ticks, mut frequency) = (0, 0);
    unsafe {
        // Neither call can fail since Windows XP.
        let _ = QueryPerformanceCounter(&mut ticks);
        let frequency = *FREQUENCY.get_or_init(|| {
            let _ = QueryPerformanceFrequency(&mut frequency);
            frequency.max(1)
        });
        (i128::from(ticks) * 1_000_000_000 / i128::from(frequency)) as u64
    }
}

pub fn now() -> Time {
    nanos() as f64 / 1e9
}
