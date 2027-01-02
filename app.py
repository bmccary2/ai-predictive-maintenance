"""Streamlit dashboard for AI predictive maintenance.

Run: streamlit run app.py
"""
import json
import os
import sys
from pathlib import Path

# All data/model paths are relative to the project folder, wherever the app is started from
os.chdir(Path(__file__).resolve().parent)

import joblib
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from features import SENSORS, build_features
from style import page_glow, palette, plotly_frame
from widgets import floor_data, opening, plant_floor, replay_opening, strip_charts

st.set_page_config(page_title="Predictive Maintenance", page_icon=":material/mode_fan:", layout="wide")
st.logo("assets/logo.svg", icon_image="assets/mark.svg", size="large")
C = palette()  # chart colors for the viewer's light/dark mode
page_glow()
opening()

MODELS = Path("models")
DATA = Path("data/sensor_data.csv")
SENSOR_LABELS = {"temperature": "Temperature (°C)", "vibration": "Vibration (mm/s)", "pressure": "Pressure (psi)",
                 "rpm": "Speed (rpm)", "power": "Power (kW)"}
RISK_HIGH, RISK_MED = 0.6, 0.3


@st.cache_resource(show_spinner="Loading maintenance models…")
def load_models():
    clf = joblib.load(MODELS / "failure_classifier.joblib")
    iso = joblib.load(MODELS / "anomaly_detector.joblib")
    metrics = json.loads((MODELS / "metrics.json").read_text())
    return clf, iso, metrics


@st.cache_data(show_spinner="Analyzing sensor history…")
def score(df: pd.DataFrame) -> pd.DataFrame:
    clf, iso, _ = load_models()
    df = build_features(df)
    df["risk"] = clf["model"].predict_proba(df[clf["features"]])[:, 1]
    df["anomaly_score"] = -iso["model"].decision_function(df[iso["features"]])
    df["anomaly"] = iso["model"].predict(df[iso["features"]]) == -1
    # Smooth risk a bit so single noisy hours don't flip alerts
    df["risk_smooth"] = df.groupby("machine_id")["risk"].transform(
        lambda x: x.rolling(3, min_periods=1).mean()
    )
    return df


FEATURE_SUFFIXES = {"vs_baseline": "vs. its normal", "delta_24h": "change over 24h"}


def feature_label(name: str) -> str:
    """'vibration_mean_6h' -> 'Vibration, 6h average'."""
    sensor, _, rest = name.partition("_")
    sensor = SENSOR_LABELS.get(sensor, sensor).split(" (")[0]
    if not rest:
        return sensor
    if rest in FEATURE_SUFFIXES:
        return f"{sensor} {FEATURE_SUFFIXES[rest]}"
    kind, _, window = rest.partition("_")
    kind = {"mean": "average", "std": "variability"}.get(kind, kind)
    return f"{sensor}, {window} {kind}".replace(" ,", ",")


def status_of(risk: float) -> str:
    return "Critical" if risk >= RISK_HIGH else "Warning" if risk >= RISK_MED else "Healthy"


# ---------------- First run: create demo data + train models ----------------
if not (MODELS / "failure_classifier.joblib").exists() or not DATA.exists():
    with st.status("First-time setup: creating demo data and training the AI models (about a minute)...",
                   expanded=True) as status:
        import generate_data
        import train

        if not DATA.exists():
            st.write("Simulating sensor data for 30 machines...")
            DATA.parent.mkdir(parents=True, exist_ok=True)
            generate_data.generate().to_csv(DATA, index=False)
        st.write("Training the failure predictor and anomaly detector...")
        train.main()
        status.update(label="Setup complete", state="complete", expanded=False)
    st.cache_resource.clear()

clf, iso, metrics = load_models()

