"""Generate synthetic sensor data for a fleet of industrial machines.

Each machine produces hourly readings of temperature, vibration, pressure,
RPM, and power draw. Some machines develop a fault that degrades readings
gradually before a failure. Rows within FAILURE_HORIZON hours of a failure
are labeled `failure_soon = 1`.
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

FAILURE_HORIZON = 24  # hours before failure that count as "at risk"

FAULT_TYPES = {
    # fault: per-unit-of-severity effect on each sensor
    "bearing_wear": {"temperature": 12, "vibration": 3.5, "pressure": 0, "rpm": -60, "power": 4},
    "overheating": {"temperature": 25, "vibration": 0.8, "pressure": 3, "rpm": -20, "power": 6},
    "pressure_leak": {"temperature": 3, "vibration": 0.6, "pressure": -18, "rpm": 40, "power": -3},
}


def simulate_machine(machine_id: int, hours: int, rng: np.random.Generator) -> pd.DataFrame:
    t = np.arange(hours)
    base = {
        "temperature": rng.normal(65, 3),
        "vibration": rng.normal(2.0, 0.2),
        "pressure": rng.normal(100, 4),
        "rpm": rng.normal(1500, 40),
        "power": rng.normal(45, 3),
    }
    noise = {"temperature": 1.2, "vibration": 0.25, "pressure": 1.5, "rpm": 15, "power": 1.0}

    # Daily load cycle (machines run harder during the day)
    load = 0.5 + 0.5 * np.sin(2 * np.pi * (t % 24) / 24 - np.pi / 2)

    data = {}
    for k, v in base.items():
        cycle_amp = {"temperature": 4, "vibration": 0.3, "pressure": 2, "rpm": 50, "power": 6}[k]
        data[k] = v + cycle_amp * load + rng.normal(0, noise[k], hours)

    severity = np.zeros(hours)
    failure_soon = np.zeros(hours, dtype=int)
    fault_label = np.array(["none"] * hours, dtype=object)

    # Each machine may fail 0-2 times over the period; it is repaired after each failure.
    n_failures = rng.choice([0, 1, 1, 2], p=[0.3, 0.35, 0.2, 0.15])
    if n_failures:
        fail_times = np.sort(rng.choice(np.arange(200, hours - 10), n_failures, replace=False))
        last_repair = 0
        for ft in fail_times:
            if ft - last_repair < 150:
                continue
            fault = rng.choice(list(FAULT_TYPES))
            ramp = int(rng.integers(48, 120))  # degradation length in hours
            start = max(last_repair, ft - ramp)
            # Exponential-ish degradation curve: slow at first, fast near failure
            x = np.linspace(0, 1, ft - start)
            severity[start:ft] = x ** 2
            for k, eff in FAULT_TYPES[fault].items():
                data[k][start:ft] += eff * severity[start:ft]
            failure_soon[max(start, ft - FAILURE_HORIZON):ft] = 1
            fault_label[start:ft] = fault
            last_repair = ft + 1

    df = pd.DataFrame(data)
    df.insert(0, "timestamp", pd.date_range("2026-01-01", periods=hours, freq="h"))
    df.insert(0, "machine_id", f"M-{machine_id:03d}")
    df["fault_type"] = fault_label
    df["failure_soon"] = failure_soon
    return df


def generate(n_machines: int = 30, hours: int = 24 * 60, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    frames = [simulate_machine(i + 1, hours, rng) for i in range(n_machines)]
    df = pd.concat(frames, ignore_index=True)
    num = df.select_dtypes("float").columns
    df[num] = df[num].round(3)
    return df


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--machines", type=int, default=30)
    p.add_argument("--days", type=int, default=60)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--out", default="data/sensor_data.csv")
    a = p.parse_args()

    df = generate(a.machines, a.days * 24, a.seed)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(a.out, index=False)
    print(f"Wrote {len(df):,} rows for {a.machines} machines -> {a.out}")
    print(f"At-risk rows: {df.failure_soon.sum():,} ({df.failure_soon.mean():.1%})")
