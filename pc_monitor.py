"""Collect live health metrics from this computer and detect anomalies.

The collector samples CPU, memory, disk, network, process count, and battery every
few seconds and appends them to data/pc_metrics_v2.csv. If LibreHardwareMonitor is
running with its web server enabled, CPU/GPU/drive temperatures and fan speed are
collected too (Windows doesn't let normal programs read those sensors directly).

The anomaly model learns what "normal" looks like for *this* machine and flags
readings that deviate from that baseline.

Run standalone to log without the dashboard:  python pc_monitor.py
"""
import csv
import json
import os
import re
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import psutil
from sklearn.ensemble import IsolationForest
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from win_perf import DiskLatency

# v2 adds temperature columns; v1 data is migrated into it automatically.
PC_DATA = Path("data/pc_metrics_v2.csv")
PC_DATA_V1 = Path("data/pc_metrics.csv")
PC_MODEL = Path("models/pc_baseline.joblib")
INTERVAL_S = 5
MIN_TRAIN_SAMPLES = 60  # 5 minutes at 5 s/sample

# LibreHardwareMonitor: Options -> Remote Web Server -> Run (default port 8085)
LHM_URL = os.environ.get("LHM_URL", "http://localhost:8085/data.json")
LHM_RETRY_S = 30  # when LHM isn't reachable, only re-check this often

METRICS = {
    "cpu_percent": "CPU load (%)",
    "ram_percent": "Memory used (%)",
    "swap_percent": "Swap used (%)",
    "disk_read_mb_s": "Disk read (MB/s)",
    "disk_write_mb_s": "Disk write (MB/s)",
    "disk_latency_ms": "Disk response time (ms)",
    "net_recv_mb_s": "Network in (MB/s)",
    "net_sent_mb_s": "Network out (MB/s)",
    "process_count": "Processes",
    "cpu_freq_mhz": "CPU clock (MHz)",
    "cpu_temp_c": "CPU temperature (°C)",
    "gpu_temp_c": "GPU temperature (°C)",
    "drive_temp_c": "Drive temperature (°C)",
    "fan_rpm": "Fan speed (RPM)",
}
SENSOR_METRICS = ["cpu_temp_c", "gpu_temp_c", "drive_temp_c", "fan_rpm"]  # need LibreHardwareMonitor
# Bursty rate metrics are log-scaled before modeling so one spike doesn't dominate.
LOG_METRICS = ["disk_read_mb_s", "disk_write_mb_s", "disk_latency_ms", "net_recv_mb_s", "net_sent_mb_s"]
# Only *higher than normal* matters for these (lower CPU/RAM/temperature is never a problem).
# CPU clock and fan speed stay two-sided: a clock drop can mean thermal throttling, a fan drop a failing fan.
TWO_SIDED = {"cpu_freq_mhz", "fan_rpm"}
# Network traffic reflects what you're doing (downloads, streaming), not machine health, so it only
# feeds the Isolation Forest and is left out of the strict out-of-range check.
RANGE_EXCLUDE = {"net_recv_mb_s", "net_sent_mb_s"}
# Smallest "normal spread" per metric, so a very steady baseline can't turn tiny wiggles into alarms.
# Units are the model's units (log1p(MB/s) for rates). None = 10% of the metric's typical value.
SPREAD_FLOOR = {
    "cpu_percent": 10, "ram_percent": 4, "swap_percent": 4,
    "disk_read_mb_s": 1.0, "disk_write_mb_s": 1.0, "disk_latency_ms": 0.7, "net_recv_mb_s": 0.5, "net_sent_mb_s": 0.5,
    "process_count": None, "cpu_freq_mhz": None,
    "cpu_temp_c": 4, "gpu_temp_c": 4, "drive_temp_c": 3, "fan_rpm": None,
}
MAX_BASELINE_SAMPLES = 17280  # keep relearning automatically until ~24h of history
FIELDS = ["timestamp", *METRICS, "disk_used_percent", "battery_percent", "power_plugged"]

CPU_TEMP_PREFERRED = ["cpu package", "core (tctl/tdie)", "core average", "cpu core", "tctl"]
GPU_TEMP_PREFERRED = ["gpu core", "gpu hot spot"]


# ---------------------------------------------------------------- hardware sensors
def _num(value: str) -> float | None:
    """'55,3 °C' / '1200 RPM' -> 55.3 / 1200.0"""
    m = re.search(r"-?\d+(?:[.,]\d+)?", str(value).replace(" ", " "))
    return float(m.group().replace(",", ".")) if m else None


