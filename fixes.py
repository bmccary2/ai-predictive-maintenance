"""Fix suggestions: turns detected or predicted problems into step-by-step fixes.

Each problem (an `Issue`) maps to a `Playbook` of steps, ordered from quickest/safest to most
involved. Some steps have an `Action` that opens the right Windows tool or settings page.
Actions only *open* tools; nothing is changed or deleted without you doing it there.
"""
import os
import subprocess
from dataclasses import dataclass, field

import pandas as pd

SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}
# Within the same severity, risk to your data and hardware comes first
PRIORITY = [
    "drive_failing", "disk_errors", "ssd_wear", "hardware_error", "overheating", "blue_screen",
    "unexpected_shutdown", "disk_slow", "fan_problem", "throttling", "gpu_reset", "low_disk_space",
    "high_memory", "low_memory_event", "high_cpu", "many_processes", "unusual_behavior",
    "battery_low_charge", "battery_worn",
]


@dataclass(frozen=True)
class Action:
    label: str
    target: str            # ms-settings: URI, shell: folder, or an executable
    args: tuple[str, ...] = ()


@dataclass(frozen=True)
class Step:
    text: str
    effort: str = ""       # e.g. "2 min"
    action: Action | None = None


@dataclass(frozen=True)
class Playbook:
    title: str
    why: str
    steps: tuple[Step, ...]


@dataclass
class Issue:
    key: str               # PLAYBOOKS key
    severity: str          # critical | warning | info
    headline: str          # stable short title (used as the card label)
    evidence: str          # what was measured, with numbers
    predicted: bool = False
    extra_steps: list[Step] = field(default_factory=list)  # context-specific steps shown first


# ---------------------------------------------------------------- tools the steps can open
TASK_MANAGER = Action("Open Task Manager", "taskmgr.exe")
STORAGE_SETTINGS = Action("Open Storage settings", "ms-settings:storagesense")
DISK_CLEANUP = Action("Open Disk Cleanup", "cleanmgr.exe")
INSTALLED_APPS = Action("Open Installed apps", "ms-settings:appsfeatures")
RECYCLE_BIN = Action("Open Recycle Bin", "shell:RecycleBinFolder")
DOWNLOADS = Action("Open Downloads folder", "shell:Downloads")
STARTUP_APPS = Action("Open Startup apps", "ms-settings:startupapps")
WINDOWS_UPDATE = Action("Open Windows Update", "ms-settings:windowsupdate")
OPTIONAL_UPDATES = Action("Open Optional updates", "ms-settings:windowsupdate-optionalupdates")
POWER_SETTINGS = Action("Open Power settings", "ms-settings:powersleep")
BATTERY_SETTINGS = Action("Open Battery settings", "ms-settings:batterysaver")
BACKUP = Action("Open Windows Backup", "ms-settings:backup")
SECURITY_SCAN = Action("Open Virus & threat protection", "windowsdefender://threat")
RELIABILITY = Action("Open Reliability Monitor", "perfmon.exe", ("/rel",))
MEMORY_DIAG = Action("Open Windows Memory Diagnostic", "mdsched.exe")
DEVICE_MANAGER = Action("Open Device Manager", "devmgmt.msc")
GRAPHICS_SETTINGS = Action("Open Graphics settings", "ms-settings:display-advancedgraphics")


def run_action(action: Action) -> None:
    """Open a Windows tool/settings page. Only opens; never changes anything by itself."""
    if action.args:
        subprocess.Popen([action.target, *action.args])
    else:
        os.startfile(action.target)  # handles ms-settings:, shell:, .exe, .msc


# ---------------------------------------------------------------- playbooks
BACKUP_FIRST = Step("Back up important files first (OneDrive, an external drive, or Windows Backup).",
                    "10 min", BACKUP)

