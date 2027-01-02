# AI Predictive Maintenance

Detects abnormal machine behavior and predicts failures **24 hours ahead** from temperature,
vibration, pressure, RPM, and power data. Built with Python, scikit-learn, pandas, and Streamlit.

## Quick start

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe generate_data.py     # synthetic data for 30 machines x 60 days
.\.venv\Scripts\python.exe train.py             # trains + evaluates both models
.\.venv\Scripts\python.exe -m streamlit run app.py
```

## How it works

| File | Purpose |
|---|---|
| `generate_data.py` | Simulates hourly sensor data with daily load cycles and three fault types (bearing wear, overheating, pressure leak) that degrade gradually before a failure. |
| `features.py` | Rolling means/std (6h, 24h), 24h trend, and deviation from each machine's own baseline. |
| `train.py` | **Random Forest** predicts "failure within 24h"; **Isolation Forest** (trained on healthy data only) flags any anomaly. Evaluated on machines held out from training. |
| `app.py` | Dashboard pages: Fleet (a plant floor you can replay through time), Machine (linked sensor charts) and Model (try different alert levels against known failures). |
| `widgets.py`, `web/` | The interactive plant floor and strip charts (Streamlit custom components, plain JavaScript), and the 3D circuit board opening (WebGL2, skippable, off when Windows reduces animations). |

## Results (held-out machines)

- ROC-AUC **0.997**, PR-AUC **0.89**
- 87% precision / 73% recall on the "fails within 24h" class
- Anomaly detector flags 69% of at-risk hours vs. 1.6% of healthy hours

## Monitor your own computer

Pick **My PC** in the sidebar. The top of the page lists your PC's processor, graphics, memory, and storage. While the dashboard is running, a background thread samples
CPU load, memory, swap, disk and network throughput, process count, CPU clock, disk space, and
battery every 5 seconds into `data/pc_metrics_v2.csv` (`pc_monitor.py`).

After ~5 minutes it learns a baseline of *your* PC's normal behavior and from then on shows a
0–100 health score (below 50 = unusual), flags unusual moments, and explains which metrics are off.
The baseline relearns automatically each time history doubles, up to ~24 hours of data.

Two detectors are combined:
- **Isolation Forest**: unusual *combinations* of readings.
- **Robust range check**: a reading far above anything in the baseline. Only *higher* counts for
  load/usage/temperature; CPU clock and fan speed count in both directions (throttling, failing fan).
  Network traffic is excluded from this check since it reflects your activity, not machine health.

### Temperatures and fan speed

Windows blocks normal programs from reading temperature sensors, so this uses
[LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) (free, open source):

1. Download the latest release ZIP from its GitHub *Releases* page and unzip it.
2. Right-click `LibreHardwareMonitor.exe` → **Run as administrator**.
3. **Options → Remote Web Server → Run** (keep port 8085).

The dashboard then collects CPU, GPU, and drive temperature plus fan speed, alerts on hot readings,
and adds them to the AI baseline automatically once 5 minutes of readings exist.
Use a different address with the `LHM_URL` environment variable.

To keep logging without the dashboard open: `.\.venv\Scripts\python.exe pc_monitor.py`
(don't run it at the same time as the dashboard, or rows get duplicated).

## Hardware health

Pick **Hardware** in the sidebar (`hw_page.py`, `hw_health.py`). No admin rights needed.

| Tab | What it checks | Source |
|---|---|---|
| **Error log** | Last 90 days of real hardware problems: WHEA hardware errors (CPU/memory/PCIe), disk bad blocks and controller resets, file system corruption, blue screens, unexpected shutdowns, CPU throttling, graphics driver resets, low memory | Windows System event log, each rule pinned to the reporting component (event IDs alone are reused by unrelated parts of Windows) |
| **Drive** | Windows' drive health status; disk response time (a failing drive often slows down before it errors); SSD wear %, spare blocks, and data written when LibreHardwareMonitor is running | Storage Management API, Windows performance counters (`win_perf.py`), LibreHardwareMonitor |
| **Battery** | Capacity now vs. new, with the full history and a projection to 70% | `powercfg /batteryreport` |
| **Forecasts** | When the battery reaches 70%, when the system drive fills up (needs 1 day of history), and CPU temperature / disk response time trends (need 3 days) | Linear trend fits over collected history |

The dashboard only accepts connections from this computer (`.streamlit/config.toml`).

## Suggested fixes

Whenever an issue is detected *or predicted*, both PC pages show **Suggested fixes** cards
(`fixes.py`, `fix_ui.py`). Each card says what was found, why it matters, and gives steps ordered
from quickest to most involved, with buttons that open the right Windows tool (Storage settings,
Disk Cleanup, Task Manager, Windows Update, Memory Diagnostic, Reliability Monitor, ...).
Buttons only *open* tools; nothing is changed or deleted automatically.

- **Labels:** *Act now* (critical), *Fix soon* (warning), *Prevent* (early care), *Predicted* (from a forecast).
- **Order:** cards are sorted by severity, then by risk to your data (drive problems first).
- **Tailored tips:** steps name the right vendor tools for your PC's maker (e.g. HP Support Assistant,
  F2 hardware diagnostics, BIOS battery-care setting) and your SSD's brand (e.g. WD Dashboard).
- **Live page:** an AI-flagged anomaly only gets a fix card if it persists for ~30 seconds,
  and the card targets the metric that changed most (CPU → find the process, temperature → cooling, ...).

## Using real data

Upload a CSV in the sidebar with columns `machine_id, timestamp, temperature, vibration, pressure, rpm, power`.
To retrain on real data, add a `failure_soon` (0/1) and `fault_type` column and replace `data/sensor_data.csv`.