def _kind(hw_node: dict) -> str:
    """Classify a LibreHardwareMonitor hardware node as cpu / gpu / drive / other."""
    ids = " ".join(
        str(c.get("SensorId", "")) for g in hw_node.get("Children", []) for c in g.get("Children", [])
    ).lower()
    img = str(hw_node.get("ImageURL", "")).lower()
    if re.search(r"/\w*cpu/", ids) or "cpu.png" in img:
        return "cpu"
    if "/gpu" in ids or any(k in img for k in ("nvidia", "ati.png", "amd.png", "gpu")):
        return "gpu"
    if any(k in ids for k in ("/nvme", "/hdd", "/ssd", "/storage")) or "hdd" in img:
        return "drive"
    return "other"


def _pick(temps: list[tuple[str, float]], preferred: list[str]) -> float:
    for p in preferred:
        for name, v in temps:
            if name.lower().startswith(p):
                return v
    return max((v for _, v in temps), default=np.nan)


SENSOR_GROUPS = {"Temperatures", "Fans", "Load", "Clocks", "Levels", "Data", "Throughput", "Voltages", "Powers"}


def hardware_nodes(node: dict):
    """Yield LHM hardware nodes: the ones whose children are sensor groups (Temperatures, Fans, ...)."""
    kids = node.get("Children", [])
    if kids and any(g.get("Text") in SENSOR_GROUPS for g in kids):
        yield node
    for k in kids:
        yield from hardware_nodes(k)


def fetch_lhm_tree(url: str = LHM_URL, timeout: float = 1.5) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


def parse_lhm(tree: dict) -> dict:
    """Extract CPU/GPU/drive temperature and max fan speed from LHM's data.json tree."""
    temps = {"cpu": [], "gpu": [], "drive": []}
    fans: list[float] = []

    for hw in hardware_nodes(tree):
        kind = _kind(hw)
        for group in hw.get("Children", []):
            for s in group.get("Children", []):
                v = _num(s.get("Value", ""))
                if v is None:
                    continue
                stype = str(s.get("Type", group.get("Text", ""))).lower()
                if stype.startswith("temperature") and kind in temps and 0 < v < 150:
                    temps[kind].append((s.get("Text", ""), v))
                elif stype.startswith("fan") and "RPM" in str(s.get("Value", "")):
                    fans.append(v)

    return {
        "cpu_temp_c": _pick(temps["cpu"], CPU_TEMP_PREFERRED),
        "gpu_temp_c": _pick(temps["gpu"], GPU_TEMP_PREFERRED),
        "drive_temp_c": max((v for _, v in temps["drive"]), default=np.nan),
        "fan_rpm": max(fans, default=np.nan),
    }


class HardwareSensors:
    """Reads LibreHardwareMonitor's web server; backs off quietly when it isn't running."""

    def __init__(self, url: str = LHM_URL):
        self.url = url
        self.available = False
        self.last_error = "not checked yet"
        self._next_try = 0.0

    def read(self) -> dict:
        empty = dict.fromkeys(SENSOR_METRICS, np.nan)
        if not self.available and time.time() < self._next_try:
            return empty
        try:
            values = parse_lhm(fetch_lhm_tree(self.url))
            self.available, self.last_error = True, ""
            return values
        except Exception as e:  # not running, web server off, blocked port, unexpected JSON...
            self.available, self.last_error = False, f"{type(e).__name__}: {e}"
            self._next_try = time.time() + LHM_RETRY_S
            return empty


def check_lhm(url: str = LHM_URL) -> tuple[bool, str]:
    """One-off connectivity check for the UI."""
    s = HardwareSensors(url)
    vals = s.read()
    if not s.available:
        return False, s.last_error
    found = [METRICS[k] for k, v in vals.items() if pd.notna(v)]
    return True, ", ".join(found) if found else "connected, but no temperature sensors found"