PLAYBOOKS: dict[str, Playbook] = {
    "low_disk_space": Playbook(
        "Free up disk space",
        "Windows needs free space for updates, virtual memory, and temporary files. Below ~10% free, "
        "updates can fail and the PC slows down. On SSDs, free space also helps the drive last longer.",
        (
            Step("Turn on Storage Sense and run *Cleanup recommendations*: it lists large/unused files, "
                 "old downloads, and temp files you can remove safely.", "5 min", STORAGE_SETTINGS),
            Step("Run Disk Cleanup → **Clean up system files** to remove old Windows Update files "
                 "(often several GB).", "5 min", DISK_CLEANUP),
            Step("Empty the Recycle Bin.", "1 min", RECYCLE_BIN),
            Step("Sort Downloads by size and delete old installers and videos.", "5 min", DOWNLOADS),
            Step("Uninstall apps and games you no longer use (sort by size).", "5 min", INSTALLED_APPS),
            Step("If your files are in OneDrive, right-click big folders → **Free up space** to keep them "
                 "online-only.", "2 min"),
        ),
    ),
    "high_memory": Playbook(
        "Reduce memory use",
        "When memory is nearly full, Windows swaps to disk, which makes everything slow and can cause "
        "apps to crash.",
        (
            Step("In Task Manager, sort **Processes** by Memory and close what you don't need. "
                 "Browsers with many tabs are the usual cause.", "2 min", TASK_MANAGER),
            Step("Stop apps from launching at startup that you don't need all the time.", "3 min", STARTUP_APPS),
            Step("Restart the PC if it has been on for days (clears memory leaks).", "3 min"),
            Step("If memory is full during normal use every day, consider adding more RAM.", ""),
        ),
    ),
    "high_cpu": Playbook(
        "Find what's using the CPU",
        "Sustained high CPU load makes the PC slow, hot, and drains the battery.",
        (
            Step("In Task Manager, sort by CPU to find the process responsible.", "2 min", TASK_MANAGER),
            Step("If it's something you don't recognize, run a quick virus scan.", "5 min", SECURITY_SCAN),
            Step("Disable startup apps you don't need.", "3 min", STARTUP_APPS),
            Step("Install pending Windows and driver updates (they fix runaway-process bugs).", "10 min",
                 WINDOWS_UPDATE),
        ),
    ),
    "many_processes": Playbook(
        "Too many programs running",
        "An unusual jump in the number of running processes can mean a stuck app spawning copies of itself, "
        "or unwanted software.",
        (
            Step("In Task Manager → Details, sort by name and look for many copies of the same program.",
                 "3 min", TASK_MANAGER),
            Step("Run a virus scan.", "5 min", SECURITY_SCAN),
            Step("Restart the PC.", "3 min"),
        ),
    ),
    "overheating": Playbook(
        "Cool the PC down",
        "Heat is the main enemy of laptop hardware: it makes the CPU slow itself down (throttling), "
        "wears out the battery faster, and shortens component life.",
        (
            Step("Use it on a hard, flat surface; beds and laps block the air intakes underneath.", "now"),
            Step("Close heavy apps (games, video editing, many browser tabs) and check Task Manager for "
                 "anything using lots of CPU in the background.", "2 min", TASK_MANAGER),
            Step("Blow out the vents with compressed air (PC off, short bursts, hold the fan still).", "10 min"),
            Step("Switch power mode to **Balanced** instead of Best performance when you don't need max speed.",
                 "1 min", POWER_SETTINGS),
            Step("Install BIOS and driver updates; manufacturers often improve fan control.", "15 min",
                 WINDOWS_UPDATE),
            Step("If it still runs hot after cleaning and the PC is 3+ years old, have the thermal paste "
                 "replaced by a repair shop.", ""),
        ),
    ),
    "throttling": Playbook(
        "CPU is being slowed down",
        "The CPU is running slower than its normal speed under load. This usually means it's too hot or "
        "the power plan / charger is limiting it.",
        (
            Step("Check the CPU temperature on **My PC (live)** (needs LibreHardwareMonitor). If it's high, "
                 "follow the cooling steps.", "1 min"),
            Step("Plug in the original charger; weak or third-party chargers can limit speed.", "now"),
            Step("Set power mode to **Balanced** or **Best performance** while plugged in.", "1 min", POWER_SETTINGS),
            Step("Clean the vents and update the BIOS.", "15 min", WINDOWS_UPDATE),
        ),
    ),
    "fan_problem": Playbook(
        "Check the cooling fan",
        "The fan speed is different from what this PC normally does. A fan that slows down or stops "
        "can lead to overheating.",
        (
            Step("Listen near the vents: grinding or clicking means the fan is worn.", "1 min"),
            Step("Blow out dust with compressed air (PC off, hold the fan still).", "10 min"),
            Step("Run the manufacturer's hardware diagnostics fan test.", "10 min"),
            Step("If the fan is noisy or not spinning, have it replaced before the PC overheats.", ""),
        ),
    ),
    "disk_slow": Playbook(
        "Drive is responding slowly",
        "A drive that's getting slower can be a sign it's starting to fail, especially if it happens "
        "when the PC is idle. It can also be caused by a nearly full drive or outdated firmware.",
        (
            BACKUP_FIRST,
            Step("Keep at least 10–15% of the drive free.", "5 min", STORAGE_SETTINGS),
            Step("Update the drive's firmware with its maker's tool.", "10 min"),
            Step("Install storage driver updates (Optional updates → Driver updates).", "5 min", OPTIONAL_UPDATES),
            Step("Check the drive for errors: open **Terminal (Admin)** and run `chkdsk C: /scan` "
                 "(read-only scan, safe to run while you work).", "10 min"),
        ),
    ),
    "disk_errors": Playbook(
        "Drive is reporting errors",
        "Disk errors, controller resets, and file system corruption are the strongest early signs of a "
        "failing drive. Data loss can follow.",
        (
            Step("**Back up your important files now**, before anything else.", "10 min", BACKUP),
            Step("Open **Terminal (Admin)** and run `chkdsk C: /scan` to check the file system.", "10 min"),
            Step("Check SSD health with LibreHardwareMonitor or the drive maker's tool (look for low "
                 "spare blocks or high wear).", "5 min"),
            Step("Update the drive firmware and storage drivers.", "10 min", OPTIONAL_UPDATES),
            Step("If errors keep appearing, replace the drive; SSDs are inexpensive compared to lost data.", ""),
        ),
    ),
    "drive_failing": Playbook(
        "Drive is failing",
        "Windows itself reports this drive as unhealthy. It may stop working at any time.",
        (
            Step("**Back up everything important right now.**", "now", BACKUP),
            Step("Avoid installing or downloading large things until it's replaced.", ""),
            Step("Replace the drive and restore from the backup (a repair shop can clone it for you).", ""),
        ),
    ),
    "ssd_wear": Playbook(
        "SSD is wearing out",
        "SSDs can only be written a limited amount. When the rated endurance is nearly used up, "
        "the drive becomes more likely to fail.",
        (
            BACKUP_FIRST,
            Step("Plan to replace the drive in the coming months.", ""),
            Step("Keep free space above 15% so the drive can spread wear evenly.", "5 min", STORAGE_SETTINGS),
        ),
    ),
    "hardware_error": Playbook(
        "Fix hardware errors (WHEA)",
        "The CPU, memory, or PCIe devices reported errors. Common causes: outdated BIOS/drivers, "
        "faulty memory, overheating, or overclocking.",
        (
            Step("Install BIOS, chipset, and driver updates.", "15 min", WINDOWS_UPDATE),
            Step("Test your memory: Windows Memory Diagnostic restarts the PC and checks RAM.", "20 min",
                 MEMORY_DIAG),
            Step("Turn off any overclocking or XMP/EXPO memory profiles in the BIOS.", "5 min"),
            Step("Check temperatures and clean the vents.", "10 min"),
            Step("Run the manufacturer's full hardware diagnostics.", "30 min"),
        ),
    ),
    "blue_screen": Playbook(
        "Stop the blue screens",
        "Blue screens are usually caused by a faulty driver, failing memory, or a failing drive.",
        (
            Step("Open Reliability Monitor to see what crashed and when; look for a driver or app "
                 "that changed just before the crashes started.", "5 min", RELIABILITY),
            Step("Install Windows and driver updates (including Optional updates).", "15 min", OPTIONAL_UPDATES),
            Step("Test your memory with Windows Memory Diagnostic.", "20 min", MEMORY_DIAG),
            Step("Check the Error log for disk errors around the same times.", "2 min"),
        ),
    ),
    "unexpected_shutdown": Playbook(
        "Stop unexpected shutdowns",
        "The PC turned off without shutting down properly. Common causes: overheating, a battery that "
        "can't supply enough power, a loose charger, or holding the power button.",
        (
            Step("If you held the power button, this is expected; otherwise keep reading.", ""),
            Step("Check temperatures and clean the vents; overheating triggers emergency shutdowns.", "10 min"),
            Step("Check battery health (Battery tab); a worn battery can drop out under load.", "1 min"),
            Step("Try a different outlet and check the charger cable for damage.", "5 min"),
            Step("Install BIOS updates.", "15 min", WINDOWS_UPDATE),
        ),
    ),
    "gpu_reset": Playbook(
        "Stabilize the graphics driver",
        "The graphics driver stopped responding and Windows restarted it. Usually a driver bug, "
        "overheating, or an overloaded GPU.",
        (
            Step("Update the graphics driver (Optional updates, or the GPU maker's app).", "10 min", OPTIONAL_UPDATES),
            Step("Check GPU temperature and clean the vents.", "10 min"),
            Step("Check per-app graphics settings for apps that crash.", "3 min", GRAPHICS_SETTINGS),
        ),
    ),
    "low_memory_event": Playbook(
        "Windows ran out of memory",
        "Windows had to warn that memory was critically low; apps may have been closed.",
        (
            Step("In Task Manager, check which app used the most memory.", "2 min", TASK_MANAGER),
            Step("Disable startup apps you don't need.", "3 min", STARTUP_APPS),
            Step("Make sure there's free disk space (Windows uses it as extra memory).", "5 min", STORAGE_SETTINGS),
        ),
    ),
    "battery_worn": Playbook(
        "Slow down battery wear",
        "Laptop batteries lose capacity over time. Heat and sitting at 100% charge all day speed it up. "
        "You can't restore lost capacity, but you can slow further loss.",
        (
            Step("Turn on battery charge limiting so the battery stays around 80% when plugged in.", "5 min"),
            Step("Avoid heat: don't leave it in a hot car or use it on soft surfaces.", ""),
            Step("Use battery saver when unplugged.", "1 min", BATTERY_SETTINGS),
            Step("When it drops below ~70% of original capacity, consider a replacement battery.", ""),
        ),
    ),
    "battery_low_charge": Playbook(
        "Battery is low",
        "The battery is running low.",
        (
            Step("Plug in the charger.", "now"),
            Step("Turn on battery saver.", "1 min", BATTERY_SETTINGS),
        ),
    ),
    "unusual_behavior": Playbook(
        "Investigate unusual behavior",
        "The AI noticed a combination of readings that doesn't match this PC's normal behavior.",
        (
            Step("Check Task Manager for anything unexpected running.", "2 min", TASK_MANAGER),
            Step("If it happens repeatedly with no obvious cause, run a virus scan.", "5 min", SECURITY_SCAN),
            Step("If this is just a new normal (new app, new workload), click **Retrain baseline** in the "
                 "sidebar so the AI learns it.", "1 min"),
        ),
    ),
}

