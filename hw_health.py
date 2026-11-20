"""Hardware health checks for this Windows PC (no admin rights needed).

1. Hardware error log  - real hardware/disk/crash events from the Windows System log
2. Drive health        - Windows' own drive status, plus SSD wear from LibreHardwareMonitor if running
3. Battery health      - capacity vs. design, with ~2 years of history from `powercfg /batteryreport`
4. Forecasts           - when the battery hits 70%, when the disk fills, temperature/latency trends
"""
import json
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import psutil

from pc_monitor import _kind, _num, fetch_lhm_tree, hardware_nodes

CREATE_NO_WINDOW = 0x08000000


def _powershell(script: str, timeout: int = 90) -> str:
    """Run a PowerShell script and return stdout (UTF-8)."""
    full = "[Console]::OutputEncoding = [Text.Encoding]::UTF8; $ProgressPreference='SilentlyContinue'; " + script
    r = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", full],
        capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW,
    )
    return r.stdout.decode("utf-8", errors="replace").strip()


def read_system() -> dict:
    """PC manufacturer and model, used to suggest the right vendor tools."""
    out = _powershell(
        "Get-CimInstance Win32_ComputerSystem | Select-Object Manufacturer, Model | ConvertTo-Json -Compress",
        timeout=30,
    )
    try:
        d = json.loads(out)
        return {"maker": d.get("Manufacturer") or "", "model": d.get("Model") or ""}
    except (json.JSONDecodeError, AttributeError):
        return {"maker": "", "model": ""}


# ======================================================================= 1. hardware error log
@dataclass(frozen=True)
class EventRule:
    category: str
    providers: tuple[str, ...]
    ids: tuple[int, ...] | None  # None = any event ID (filtered to warning/error/critical)
    meaning: str
    severity: str  # "critical" | "warning"


# Event IDs are reused by unrelated parts of Windows (e.g. ID 7 is also a Hyper-V network message),
# so every rule is pinned to the provider that actually reports the hardware problem.
EVENT_RULES = [
    EventRule("Hardware error", ("Microsoft-Windows-WHEA-Logger",), None,
              "The CPU, memory, or PCIe bus reported a hardware error.", "critical"),
    EventRule("Disk error", ("disk",), (7, 11, 51),
              "The drive reported a bad block, controller error, or paging failure.", "critical"),
    EventRule("Disk retry", ("disk",), (153,),
              "A disk operation had to be retried.", "warning"),
    EventRule("Disk reset", ("stornvme", "storahci", "iaStorAC", "iaStorAVC"), (11, 129),
              "The storage controller reset or stopped responding.", "critical"),
    EventRule("File system corruption", ("Ntfs", "Microsoft-Windows-Ntfs"), (55, 140),
              "Windows found file system corruption or failed to write data safely.", "critical"),
    EventRule("Blue screen", ("Microsoft-Windows-WER-SystemErrorReporting", "BugCheck"), (1001,),
              "Windows crashed with a blue screen.", "critical"),
    EventRule("Unexpected shutdown", ("Microsoft-Windows-Kernel-Power",), (41,),
              "The PC lost power or restarted without shutting down cleanly.", "warning"),
    EventRule("CPU throttled", ("Microsoft-Windows-Kernel-Processor-Power",), (37,),
              "The CPU was slowed down by firmware, often because of heat or power limits.", "warning"),
    EventRule("Graphics driver reset", ("Display",), (4101,),
              "The graphics driver stopped responding and recovered.", "warning"),
    EventRule("Low memory", ("Microsoft-Windows-Resource-Exhaustion-Detector",), (2004,),
              "Windows ran critically low on memory.", "warning"),
]