# ---------------------------------------------------------------- collection
class Sampler:
    """Turns cumulative OS counters into per-second rates between calls."""

    def __init__(self):
        psutil.cpu_percent(None)  # prime the CPU counter
        self._t = time.time()
        self._disk = psutil.disk_io_counters()
        self._net = psutil.net_io_counters()
        self.hw = HardwareSensors()
        self.latency = DiskLatency()

    def read(self) -> dict:
        now = time.time()
        dt = max(now - self._t, 1e-6)
        disk, net = psutil.disk_io_counters(), psutil.net_io_counters()
        mb = 1024 * 1024
        freq = psutil.cpu_freq()
        batt = psutil.sensors_battery()
        row = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "cpu_percent": psutil.cpu_percent(None),
            "ram_percent": psutil.virtual_memory().percent,
            "swap_percent": psutil.swap_memory().percent,
            "disk_read_mb_s": (disk.read_bytes - self._disk.read_bytes) / dt / mb,
            "disk_write_mb_s": (disk.write_bytes - self._disk.write_bytes) / dt / mb,
            "disk_latency_ms": self.latency.read(),
            "net_recv_mb_s": (net.bytes_recv - self._net.bytes_recv) / dt / mb,
            "net_sent_mb_s": (net.bytes_sent - self._net.bytes_sent) / dt / mb,
            "process_count": len(psutil.pids()),
            "cpu_freq_mhz": freq.current if freq else np.nan,
            **self.hw.read(),
            "disk_used_percent": psutil.disk_usage(Path.home().anchor).percent,
            "battery_percent": batt.percent if batt else np.nan,
            "power_plugged": int(batt.power_plugged) if batt and batt.power_plugged is not None else np.nan,
        }
        self._t, self._disk, self._net = now, disk, net
        return {k: round(v, 3) if isinstance(v, float) else v for k, v in row.items()}


def _ensure_schema():
    """Bring older history files up to the current columns (new columns start empty)."""
    if not PC_DATA.exists() and PC_DATA_V1.exists():
        pd.read_csv(PC_DATA_V1).reindex(columns=FIELDS).to_csv(PC_DATA, index=False)
        return
    if PC_DATA.exists():
        with PC_DATA.open(encoding="utf-8") as f:
            header = f.readline().strip().split(",")
        if header != FIELDS:
            pd.read_csv(PC_DATA).reindex(columns=FIELDS).to_csv(PC_DATA, index=False)