# Which playbook explains an AI anomaly, based on the metric that's furthest from normal
METRIC_TO_PLAYBOOK = {
    "cpu_percent": "high_cpu", "ram_percent": "high_memory", "swap_percent": "high_memory",
    "process_count": "many_processes", "disk_latency_ms": "disk_slow", "cpu_freq_mhz": "throttling",
    "cpu_temp_c": "overheating", "gpu_temp_c": "overheating", "drive_temp_c": "overheating",
    "fan_rpm": "fan_problem",
}
EVENT_TO_PLAYBOOK = {
    "Hardware error": "hardware_error", "Disk error": "disk_errors", "Disk retry": "disk_errors",
    "Disk reset": "disk_errors", "File system corruption": "disk_errors", "Blue screen": "blue_screen",
    "Unexpected shutdown": "unexpected_shutdown", "CPU throttled": "throttling",
    "Graphics driver reset": "gpu_reset", "Low memory": "low_memory_event",
}


# ---------------------------------------------------------------- tailoring to this PC
def maker_steps(key: str, maker: str, drive_names: list[str]) -> list[Step]:
    """Steps that name the right vendor tool for this PC's manufacturer / drive brand."""
    m = (maker or "").lower()
    steps = []
    if key == "battery_worn":
        tips = {
            "hp": "HP: restart, press **F10** for BIOS → Advanced → **Adaptive Battery Optimizer** / "
                  "Battery Health Manager → *Maximize my battery health*.",
            "dell": "Dell: open **Dell Power Manager / Dell Optimizer** → Battery → *Primarily AC use*.",
            "lenovo": "Lenovo: open **Lenovo Vantage** → Power → turn on **Conservation mode**.",
            "asus": "ASUS: open **MyASUS** → Customization → **Battery Health Charging** → Balanced (80%).",
            "acer": "Acer: open **Acer Care Center** → turn on **Battery charge limit**.",
            "microsoft": "Surface: open the **Surface app** → Battery → turn on **Smart charging**.",
            "msi": "MSI: open **MSI Center** → **Battery Master** → Balanced.",
        }
        tip = next((v for k, v in tips.items() if k in m), None)
        if tip:
            steps.append(Step(tip, "5 min"))
    if key in ("hardware_error", "fan_problem", "unexpected_shutdown", "overheating", "throttling",
               "blue_screen", "disk_errors"):
        diag = {
            "hp": "HP: open **HP Support Assistant** for BIOS/driver updates, and run **HP PC Hardware "
                  "Diagnostics** (press **F2** while starting the PC) for a full hardware test.",
            "dell": "Dell: run **SupportAssist** for updates, and the ePSA test (press **F12** at startup → Diagnostics).",
            "lenovo": "Lenovo: use **Lenovo Vantage** for updates and **Lenovo Diagnostics** for a hardware test.",
            "asus": "ASUS: use **MyASUS** → System Diagnosis and Live Update.",
            "acer": "Acer: use **Acer Care Center** for updates and checkups.",
        }
        tip = next((v for k, v in diag.items() if k in m), None)
        if tip:
            steps.append(Step(tip, "15 min"))
    if key in ("disk_slow", "disk_errors", "ssd_wear"):
        tools = {"wd": "WD Dashboard", "western digital": "WD Dashboard", "sandisk": "WD Dashboard",
                 "samsung": "Samsung Magician", "crucial": "Crucial Storage Executive",
                 "micron": "Crucial Storage Executive", "kingston": "Kingston SSD Manager",
                 "intel": "Solidigm Storage Tool", "solidigm": "Solidigm Storage Tool", "sk hynix": "SK hynix Drive Manager",
                 "seagate": "SeaTools"}
        for name in drive_names:
            tool = next((v for k, v in tools.items() if name.lower().startswith(k)), None)
            if tool:
                steps.append(Step(f"Your drive ({name}) is supported by **{tool}**: use it to check health "
                                  "and update firmware.", "10 min"))
                break
    return steps