IS_WINDOWS = sys.platform == "win32"
SENSOR_SPECS = [
    {"key": "temperature", "name": "Temperature", "unit": "°C", "digits": 1},
    {"key": "vibration", "name": "Vibration", "unit": "mm/s", "digits": 1},
    {"key": "pressure", "name": "Pressure", "unit": "psi", "digits": 0},
    {"key": "rpm", "name": "Speed", "unit": "rpm", "digits": 0},
    {"key": "power", "name": "Power", "unit": "kW", "digits": 1},
]
# Where the machine drawing shows each sensor
PARTS = {
    "temperature": "Temperature is read on the motor casing.",
    "vibration": "Vibration is read at the bearing between motor and pump.",
    "pressure": "Pressure is read in the pump housing.",
    "rpm": "Speed is read on the shaft.",
    "power": "Power is read at the motor's terminal box.",
}


# ---------------- Fleet ----------------
def fleet():
    data = floor_data(scored, SENSOR_SPECS, RISK_MED, RISK_HIGH)
    stops = pd.to_datetime(data["times"], unit="ms")

    def set_now(i):
        st.session_state.replay = stops[int(i)]

    chosen = plant_floor(data, now=int(stops.searchsorted(now, side="right")) - 1, on_now=set_now)
    if chosen:
        st.session_state.machine = chosen
        st.switch_page(machine_page)

    with st.container(horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"):
        st.subheader(f"Readings at {now:%b} {now.day}, {now:%H:%M}", anchor=False, width="content")
        wanted = st.segmented_control("Show", ["All", "Critical", "Warning", "Healthy"], default="All",
                                      label_visibility="collapsed", key="risk_filter")
    rows = latest if wanted in (None, "All") else latest[latest.status == wanted]
    if rows.empty:
        st.caption(f"No machines are {wanted.lower()} at this hour.")
        return
    table = rows.sort_values("risk_smooth", ascending=False)[["status", "risk_smooth", "anomaly", *SENSORS]]
    table = table.assign(risk_smooth=table.risk_smooth * 100, anomaly=table.anomaly.map({True: "Unusual", False: ""}))
    table.index.name = "Machine"
    ink = {"Healthy": C.SOFT, "Warning": C.CAUTION, "Critical": C.DANGER}
    if st.context.theme.type == "light":
        ink["Warning"] = "#7A5600"  # the fill yellow is too pale for text on a light page
    st.dataframe(
        table.style.map(lambda s: f"color: {ink[s]}", subset=["status"]),
        height="content" if len(table) < 12 else 460,
        column_config={
            "status": st.column_config.TextColumn(
                "Status", help=f"Warning starts at {RISK_MED:.0%} failure risk, critical at {RISK_HIGH:.0%}."),
            "risk_smooth": st.column_config.NumberColumn("Risk, next 24 h", format="%.0f%%"),
            "anomaly": st.column_config.TextColumn("Pattern", help="Set by the anomaly detector, not the risk model."),
            **{s: st.column_config.NumberColumn(SENSOR_LABELS[s], format="%.1f") for s in SENSORS},
        },
        alt="Machines ranked by failure risk with current sensor readings",
    )


# ---------------- Machine ----------------
def machine():
    ids = latest.sort_values("risk_smooth", ascending=False).index.tolist()
    names = [str(i) for i in ids]
    before = st.session_state.get("machine")
    title = st.empty()
    with st.container(horizontal=True, vertical_alignment="bottom"):
        mid = st.selectbox("Machine", ids, index=names.index(before) if before in names else 0, width=180)
        spans = {"3 days": 3, "7 days": 7, "14 days": 14, "30 days": 30}
        span = st.segmented_control("History", list(spans), default="7 days")
    st.session_state.machine = str(mid)
    m = view[(view.machine_id == mid) & (view.timestamp > now - pd.Timedelta(days=spans[span or "7 days"]))]
    risk = latest.loc[mid].risk_smooth
    title.title(f"{mid} is likely to fail within a day" if risk >= RISK_HIGH
                else f"{mid} is drifting. Plan an inspection" if risk >= RISK_MED else f"{mid} is running normally",
                anchor=False)

    usual = scored[scored.machine_id == mid][SENSORS].median()
    rows = [{"key": "risk", "name": "Failure risk, next 24 h", "unit": "%", "digits": 0, "values": m.risk_smooth * 100,
             "min": 0, "max": 100, "tall": True, "area": True,
             "limits": [{"at": RISK_HIGH * 100, "label": "Act now", "color": "danger"},
                        {"at": RISK_MED * 100, "label": "Inspect", "color": "caution"}]}]
    rows += [{**s, "values": m[s["key"]], "usual": float(usual[s["key"]]), "flags": True} for s in SENSOR_SPECS]
    strip_charts(
        m.timestamp, rows, key="machine_strips", chart_id=f"{mid}-{span}-{now}",
        flags=[i for i, odd in enumerate(m.anomaly) if odd],
        help="Move across the charts to read every sensor at one moment. Drag to zoom. "
             "Yellow ticks are readings the anomaly detector flagged.",
        machine={"parts": PARTS, "warn": RISK_MED, "high": RISK_HIGH,
                 "note": "The drawing runs at the speed and shake of the moment you point at. "
                         "Point at a part to find its chart."},
    )
    st.caption(f"History ends at {now:%b} {now.day}, {now:%H:%M}, the time set on the Fleet page.")

    if "fault_type" in m.columns and (m.fault_type != "none").any():
        fault = m.fault_type[m.fault_type != "none"].iloc[-1].replace("_", " ")
        with st.expander("Check the answer (this machine is simulated, so the real fault is known)"):
            st.write(f"The simulator gave {mid} this fault: {fault}.")


# ---------------- Model ----------------
@st.cache_data(show_spinner=False)
def held_out(scored: pd.DataFrame, machines: list[str]):
    """Known failures on machines the model never trained on: the 24 hourly risks before each, plus calm hours."""
    t = scored[scored.machine_id.isin(machines)].sort_values(["machine_id", "timestamp"])
    soon = t.failure_soon.fillna(0).astype(bool)
    run = (soon != soon.groupby(t.machine_id).shift()).cumsum()
    failures = [(g.machine_id.iloc[0], g.timestamp.iloc[-1], g.risk_smooth.to_numpy())
                for _, g in t[soon].groupby(run[soon])]
    return failures, t[["machine_id", "risk_smooth"]].assign(soon=soon)


@st.fragment
def sensitivity():
    names = metrics["test_machines"]
    if "failure_soon" not in scored or not set(names) <= set(scored.machine_id):
        st.caption("This needs the demo data, where every failure is known. Remove the uploaded CSV to use it.")
        return
    failures, hours = held_out(scored, names)
    level = st.slider("Raise an alert when risk reaches", 5, 95, int(RISK_HIGH * 100), step=5, format="%d%%") / 100

    notice = [len(r) - int((r >= level).argmax()) if (r >= level).any() else 0 for _, _, r in failures]
    alert = hours.risk_smooth >= level
    run = ((alert != alert.shift()) | (hours.machine_id != hours.machine_id.shift())).cumsum()
    false_alarms = int((~hours.soon[alert].groupby(run[alert]).any()).sum())
    caught = sum(n > 0 for n in notice)
    typical = f"{pd.Series([n for n in notice if n]).median():.0f} hours" if caught else "none"
    with st.container(horizontal=True, gap="large"):
        st.metric("Failures caught", f"{caught} of {len(failures)}", width="content")
        st.metric("Typical notice", typical, width="content",
                  help="Hours between the first alert and the failure, counted within the last 24 hours.")
        st.metric("False alarms", false_alarms, width="content",
                  help=f"Alerts with no failure in the next 24 hours, on {len(names)} machines over the whole record.")

    labels = [f"{mid}, {when:%b} {when.day}" for mid, when, _ in failures]
    fig = go.Figure(go.Bar(
        x=notice, y=labels, orientation="h", marker_color=C.ACCENT, width=0.55,
        text=[f"{n} h" if n else "missed" for n in notice], textposition="outside", cliponaxis=False,
        textfont=dict(color=C.INK), hovertemplate="%{y}: %{x} hours of notice<extra></extra>"))
    plotly_frame(fig, height=34 * len(failures) + 50)
    fig.update_layout(margin=dict(l=0, r=40, t=10, b=0), transition=dict(duration=250))
    fig.update_xaxes(range=[0, 25], tickvals=[0, 6, 12, 18, 24], title="Hours of notice before the failure")
    fig.update_yaxes(autorange="reversed")
    st.plotly_chart(fig, key="notice", alt="Hours of notice before each held-out failure at this alert level",
                    config={"displayModeBar": False})


def model():
    st.title("How early does the model notice?", anchor=False)
    st.markdown(f"These are the simulated failures on {len(metrics['test_machines'])} machines kept out of training. "
                "Move the slider: a lower alert level gives more notice and more false alarms.")
    sensitivity()

    left, right = st.columns([3, 2], gap="large")
    with left:
        st.subheader("What it pays attention to", anchor=False)
        imp = pd.Series(metrics["top_features"]).sort_values().tail(10)
        imp.index = imp.index.map(feature_label)
        fig = go.Figure(go.Bar(x=imp.values, y=imp.index, orientation="h", marker_color=C.SOFT, width=0.55,
                               hovertemplate="%{y}: %{x:.1%} of the decision<extra></extra>"))
        plotly_frame(fig, height=370)
        fig.update_xaxes(tickformat=".0%", title="Share of the model's decision")
        st.plotly_chart(fig, alt="Ten most important model inputs", config={"displayModeBar": False})
    with right:
        st.subheader("How it works", anchor=False)
        st.markdown(f"""
A random forest estimates the chance that a machine fails in the next 24 hours. It reads the five
sensors, their recent averages and swings, and how far each has moved from that machine's own normal.

A second model, an isolation forest, has only seen healthy machines. It flags any pattern it doesn't
recognize, so it can catch a fault nobody has labeled.

On the held-out machines the risk score has a ROC-AUC of {metrics['roc_auc']:.3f} and a PR-AUC of
{metrics['pr_auc']:.3f}. A perfect score is 1.
""")


# ---------------- Navigation ----------------
machine_page = st.Page(machine, title="Machine", url_path="machine")
pages = {"Plant": [st.Page(fleet, title="Fleet", default=True), machine_page,
                   st.Page(model, title="Model", url_path="model")]}
pc_pages = []
if IS_WINDOWS:
    from hw_page import render as hardware
    from pc_page import render as pc
    pc_pages = [st.Page(pc, title="My PC", url_path="pc"), st.Page(hardware, title="Hardware", url_path="hardware")]
    pages["This computer"] = pc_pages

page = st.navigation(pages, expanded=True)
if page in pc_pages:
    page.run()
    replay_opening()
    st.stop()

# Keep the upload in the entry point so it persists across the plant pages.
with st.sidebar.expander("Use your own sensor data"):
    uploaded = st.file_uploader("Sensor CSV", type="csv", help="Columns: machine_id, timestamp, " + ", ".join(SENSORS))
if uploaded:
    raw = pd.read_csv(uploaded, parse_dates=["timestamp"])
    missing = {"machine_id", "timestamp", *SENSORS} - set(raw.columns)
    if missing:
        st.sidebar.error(f"Missing columns: {', '.join(sorted(missing))}")
        st.stop()
else:
    raw = pd.read_csv(DATA, parse_dates=["timestamp"])

scored = score(raw)
scored["anomaly_flag"] = scored["anomaly"].astype(int)
# Open on the moment with the most fleet-wide risk; after that, keep the time picked on the Fleet page.
now = st.session_state.get("replay")
if now is None or not scored.timestamp.min() <= now <= scored.timestamp.max():
    now = scored.groupby("timestamp")["risk_smooth"].sum().idxmax()
now = pd.Timestamp(now)
view = scored[scored["timestamp"] <= now]
latest = view.sort_values("timestamp").groupby("machine_id").tail(1).set_index("machine_id")
latest["status"] = latest["risk_smooth"].apply(status_of)

page.run()
replay_opening()