def read_hardware_events(days: int = 90) -> pd.DataFrame:
    """Hardware-related events from the System log for the last `days` days."""
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
    parts = []
    for i, r in enumerate(EVENT_RULES):
        prov = ",".join(f"'{p}'" for p in r.providers)
        filt = f"LogName='System'; ProviderName=@({prov}); StartTime=[datetime]'{since}'"
        filt += f"; Id=@({','.join(map(str, r.ids))})" if r.ids else "; Level=@(1,2,3)"
        parts.append(
            f"Get-WinEvent -FilterHashtable @{{{filt}}} -MaxEvents 500 -ErrorAction SilentlyContinue | "
            f"ForEach-Object {{ [pscustomobject]@{{ rule={i}; time=$_.TimeCreated.ToString('o'); id=$_.Id; "
            f"provider=$_.ProviderName; msg=(($_.Message -split \"`n\")[0]).Trim() }} }}"
        )
    script = "$r = @(" + "; ".join(parts) + "); if ($r.Count) { $r | ConvertTo-Json -Compress -Depth 2 } else { '[]' }"
    out = _powershell(script)
    rows = json.loads(out or "[]")
    if isinstance(rows, dict):
        rows = [rows]
    cols = ["time", "category", "severity", "meaning", "event_id", "source", "message"]
    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows)
    rules = [EVENT_RULES[i] for i in df["rule"]]
    df["category"] = [r.category for r in rules]
    df["severity"] = [r.severity for r in rules]
    df["meaning"] = [r.meaning for r in rules]
    local_tz = datetime.now().astimezone().tzinfo
    df["time"] = pd.to_datetime(df["time"], utc=True).dt.tz_convert(local_tz).dt.tz_localize(None).dt.floor("s")
    df["msg"] = df["msg"].astype(str).str.replace("‎", "", regex=False)
    df = df.rename(columns={"id": "event_id", "provider": "source", "msg": "message"})
    return df[cols].sort_values("time", ascending=False).reset_index(drop=True)


# ======================================================================= 2. drive health
def read_drives() -> pd.DataFrame:
    """Windows' built-in drive status (Storage Management API)."""
    out = _powershell(
        "Get-PhysicalDisk | Select-Object FriendlyName, MediaType, BusType, HealthStatus, "
        "@{n='OperationalStatus';e={($_.OperationalStatus -join ', ')}}, Size | ConvertTo-Json -Compress",
        timeout=30,
    )
    rows = json.loads(out or "[]")
    if isinstance(rows, dict):
        rows = [rows]
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["size_gb"] = (df["Size"].astype(float) / 1e9).round(0)
    return df.drop(columns="Size").rename(columns={
        "FriendlyName": "drive", "MediaType": "type", "BusType": "bus",
        "HealthStatus": "health", "OperationalStatus": "status",
    })


# Sensor names LibreHardwareMonitor uses for drive wear (NVMe and SATA SSDs)
DRIVE_SMART_SENSORS = {
    "percentage used": "wear_percent",        # NVMe: % of rated write endurance used
    "remaining life": "life_left_percent",    # SATA SSD
    "available spare": "spare_percent",       # NVMe: spare blocks left
    "available spare threshold": "spare_threshold_percent",
    "data written": "written_gb",
    "data read": "read_gb",
    "temperature": "temp_c",
}


def read_drive_smart() -> pd.DataFrame:
    """SSD wear details from LibreHardwareMonitor (empty if it isn't running)."""
    try:
        tree = fetch_lhm_tree()
    except Exception:
        return pd.DataFrame()
    rows = []
    for hw in hardware_nodes(tree):
        if _kind(hw) != "drive":
            continue
        row = {"drive": hw.get("Text", "Drive")}
        for group in hw.get("Children", []):
            for s in group.get("Children", []):
                key = DRIVE_SMART_SENSORS.get(str(s.get("Text", "")).strip().lower())
                v = _num(s.get("Value", ""))
                if key and v is not None and key not in row:
                    if key in ("written_gb", "read_gb") and "TB" in str(s.get("Value", "")):
                        v *= 1000
                    row[key] = v
        if "life_left_percent" not in row and "wear_percent" in row:
            row["life_left_percent"] = max(0.0, 100 - row["wear_percent"])
        rows.append(row)
    return pd.DataFrame(rows)


# ======================================================================= 3. battery health
@dataclass
class BatteryInfo:
    name: str
    chemistry: str
    design_mwh: float
    full_mwh: float
    cycles: int | None
    history: pd.DataFrame  # date, full_mwh, design_mwh, health_percent

    @property
    def health_percent(self) -> float:
        return 100 * self.full_mwh / self.design_mwh if self.design_mwh else float("nan")