# ---------------------------------------------------------------- issue detection
def hardware_issues(*, events: pd.DataFrame, drives: pd.DataFrame, smart: pd.DataFrame, battery,
                    battery_forecast, disk_forecast, free_gb: float, total_gb: float,
                    latency_typical_ms: float | None, latency_limits: tuple[float, float],
                    latency_trend=None, temp_trend=None) -> list[Issue]:
    """Detected + predicted issues from the Hardware health checks."""
    from datetime import datetime
    issues: list[Issue] = []

    # Event log: one issue per playbook, with counts per category
    if not events.empty:
        for key, grp in events.groupby(events.category.map(EVENT_TO_PLAYBOOK)):
            counts = grp.category.value_counts()
            sev = "critical" if (grp.severity == "critical").any() else "warning"
            last = grp.time.max()
            ev = ", ".join(f"{n}× {c.lower()}" for c, n in counts.items())
            issues.append(Issue(key, sev, PLAYBOOKS[key].title, f"{ev} in the last 90 days (latest {last:%b %d}).",))

    # Drives
    if not drives.empty:
        for _, d in drives[drives["health"] != "Healthy"].iterrows():
            issues.append(Issue("drive_failing", "critical", PLAYBOOKS["drive_failing"].title,
                                f"Windows reports {d.drive} as {d.health} ({d.status})."))
    if not smart.empty and "life_left_percent" in smart:
        for _, d in smart[smart.life_left_percent < 20].iterrows():
            issues.append(Issue("ssd_wear", "warning" if d.life_left_percent >= 10 else "critical",
                                PLAYBOOKS["ssd_wear"].title, f"{d.drive} has {d.life_left_percent:.0f}% life left."))
    if latency_typical_ms is not None:
        warn, crit = latency_limits
        if latency_typical_ms >= warn:
            issues.append(Issue("disk_slow", "critical" if latency_typical_ms >= crit else "warning",
                                PLAYBOOKS["disk_slow"].title,
                                f"Typical response time {latency_typical_ms:.1f} ms (healthy: under {warn} ms)."))
    if latency_trend is not None and latency_trend.confident and latency_typical_ms:
        if latency_trend.slope_per_month > 0.5 * latency_typical_ms:
            issues.append(Issue("disk_slow", "warning", PLAYBOOKS["disk_slow"].title,
                                f"Response time is rising {latency_trend.slope_per_month:+.2f} ms per month.",
                                predicted=True))

    # Disk space: now and forecast
    pct_free = 100 * free_gb / total_gb
    if pct_free < 10:
        issues.append(Issue("low_disk_space", "critical" if pct_free < 5 else "warning",
                            PLAYBOOKS["low_disk_space"].title,
                            f"Only {free_gb:.0f} GB free ({pct_free:.0f}% of {total_gb:.0f} GB)."))
    elif disk_forecast and disk_forecast.hits_at and (disk_forecast.hits_at - datetime.now()).days < 180:
        days = (disk_forecast.hits_at - datetime.now()).days
        issues.append(Issue("low_disk_space", "warning" if days < 60 else "info", PLAYBOOKS["low_disk_space"].title,
                            f"Projected to be full in about {max(days, 1)} days ({disk_forecast.hits_at:%b %d}).",
                            predicted=True))
    elif pct_free < 15:
        issues.append(Issue("low_disk_space", "info", PLAYBOOKS["low_disk_space"].title,
                            f"{free_gb:.0f} GB free ({pct_free:.1f}%). Getting close to the 10% Windows needs "
                            "for updates."))

    # Battery: now and forecast
    if battery is not None:
        h = battery.health_percent
        when = ""
        if battery_forecast and battery_forecast.hits_at:
            when = f" Projected to reach 70% around {battery_forecast.hits_at:%b %Y}."
        if h < 70:
            issues.append(Issue("battery_worn", "warning", "Replace the battery soon",
                                f"Battery holds {h:.0f}% of its original charge."))
        elif h < 90:
            issues.append(Issue("battery_worn", "info", PLAYBOOKS["battery_worn"].title,
                                f"Battery holds {h:.0f}% of its original charge.{when}", predicted=bool(when)))

    # Temperature trend
    if temp_trend is not None and temp_trend.confident and temp_trend.slope_per_month > 2:
        issues.append(Issue("overheating", "warning", PLAYBOOKS["overheating"].title,
                            f"CPU temperature is rising {temp_trend.slope_per_month:+.1f} °C per month; "
                            "dust buildup is the usual cause.", predicted=True))
    return merge(issues)


