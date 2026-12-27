"""'My PC (live)' dashboard page: monitors this computer in real time."""
import pandas as pd
import streamlit as st

import fixes
from fix_ui import render_fixes
from pc_monitor import (
    INTERVAL_S, LHM_URL, METRICS, MIN_TRAIN_SAMPLES, PC_DATA, SENSOR_METRICS, Collector,
    check_lhm, explain, load_baseline, load_history, needs_retrain, score, train_baseline, typical,
)
from specs import show_specs
from widgets import strip_charts

WINDOWS = {"15 min": "15min", "1 hour": "1h", "24 hours": "24h", "All": None}
COLLECTOR_VERSION = 3  # bump when the collected columns change so a fresh collector starts
TEMP_LIMITS = {"cpu_temp_c": (80, 90), "gpu_temp_c": (80, 90), "drive_temp_c": (60, 70)}  # warn, critical


@st.cache_resource
def get_collector(version: int) -> Collector:
    """One background collector per server process, shared by all browser tabs."""
    return Collector()


def render():
    get_collector(COLLECTOR_VERSION)

    with st.sidebar:
        window = st.segmented_control("Show the last", list(WINDOWS), default="15 min")
        if st.button("Relearn what's normal", width="stretch",
                     help="Rebuilds the picture of normal use from everything recorded so far."):
            hist = load_history()
            if len(hist) >= MIN_TRAIN_SAMPLES:
                train_baseline(hist)
                st.toast("Relearned from your full history", icon=":material/check:")
            else:
                st.toast(f"Need {MIN_TRAIN_SAMPLES} samples first")

    live(WINDOWS[window or "15 min"])


def temperature_setup():
    with st.expander("Add temperature and fan readings"):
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
        st.toast("Learned what's normal for this PC", icon=":material/psychology:")
    elif bundle is not None and needs_retrain(df, bundle):
        had = set(bundle["features"])
        bundle = train_baseline(df)
        if set(bundle["features"]) - had:
            st.toast("Temperature readings are now part of normal", icon=":material/thermostat:")
        else:
            st.toast(f"Relearned normal from {bundle['n_samples']:,} samples", icon=":material/psychology:")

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

    # ---- Headline ----
    if bundle is None:
        st.title("Getting to know this PC", anchor=False)
    else:
        st.title("This PC is acting unusually" if cur.anomaly else "This PC is running normally", anchor=False)
    facts = [f"Health is {cur.health:.0f} out of 100."] if bundle is not None else []
    facts.append(f"The disk is {cur.disk_used_percent:.0f}% full.")
    if pd.notna(cur.battery_percent):
        facts.append(f"The battery is at {cur.battery_percent:.0f}% and "
                     + ("plugged in." if cur.power_plugged == 1 else "not plugged in."))
    st.markdown(" ".join(facts))
    show_specs()

    if bundle is not None and cur.anomaly:
        reasons = explain(cur, bundle)
        st.warning("\n".join(f"- {METRICS[m]} is {cur[m]:.1f}, usually {typical(bundle, m):.1f}" for m in reasons.index),
                   title="What's different right now")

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
    shown = [m for m in METRICS if scored[m].notna().any()]
    rows = []
    if bundle is not None:
        rows.append({"key": "health", "name": "Health", "unit": "of 100", "digits": 0, "values": scored.health,
                     "min": 0, "max": 100, "tall": True, "flags": True,
                     "limits": [{"at": 50, "label": "Below this is unusual", "color": "caution"}]})
    for m in shown:
        name, _, unit = METRICS[m].partition(" (")
        top = scored[m].max()
        usual = float(typical(bundle, m)) if bundle is not None and m in bundle["features"] else None
        rows.append({"key": m, "name": name, "unit": unit.rstrip(")"), "values": scored[m], "usual": usual,
                     "digits": 0 if top >= 20 else 1 if top >= 2 else 2, "floor0": m not in ("cpu_freq_mhz", "process_count")})
    strip_charts(scored.timestamp, rows, key="pc_strips", chart_id=f"pc-{window}",
                 flags=[i for i, odd in enumerate(scored.anomaly) if odd],
                 help="Move across the charts to read everything at one moment. Drag to zoom. "
                      "Dotted lines show what's usual for this PC. Time when the dashboard was off is cut short.")
    if not sensors_live:
        temperature_setup()

    if bundle is not None:
        anomalies = scored[scored.anomaly]
        if not anomalies.empty:
            with st.expander(f"List the {len(anomalies)} unusual readings in this window"):
                st.dataframe(
                    anomalies.sort_values("timestamp", ascending=False)[["timestamp", "health", *shown]].head(50),
                    hide_index=True,
                    column_config={"timestamp": st.column_config.DatetimeColumn("Time", format="MMM D, h:mm:ss a"),
                                   "health": st.column_config.NumberColumn("Health", format="%.0f"),
                                   **{m: st.column_config.NumberColumn(METRICS[m], format="%.1f") for m in shown}},
                    alt="Recent unusual samples",
                )
        st.caption(f"Normal was learned from {bundle['n_samples']:,} samples on {pd.Timestamp(bundle['trained_at']):%b %d at %H:%M}. "
                   f"A reading is taken every {INTERVAL_S} seconds and saved to `{PC_DATA.as_posix()}` on this PC.")