def read_battery() -> BatteryInfo | None:
    """Battery capacity now and over time, from Windows' battery report. None on desktops."""
    if psutil.sensors_battery() is None:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "battery.xml"
        subprocess.run(["powercfg", "/batteryreport", "/xml", "/output", str(path)],
                       capture_output=True, timeout=60, creationflags=CREATE_NO_WINDOW)
        if not path.exists():
            return None
        root = ET.parse(path).getroot()

    def strip(tag: str) -> str:
        return tag.split("}")[-1]

    def find(node, name):
        return next((c for c in node.iter() if strip(c.tag) == name), None)

    def text(node, name, default=""):
        c = find(node, name)
        return c.text if c is not None and c.text else default

    batt = next((c for c in root.iter() if strip(c.tag) == "Battery"), None)
    if batt is None:
        return None
    hist = []
    for e in root.iter():
        if strip(e.tag) == "HistoryEntry":
            full, design = float(e.get("FullChargeCapacity", 0)), float(e.get("DesignCapacity", 0))
            if full > 0 and design > 0:
                hist.append({"date": pd.to_datetime(e.get("LocalEndDate")), "full_mwh": full, "design_mwh": design})
    history = pd.DataFrame(hist)
    if not history.empty:
        history["health_percent"] = (100 * history.full_mwh / history.design_mwh).clip(upper=100)
    cycles = int(text(batt, "CycleCount", "0"))
    return BatteryInfo(
        name=f"{text(batt, 'Manufacturer')} {text(batt, 'Id')}".strip() or "Battery",
        chemistry=text(batt, "Chemistry", "?"),
        design_mwh=float(text(batt, "DesignCapacity", "0")),
        full_mwh=float(text(batt, "FullChargeCapacity", "0")),
        cycles=cycles or None,  # many laptops report 0 = unknown
        history=history,
    )


# ======================================================================= 4. forecasts
@dataclass
class Forecast:
    slope_per_month: float      # units per 30 days
    r2: float                   # how well a straight line fits (0-1)
    hits_at: datetime | None    # when the trend reaches the threshold (None = not heading there)
    n_points: int
    span_days: float

    @property
    def confident(self) -> bool:
        return self.r2 >= 0.5 and self.n_points >= 5


def linear_forecast(times: pd.Series, values: pd.Series, threshold: float | None = None,
                    max_years: float = 10) -> Forecast | None:
    """Fit a straight line through a time series and project when it crosses `threshold`."""
    s = pd.DataFrame({"t": pd.to_datetime(times), "v": values}).dropna()
    if len(s) < 3:
        return None
    t0 = s.t.min()
    days = (s.t - t0).dt.total_seconds().to_numpy() / 86400
    span = float(days.max())
    if span <= 0:
        return None
    slope, intercept = np.polyfit(days, s.v.to_numpy(), 1)
    pred = slope * days + intercept
    ss_tot = float(((s.v - s.v.mean()) ** 2).sum())
    r2 = 1 - float(((s.v - pred) ** 2).sum()) / ss_tot if ss_tot > 0 else 0.0
    hits_at = None
    if threshold is not None and slope != 0:
        now_days = (pd.Timestamp.now() - t0).total_seconds() / 86400
        current = slope * now_days + intercept
        days_left = (threshold - current) / slope
        if 0 < days_left < max_years * 365:
            hits_at = (pd.Timestamp.now() + pd.Timedelta(days=days_left)).floor("s").to_pydatetime()
        elif days_left <= 0 and (threshold - current) * slope <= 0:
            hits_at = datetime.now()  # already past the threshold
    return Forecast(slope * 30, max(r2, 0.0), hits_at, len(s), span)


def battery_forecast(info: BatteryInfo, threshold: float = 70, lookback_days: int = 365) -> Forecast | None:
    """When battery capacity is projected to fall to `threshold`% of design (a common replace point)."""
    h = info.history
    if h.empty:
        return None
    h = h[h.date >= h.date.max() - pd.Timedelta(days=lookback_days)]
    return linear_forecast(h.date, h.health_percent, threshold)


def disk_space_forecast(pc: pd.DataFrame) -> Forecast | None:
    """When the system drive is projected to be full, from collected history (needs >= 1 day)."""
    if pc.empty or "disk_used_percent" not in pc:
        return None
    hourly = pc.set_index("timestamp")["disk_used_percent"].resample("1h").mean().dropna()
    if len(hourly) < 12 or (hourly.index.max() - hourly.index.min()) < pd.Timedelta(days=1):
        return None
    return linear_forecast(hourly.index.to_series(), hourly, 100)


def daily_trend(pc: pd.DataFrame, column: str, min_days: int = 3, stat: str = "median") -> tuple[pd.Series, Forecast | None]:
    """Daily median of a metric and its trend (needs `min_days` days with data)."""
    if pc.empty or column not in pc or pc[column].notna().sum() == 0:
        return pd.Series(dtype=float), None
    daily = pc.set_index("timestamp")[column].resample("1D").agg(stat).dropna()
    if len(daily) < min_days:
        return daily, None
    return daily, linear_forecast(daily.index.to_series(), daily)


def disk_free_gb() -> tuple[float, float]:
    u = psutil.disk_usage(Path.home().anchor)
    return u.free / 1e9, u.total / 1e9
