"""Streamlit dashboard for AI predictive maintenance.

Run: streamlit run app.py   (or double-click start.bat on Windows)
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
from plotly.subplots import make_subplots
import streamlit as st

from features import SENSORS, build_features
from style import palette, plotly_frame, status_md

st.set_page_config(page_title="Predictive Maintenance", page_icon=":material/speed:", layout="wide")
st.logo("assets/logo.svg", icon_image="assets/mark.svg", size="large")
C = palette()  # chart colors for the viewer's light/dark mode

MODELS = Path("models")
DATA = Path("data/sensor_data.csv")
SENSOR_LABELS = {"temperature": "Temperature (°C)", "vibration": "Vibration (mm/s)", "pressure": "Pressure (psi)",
                 "rpm": "Speed (rpm)", "power": "Power (kW)"}
RISK_HIGH, RISK_MED = 0.6, 0.3


@st.cache_resource
def load_models():
    clf = joblib.load(MODELS / "failure_classifier.joblib")
    iso = joblib.load(MODELS / "anomaly_detector.joblib")
    metrics = json.loads((MODELS / "metrics.json").read_text())
    return clf, iso, metrics


@st.cache_data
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

# ---------------- Sidebar ----------------
IS_WINDOWS = sys.platform == "win32"
PC_PAGES = ["My PC (live)", "Hardware health"]
NAV_ICONS = {
    "Fleet overview": "factory", "Machine detail": "precision_manufacturing", "Model insights": "insights",
    "My PC (live)": "monitor_heart", "Hardware health": "memory",
}
page = st.sidebar.radio(
    "View", ["Fleet overview", "Machine detail", "Model insights", *(PC_PAGES if IS_WINDOWS else [])],
    format_func=lambda p: f":material/{NAV_ICONS[p]}: {p}", label_visibility="collapsed",
)
if not IS_WINDOWS:
    st.sidebar.caption("The *My PC* and *Hardware health* pages read Windows hardware data, "
                       "so they're only available on Windows.")

if page == "My PC (live)":
    from pc_page import render
    render()
    st.stop()
if page == "Hardware health":
    from hw_page import render
    render()
    st.stop()

uploaded = st.sidebar.file_uploader(
    "Upload sensor CSV (optional)",
    type="csv",
    help="Columns: machine_id, timestamp, " + ", ".join(SENSORS),
)
if uploaded:
    raw = pd.read_csv(uploaded, parse_dates=["timestamp"])
    missing = {"machine_id", "timestamp", *SENSORS} - set(raw.columns)
    if missing:
        st.sidebar.error(f"Missing columns: {', '.join(sorted(missing))}")
        st.stop()
else:
    raw = pd.read_csv(DATA, parse_dates=["timestamp"])

scored = score(raw)
times = sorted(scored["timestamp"].unique())
# Default to the busiest moment (most fleet-wide risk) so the demo opens on something interesting
busiest = scored.groupby("timestamp")["risk_smooth"].sum().idxmax()
now = st.sidebar.select_slider(
    "Simulated current time",
    options=times,
    value=busiest,
    format_func=lambda t: pd.Timestamp(t).strftime("%b %d %H:%M"),
    help="Replay history to see how alerts evolve before a failure.",
)
view = scored[scored["timestamp"] <= now]
latest = view.sort_values("timestamp").groupby("machine_id").tail(1).set_index("machine_id")
latest["status"] = latest["risk_smooth"].apply(status_of)

# ---------------- Fleet overview ----------------
if page == "Fleet overview":
    st.caption(f"DEMO PLANT · 30 SIMULATED MACHINES · {pd.Timestamp(now):%a %d %b %Y, %H:%M}".upper())
    st.title("Fleet overview")

    n = len(latest)
    crit = (latest.risk_smooth >= RISK_HIGH).sum()
    warn = ((latest.risk_smooth >= RISK_MED) & (latest.risk_smooth < RISK_HIGH)).sum()
    with st.container(horizontal=True):
        st.metric("Machines on the floor", n, border=True)
        st.metric("Running normally", f":green[{n - crit - warn}]", border=True)
        st.metric("Need an inspection", f":orange[{warn}]" if warn else 0, border=True,
                  help=f"Failure risk between {RISK_MED:.0%} and {RISK_HIGH:.0%} in the next 24 hours.")
        st.metric("Likely to fail within 24h", f":red[{crit}]" if crit else 0, border=True,
                  help=f"Failure risk of {RISK_HIGH:.0%} or more.")

    if crit:
        worst = latest.sort_values("risk_smooth", ascending=False).head(crit).index
        st.error(f"Schedule maintenance for **{', '.join(worst)}** before the next shift.",
                 title=f"{crit} machine{'s' if crit > 1 else ''} likely to fail", icon=":material/build:")

    st.subheader("Machines by failure risk")
    table = latest.sort_values("risk_smooth", ascending=False)[
        ["status", "risk_smooth", "anomaly", *SENSORS]
    ].rename(columns={"risk_smooth": "risk (24h)", "anomaly": "anomalous now"})
    table["risk (24h)"] *= 100
    table.index.name = "Machine"
    status_colors = {"Healthy": C.OK, "Warning": C.WARN, "Critical": C.CRIT}
    styled = table.style.map(lambda s: f"color: {status_colors[s]}; font-weight: 600", subset=["status"])
    st.dataframe(
        styled,
        width="stretch",
        column_config={
            "status": st.column_config.TextColumn("Status"),
            "risk (24h)": st.column_config.ProgressColumn(
                "Failure risk (next 24h)", min_value=0, max_value=100, format="%.0f%%", color=C.ACCENT
            ),
            "anomalous now": st.column_config.CheckboxColumn("Unusual now"),
            **{s: st.column_config.NumberColumn(SENSOR_LABELS[s], format="%.1f") for s in SENSORS},
        },
        alt="Machines ranked by failure risk with current sensor readings",
    )

    st.subheader("Risk over the last 7 days")
    st.caption("Each row is a machine, highest risk at the top. "
               f"{'Darker' if st.context.theme.type == 'light' else 'Brighter'} means more likely to fail.")
    recent = view[view["timestamp"] > pd.Timestamp(now) - pd.Timedelta(days=7)]
    pivot = recent.pivot_table(index="machine_id", columns="timestamp", values="risk_smooth")
    pivot = pivot.loc[latest.sort_values("risk_smooth", ascending=False).index]
    fig = go.Figure(go.Heatmap(
        z=pivot.values, x=pivot.columns, y=pivot.index, colorscale=C.RISK_SCALE, zmin=0, zmax=1, xgap=0, ygap=2,
        colorbar=dict(title="Risk", tickformat=".0%", thickness=10, outlinewidth=0),
        hovertemplate="%{y}<br>%{x|%b %d %H:%M}<br>Risk %{z:.0%}<extra></extra>",
    ))
    plotly_frame(fig, height=max(300, 22 * len(pivot)))
    fig.update_yaxes(autorange="reversed", gridcolor="rgba(0,0,0,0)")
    st.plotly_chart(fig, width="stretch")

# ---------------- Machine detail ----------------
elif page == "Machine detail":
    ids = latest.sort_values("risk_smooth", ascending=False).index.tolist()
    mid = st.sidebar.selectbox("Machine", ids)
    days = st.sidebar.slider("History (days)", 1, 30, 7)
    m = view[(view.machine_id == mid) & (view.timestamp > pd.Timestamp(now) - pd.Timedelta(days=days))]
    cur = latest.loc[mid]

    st.caption(f"MACHINE DETAIL · LAST {days} DAYS")
    st.title(mid)
    with st.container(horizontal=True):
        st.metric("Status", status_md(cur.status), border=True)
        st.metric("Failure risk (next 24h)", f"{cur.risk_smooth:.0%}", border=True)
        st.metric("Anomaly score", f"{cur.anomaly_score:.3f}", "unusual" if cur.anomaly else "normal",
                  delta_color="inverse" if cur.anomaly else "off", delta_arrow="off", border=True,
                  help="How far current readings are from healthy operation. Above 0 counts as unusual.")

    if cur.risk_smooth >= RISK_HIGH:
        st.error("Likely to fail within 24 hours. Schedule maintenance now.", icon=":material/build:")
    elif cur.risk_smooth >= RISK_MED:
        st.warning("Readings are drifting. Plan an inspection.", icon=":material/search:")

    fig = make_subplots(rows=len(SENSORS) + 1, cols=1, shared_xaxes=True, vertical_spacing=0.035,
                        subplot_titles=["Failure risk"] + [SENSOR_LABELS[s] for s in SENSORS])
    fig.add_trace(go.Scatter(x=m.timestamp, y=m.risk_smooth, fill="tozeroy", name="risk",
                             line=dict(color=C.ACCENT, width=1.5), fillcolor=C.ACCENT_FILL), row=1, col=1)
    fig.add_hline(y=RISK_HIGH, line_dash="dash", line_color=C.CRIT, line_width=1, row=1, col=1)
    fig.add_hline(y=RISK_MED, line_dash="dot", line_color=C.WARN, line_width=1, row=1, col=1)
    a = m[m.anomaly]
    for i, s in enumerate(SENSORS, start=2):
        fig.add_trace(go.Scatter(x=m.timestamp, y=m[s], name=s, line=dict(width=1.2, color=C.INK)), row=i, col=1)
        fig.add_trace(go.Scatter(x=a.timestamp, y=a[s], mode="markers", name="unusual",
                                 marker=dict(color=C.ACCENT, size=6, line=dict(width=1, color=C.BG))),
                      row=i, col=1)
    plotly_frame(fig, height=170 * (len(SENSORS) + 1), showlegend=False)
    fig.update_layout(margin=dict(l=0, r=0, t=30, b=0))
    fig.update_annotations(font=dict(size=13, color=C.MUTED), xanchor="left", x=0)
    fig.update_yaxes(range=[0, 1], tickformat=".0%", row=1, col=1)
    st.plotly_chart(fig, width="stretch")
    st.caption("Blue dots mark readings the anomaly detector flagged as unusual.")

    if "fault_type" in m.columns and (m.fault_type != "none").any():
        fault = m.fault_type[m.fault_type != "none"].iloc[-1].replace("_", " ")
        st.info(f"This simulated machine is developing **{fault}**.", title="Answer key (demo data)",
                icon=":material/fact_check:")

# ---------------- Model insights ----------------
else:
    st.caption("HOW THE MODELS ARE DOING")
    st.title("Model insights")
    with st.container(horizontal=True):
        st.metric("ROC-AUC", f"{metrics['roc_auc']:.3f}", border=True,
                  help="How well the model ranks failing machines above healthy ones (1.0 is perfect).")
        st.metric("PR-AUC", f"{metrics['pr_auc']:.3f}", border=True,
                  help="Precision and recall combined, for the rare at-risk hours (1.0 is perfect).")
    st.caption(f"Scored on {len(metrics['test_machines'])} machines the model never saw in training: "
               + ", ".join(metrics["test_machines"]))

    left, right = st.columns([3, 2], gap="large")
    with left:
        st.subheader("What the failure model looks at")
        imp = pd.Series(metrics["top_features"]).sort_values()
        imp.index = imp.index.map(feature_label)
        colors = [C.MUTED] * (len(imp) - 3) + [C.ACCENT] * min(3, len(imp))
        fig = go.Figure(go.Bar(x=imp.values, y=imp.index, orientation="h", marker_color=colors,
                               hovertemplate="%{y}: %{x:.3f}<extra></extra>"))
        plotly_frame(fig, height=450, xaxis_title="Importance")
        st.plotly_chart(fig, width="stretch")
    with right:
        st.subheader("How it works")
        st.markdown("""
**Failure model** (random forest). Predicts whether a machine will fail in the next 24 hours.
It reads the raw sensors plus rolling averages, how jumpy each signal is, 24-hour trends, and how
far each reading has moved from that machine's own normal.

**Anomaly detector** (isolation forest). Trained only on healthy running, so it flags anything
that doesn't look healthy, including fault types it has never seen.

**Fair testing.** Whole machines are held back from training and used only for scoring, so the
model can't memorize a machine it is later graded on.
""")
