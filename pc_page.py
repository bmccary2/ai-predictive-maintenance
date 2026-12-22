"""'My PC (live)' dashboard page: monitors this computer in real time."""
import pandas as pd
import streamlit as st

import fixes
from style import palette, status_md
from fix_ui import render_fixes
from pc_monitor import (
    INTERVAL_S, LHM_URL, METRICS, MIN_TRAIN_SAMPLES, PC_DATA, SENSOR_METRICS, Collector,
    check_lhm, explain, load_baseline, load_history, needs_retrain, score, train_baseline, typical,
)

WINDOWS = {"15 min": "15min", "1 hour": "1h", "24 hours": "24h", "All": None}
COLLECTOR_VERSION = 3  # bump when the collected columns change so a fresh collector starts
TEMP_LIMITS = {"cpu_temp_c": (80, 90), "gpu_temp_c": (80, 90), "drive_temp_c": (60, 70)}  # warn, critical


@st.cache_resource
def get_collector(version: int) -> Collector:
    """One background collector per server process, shared by all browser tabs."""
    return Collector()


def render():
    get_collector(COLLECTOR_VERSION)

    st.caption(f"THIS COMPUTER · LIVE · EVERY {INTERVAL_S} SECONDS")
    st.title("My PC")
    st.caption(
        "Learns how this computer normally behaves and points out when something is off. "
        f"Readings stay on this PC in `{PC_DATA.as_posix()}`."
    )

    with st.sidebar:
        window = st.segmented_control("Chart window", list(WINDOWS), default="15 min")
        if st.button(":material/model_training: Retrain baseline", width="stretch",
                     help="Re-learn 'normal' from all history collected so far."):
            hist = load_history()
            if len(hist) >= MIN_TRAIN_SAMPLES:
                train_baseline(hist)
                st.toast("Baseline retrained", icon=":material/check:")
            else:
                st.toast(f"Need {MIN_TRAIN_SAMPLES} samples first")

    live(WINDOWS[window or "15 min"])


def temperature_setup():
    with st.expander(":material/thermostat: Add temperature and fan sensors", expanded=False):
        st.markdown(f"""
Windows doesn't let normal programs read temperature sensors, so this uses
**LibreHardwareMonitor**, a free open-source hardware monitor.

1. Download the latest release ZIP from its official GitHub page
   (`github.com/LibreHardwareMonitor/LibreHardwareMonitor` → *Releases*) and unzip it.
2. Right-click `LibreHardwareMonitor.exe` → **Run as administrator** (needed to read the sensors).
3. In its menu choose **Options → Remote Web Server → Run**. Keep the default port **8085**.
4. Leave it running (it can sit minimized in the tray). Readings appear here within ~30 seconds.

The dashboard reads `{LHM_URL}`. To use another address, set the `LHM_URL` environment variable.
""")
        if st.button(":material/sync: Test connection"):
            ok, msg = check_lhm()
            if ok:
                st.success(f"Connected. Found: {msg}", icon=":material/check_circle:")
            else:
                st.error(f"Can't reach LibreHardwareMonitor: {msg}", icon=":material/error:")