class Collector:
    """Background thread that appends a sample to PC_DATA every INTERVAL_S seconds."""

    def __init__(self, interval: float = INTERVAL_S):
        PC_DATA.parent.mkdir(parents=True, exist_ok=True)
        _ensure_schema()
        self.interval = interval
        self.sampler = Sampler()
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True, name="pc-collector")
        self.thread.start()

    def _run(self):
        while not self._stop.wait(self.interval):
            row = self.sampler.read()
            new = not PC_DATA.exists()
            # Always write in the file's own column order, so a collector from an older/newer version
            # of this app (e.g. a second dashboard still running) can never shift columns.
            if new:
                cols = FIELDS
            else:
                with PC_DATA.open(encoding="utf-8") as f:
                    cols = f.readline().strip().split(",")
                if set(FIELDS) - set(cols):
                    _ensure_schema()
                    cols = FIELDS
            with PC_DATA.open("a", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
                if new:
                    w.writeheader()
                w.writerow(row)

    @property
    def sensors_available(self) -> bool:
        return self.sampler.hw.available

    def stop(self):
        self._stop.set()


def load_history() -> pd.DataFrame:
    if not PC_DATA.exists():
        return pd.DataFrame(columns=FIELDS)
    return pd.read_csv(PC_DATA, parse_dates=["timestamp"])


# ---------------------------------------------------------------- anomaly model
def available_features(df: pd.DataFrame) -> list[str]:
    """Metrics with enough readings to learn from (new or optional sensors join once they have them)."""
    return [m for m in METRICS if m in df and df[m].notna().sum() >= MIN_TRAIN_SAMPLES]


def _model_input(df: pd.DataFrame, feats: list[str], fill: pd.Series | None = None) -> pd.DataFrame:
    X = df[feats].astype(float).copy()
    logs = [m for m in LOG_METRICS if m in feats]
    X[logs] = np.log1p(X[logs].clip(lower=0))
    X = X.ffill()
    return X.fillna(fill) if fill is not None else X


def _spread(X: pd.DataFrame) -> pd.Series:
    """Robust spread (IQR), floored per metric."""
    iqr = X.quantile(0.75) - X.quantile(0.25)
    floor = pd.Series(
        {m: SPREAD_FLOOR.get(m) if SPREAD_FLOOR.get(m) is not None else 0.1 * abs(X[m].median()) + 1
         for m in X.columns}
    )
    return np.maximum(iqr, floor)


def _deviation(X: pd.DataFrame, bundle: dict) -> pd.DataFrame:
    """Robust z-score per metric; for one-sided metrics only increases count."""
    cols = [c for c in X.columns if c not in RANGE_EXCLUDE]
    d = (X[cols] - bundle["median"][cols]) / bundle["iqr"][cols]
    one_sided = [c for c in d.columns if c not in TWO_SIDED]
    d[one_sided] = d[one_sided].clip(lower=0)
    return d.abs()


def train_baseline(df: pd.DataFrame) -> dict:
    """Fit the 'normal behavior' model on this PC's history."""
    feats = available_features(df)
    X = _model_input(df, feats)
    # Rows from before a sensor came online get that sensor's typical value, so older history isn't lost
    X = X.fillna(X.median())
    model = make_pipeline(
        StandardScaler(),
        IsolationForest(n_estimators=200, contamination=0.02, random_state=0),
    )
    model.fit(X)
    bundle = {
        "model": model,
        "features": feats,
        "train_scores": np.sort(model.decision_function(X)),
        "median": X.median(),
        "low": X.quantile(0.02),
        "iqr": _spread(X),
        "n_samples": len(X),
        "trained_at": datetime.now().isoformat(timespec="seconds"),
    }
    PC_MODEL.parent.mkdir(exist_ok=True)
    joblib.dump(bundle, PC_MODEL)
    return bundle


def load_baseline() -> dict | None:
    if not PC_MODEL.exists():
        return None
    b = joblib.load(PC_MODEL)
    return b if "features" in b else None  # pre-temperature model: retrain


def needs_retrain(df: pd.DataFrame, bundle: dict) -> bool:
    """True when a new sensor now has enough data, or history has doubled since the last training
    (so the baseline keeps improving on its own during the first day)."""
    new_sensor = set(available_features(df)) - set(bundle["features"]) != set()
    grown = len(df) >= 2 * bundle["n_samples"] and bundle["n_samples"] < MAX_BASELINE_SAMPLES
    return new_sensor or grown


Z_OK = 2     # deviation (in "normal spreads") still counted as fully healthy
Z_ALERT = 4  # deviation that counts as clearly outside the normal range


def score(df: pd.DataFrame, bundle: dict) -> pd.DataFrame:
    """Add anomaly flag and a 0-100 health score (50 = anomaly boundary, 100 = perfectly typical).

    Two detectors are combined:
    - Isolation Forest catches unusual *combinations* of metrics within the normal range.
    - Robust z-score catches single metrics pushed far *beyond* anything seen in the baseline
      (Isolation Forest is weak at extrapolating past its training range).
    """
    feats = bundle["features"]
    X = _model_input(df, feats, fill=bundle["median"])
    # Lower-than-normal is harmless for one-sided metrics: treat it as the low end of normal
    one_sided = [c for c in feats if c not in TWO_SIDED]
    X[one_sided] = X[one_sided].clip(lower=bundle["low"][one_sided], axis=1)
    s = bundle["model"].decision_function(X)
    z_max = _deviation(X, bundle).max(axis=1).to_numpy()
    # Isolation Forest scores: 0 is its anomaly boundary; the baseline median counts as fully healthy
    ts = bundle["train_scores"]
    med, worst = max(np.median(ts), 1e-6), max(-ts.min(), 1e-6)
    forest_health = np.where(s >= 0, 50 + 50 * s / med, 50 + 50 * s / worst).clip(0, 100)
    # z <= Z_OK is fully healthy, z == Z_ALERT is the boundary (50)
    range_health = 100 * np.clip(1 - (z_max - Z_OK) / (2 * (Z_ALERT - Z_OK)), 0, 1)
    out = df.copy()
    out["anomaly"] = (bundle["model"].predict(X) == -1) | (z_max > Z_ALERT)
    out["health"] = np.minimum(forest_health, range_health)
    return out


def explain(row: pd.Series, bundle: dict, top: int = 3) -> pd.Series:
    """Which metrics are furthest from normal right now (robust z-score)."""
    x = _model_input(row.to_frame().T, bundle["features"], fill=bundle["median"]).iloc[0]
    z = _deviation(x.to_frame().T, bundle).iloc[0].dropna()
    return z.sort_values(ascending=False).head(top)


def typical(bundle: dict, m: str) -> float:
    v = float(bundle["median"][m])
    return float(np.expm1(v)) if m in LOG_METRICS else v


if __name__ == "__main__":
    c = Collector()
    ok, msg = check_lhm()
    print(f"Logging to {PC_DATA} every {INTERVAL_S}s. Ctrl+C to stop.")
    print(f"Temperatures: {msg if ok else 'LibreHardwareMonitor not reachable (' + msg + ')'}")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        c.stop()