def live_issues(cur: pd.Series, anomaly_reasons: pd.Series | None, temp_limits: dict) -> list[Issue]:
    """Issues from the latest live reading (My PC page)."""
    issues: list[Issue] = []
    if cur.get("ram_percent", 0) >= 90:
        issues.append(Issue("high_memory", "warning", PLAYBOOKS["high_memory"].title,
                            f"Memory is {cur.ram_percent:.0f}% full."))
    if cur.get("disk_used_percent", 0) >= 90:
        issues.append(Issue("low_disk_space", "warning", PLAYBOOKS["low_disk_space"].title,
                            f"System drive is {cur.disk_used_percent:.0f}% full."))
    if pd.notna(cur.get("battery_percent")) and cur.battery_percent < 20 and cur.get("power_plugged") == 0:
        issues.append(Issue("battery_low_charge", "warning", PLAYBOOKS["battery_low_charge"].title,
                            f"Battery at {cur.battery_percent:.0f}% and unplugged."))
    for m, (warn, crit) in temp_limits.items():
        t = cur.get(m)
        if pd.notna(t) and t >= warn:
            issues.append(Issue("overheating", "critical" if t >= crit else "warning",
                                PLAYBOOKS["overheating"].title, f"{m.split('_')[0].upper()} temperature is {t:.0f} °C."))
    if anomaly_reasons is not None and len(anomaly_reasons):
        top = anomaly_reasons.index[0]
        key = METRIC_TO_PLAYBOOK.get(top, "unusual_behavior")
        from pc_monitor import METRICS
        issues.append(Issue(key, "warning", PLAYBOOKS[key].title,
                            f"The AI flagged unusual behavior; the biggest change is in "
                            f"{METRICS.get(top, top).split(' (')[0].lower()}."))
    return merge(issues)


def merge(issues: list[Issue]) -> list[Issue]:
    """One card per playbook: keep the most severe, combine the evidence."""
    by_key: dict[str, Issue] = {}
    for i in issues:
        if i.key not in by_key:
            by_key[i.key] = i
            continue
        cur = by_key[i.key]
        if SEVERITY_ORDER[i.severity] < SEVERITY_ORDER[cur.severity]:
            cur.severity, cur.headline = i.severity, i.headline
        cur.evidence += " " + i.evidence
        cur.predicted = cur.predicted and i.predicted
    return sorted(by_key.values(), key=lambda i: (SEVERITY_ORDER[i.severity], i.predicted,
                                                  PRIORITY.index(i.key) if i.key in PRIORITY else 99))