@st.fragment(run_every=INTERVAL_S)
def live(window: str | None):
    df = load_history()
    if len(df) < 2:
        st.info("Collecting the first samples... this updates automatically.", icon=":material/hourglass:")
        return

    bundle = load_baseline()
    if bundle is None and len(df) >= MIN_TRAIN_SAMPLES:
        bundle = train_baseline(df)
        st.toast("Learned your PC's normal behavior", icon=":material/psychology:")
    elif bundle is not None and needs_retrain(df, bundle):
        had = set(bundle["features"])
        bundle = train_baseline(df)
        if set(bundle["features"]) - had:
            st.toast("Temperature sensors added to the AI baseline", icon=":material/thermostat:")
        else:
            st.toast(f"Baseline updated with {bundle['n_samples']:,} samples", icon=":material/psychology:")

    if bundle is None:
        st.progress(
            len(df) / MIN_TRAIN_SAMPLES,
            text=f"Learning what's normal for this PC: {len(df)}/{MIN_TRAIN_SAMPLES} samples "
                 f"(~{(MIN_TRAIN_SAMPLES - len(df)) * INTERVAL_S // 60 + 1} min left). "
                 "Use your computer as you normally would.",
        )
        scored = df.assign(anomaly=False, health=float("nan"))
    else:
        scored = score(df, bundle)

    cur = scored.iloc[-1]
    if window:
        scored = scored[scored.timestamp > cur.timestamp - pd.Timedelta(window)]
    sensors_live = df[SENSOR_METRICS].tail(12).notna().any().any()  # any reading in the last minute

    # ---- KPI row ----
    with st.container(horizontal=True):
        if bundle is not None:
            status = "Unusual" if cur.anomaly else "Normal"
            st.metric("Health score", f"{cur.health:.0f}/100", border=True,
                      help="How typical the current behavior is for this PC. Below 50 counts as unusual.")
            st.metric("Status", status_md(status), border=True)
        st.metric("CPU load", f"{cur.cpu_percent:.0f}%", border=True)
        if pd.notna(cur.cpu_temp_c):
            st.metric("CPU temp", f"{cur.cpu_temp_c:.0f} °C", border=True)
        st.metric("Memory used", f"{cur.ram_percent:.0f}%", border=True)
        st.metric("Disk used", f"{cur.disk_used_percent:.0f}%", border=True)
        if pd.notna(cur.battery_percent):
            plug = "plugged in" if cur.power_plugged == 1 else "on battery"
            st.metric("Battery", f"{cur.battery_percent:.0f}%", plug, delta_color="off", delta_arrow="off", border=True)

    if not sensors_live:
        temperature_setup()

    # ---- Alerts ----
    if bundle is not None and cur.anomaly:
        reasons = explain(cur, bundle)
        lines = [f"- **{METRICS[m]}** is {cur[m]:.1f} (typical: {typical(bundle, m):.1f})" for m in reasons.index]
        st.warning("\n".join(lines), title="Unusual behavior detected", icon=":material/warning:")
    # ---- Suggested fixes ----
    # Only suggest fixes for AI-flagged behavior that persists (3 of the last 6 samples, ~30 s),
    # so one odd reading doesn't make cards flicker in and out.
    sustained_reasons = None
    if bundle is not None:
        last = scored.tail(6)
        if last.anomaly.sum() >= 3:
            sustained_reasons = explain(last[last.anomaly].iloc[-1], bundle)
    render_fixes(fixes.live_issues(cur, sustained_reasons, TEMP_LIMITS), key_prefix="pc", expand_first=False)

    # ---- Charts ----
    if bundle is not None:
        st.subheader("Health score over time")
        st.line_chart(scored, x="timestamp", y="health", height=200, y_label="Health", color=palette().HEALTH,
                      x_label="", alt="Health score over time")

    shown = [m for m in METRICS if scored[m].notna().any()]
    st.subheader("Sensors")
    cols = st.columns(3)
    for i, m in enumerate(shown):
        name, _, unit = METRICS[m].partition(" (")
        unit = unit.rstrip(")")
        now_val = scored[m].dropna().iloc[-1]
        digits = 0 if abs(now_val) >= 100 or unit in ("%", "°C") else 1 if abs(now_val) >= 1 else 2
        value = f"{now_val:,.{digits}f}" + ("%" if unit == "%" else f" {unit}" if unit else "")
        normal = None
        if bundle is not None and m in bundle["features"]:
            normal = f"normal ≈ {typical(bundle, m):,.{digits}f}"
        with cols[i % 3], st.container(border=True, gap="small"):
            st.metric(name, value, normal, delta_color="off", delta_arrow="off")
            st.line_chart(scored, x="timestamp", y=m, height=120, x_label="", y_label="",
                          alt=f"{METRICS[m]} over time")

    if bundle is not None:
        anomalies = scored[scored.anomaly]
        st.subheader(f"Unusual moments ({len(anomalies)} in this window)")
        if anomalies.empty:
            st.caption("Nothing unusual in this window.")
        else:
            st.dataframe(
                anomalies.sort_values("timestamp", ascending=False)[["timestamp", "health", *shown]].head(50),
                hide_index=True,
                column_config={"health": st.column_config.NumberColumn("Health", format="%.0f")},
                alt="Recent anomalous samples",
            )
        learned = ", ".join(METRICS[m].split(" (")[0] for m in bundle["features"] if m in SENSOR_METRICS)
        st.caption(
            f"Baseline learned from {bundle['n_samples']:,} samples ({bundle['trained_at']})"
            + (f", including {learned}" if learned else "")
            + ". Retrain after a few hours of normal use for a better baseline."
        )
