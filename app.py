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

st.set_page_config(page_title="Predictive Maintenance", page_icon="🛠️", layout="wide")

MODELS = Path("models")
DATA = Path("data/sensor_data.csv")
UNITS = {"temperature": "°C", "vibration": "mm/s", "pressure": "psi", "rpm": "rpm", "power": "kW"}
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


def status_of(risk: float) -> str:
    return "🔴 Critical" if risk >= RISK_HIGH else "🟡 Warning" if risk >= RISK_MED else "🟢 Healthy"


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
st.sidebar.title("🛠️ Predictive Maintenance")
page = st.sidebar.radio(
    "View", ["Fleet overview", "Machine detail", "Model insights", *(PC_PAGES if IS_WINDOWS else [])]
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
    st.title("Fleet overview")
    st.caption(f"As of {pd.Timestamp(now):%Y-%m-%d %H:%M}")

    n = len(latest)
    crit = (latest.risk_smooth >= RISK_HIGH).sum()
    warn = ((latest.risk_smooth >= RISK_MED) & (latest.risk_smooth < RISK_HIGH)).sum()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Machines", n)
    c2.metric("🟢 Healthy", n - crit - warn)
    c3.metric("🟡 Warning", warn)
    c4.metric("🔴 Critical", crit)

    st.subheader("Machines ranked by failure risk")
    table = latest.sort_values("risk_smooth", ascending=False)[
        ["status", "risk_smooth", "anomaly", *SENSORS]
    ].rename(columns={"risk_smooth": "risk (24h)", "anomaly": "anomalous now"})
    st.dataframe(
        table,
        width="stretch",
        column_config={
            "risk (24h)": st.column_config.ProgressColumn(
                "Failure risk (next 24h)", min_value=0, max_value=1, format="percent"
            ),
            **{s: st.column_config.NumberColumn(f"{s} ({UNITS[s]})", format="%.1f") for s in SENSORS},
        },
    )

    st.subheader("Risk heatmap (last 7 days)")
    recent = view[view["timestamp"] > pd.Timestamp(now) - pd.Timedelta(days=7)]
    pivot = recent.pivot_table(index="machine_id", columns="timestamp", values="risk_smooth")
    pivot = pivot.loc[latest.sort_values("risk_smooth", ascending=False).index]
    fig = go.Figure(go.Heatmap(
        z=pivot.values, x=pivot.columns, y=pivot.index,
        colorscale=[[0, "#1a9850"], [0.3, "#fee08b"], [0.6, "#f46d43"], [1, "#a50026"]],
        zmin=0, zmax=1, colorbar=dict(title="Risk"),
    ))
    fig.update_layout(height=max(300, 22 * len(pivot)), margin=dict(l=0, r=0, t=10, b=0))
    st.plotly_chart(fig, width="stretch")

# ---------------- Machine detail ----------------
elif page == "Machine detail":
    ids = latest.sort_values("risk_smooth", ascending=False).index.tolist()
    mid = st.sidebar.selectbox("Machine", ids)
    days = st.sidebar.slider("History (days)", 1, 30, 7)
    m = view[(view.machine_id == mid) & (view.timestamp > pd.Timestamp(now) - pd.Timedelta(days=days))]
    cur = latest.loc[mid]

    st.title(f"Machine {mid}")
    c1, c2, c3 = st.columns(3)
    c1.metric("Status", cur.status)
    c2.metric("Failure risk (24h)", f"{cur.risk_smooth:.0%}")
    c3.metric("Anomaly score", f"{cur.anomaly_score:.3f}", "anomalous" if cur.anomaly else "normal",
              delta_color="inverse" if cur.anomaly else "off")

    if cur.risk_smooth >= RISK_HIGH:
        st.error("High probability of failure within 24 hours. Schedule maintenance now.")
    elif cur.risk_smooth >= RISK_MED:
        st.warning("Degradation detected. Plan an inspection.")

    fig = make_subplots(rows=len(SENSORS) + 1, cols=1, shared_xaxes=True, vertical_spacing=0.025,
                        subplot_titles=["Failure risk"] + [f"{s} ({UNITS[s]})" for s in SENSORS])
    fig.add_trace(go.Scatter(x=m.timestamp, y=m.risk_smooth, fill="tozeroy", name="risk",
                             line=dict(color="#d73027")), row=1, col=1)
    fig.add_hline(y=RISK_HIGH, line_dash="dash", line_color="red", row=1, col=1)
    fig.add_hline(y=RISK_MED, line_dash="dot", line_color="orange", row=1, col=1)
    for i, s in enumerate(SENSORS, start=2):
        fig.add_trace(go.Scatter(x=m.timestamp, y=m[s], name=s, line=dict(width=1.2)), row=i, col=1)
        a = m[m.anomaly]
        fig.add_trace(go.Scatter(x=a.timestamp, y=a[s], mode="markers", name="anomaly",
                                 marker=dict(color="red", size=5), showlegend=(i == 2)), row=i, col=1)
    fig.update_layout(height=180 * (len(SENSORS) + 1), showlegend=False, margin=dict(t=30, b=0))
    fig.update_yaxes(range=[0, 1], row=1, col=1)
    st.plotly_chart(fig, width="stretch")

    if "fault_type" in m.columns and (m.fault_type != "none").any():
        st.info(f"Ground truth (synthetic data): developing fault = **{m.fault_type[m.fault_type != 'none'].iloc[-1]}**")

# ---------------- Model insights ----------------
else:
    st.title("Model insights")
    c1, c2 = st.columns(2)
    c1.metric("ROC-AUC (held-out machines)", f"{metrics['roc_auc']:.3f}")
    c2.metric("PR-AUC (held-out machines)", f"{metrics['pr_auc']:.3f}")
    st.caption("Test machines: " + ", ".join(metrics["test_machines"]))

    st.subheader("Top features driving failure predictions")
    imp = pd.Series(metrics["top_features"]).sort_values()
    fig = go.Figure(go.Bar(x=imp.values, y=imp.index, orientation="h", marker_color="#4575b4"))
    fig.update_layout(height=450, margin=dict(l=0, r=0, t=10, b=0), xaxis_title="Importance")
    st.plotly_chart(fig, width="stretch")

    st.markdown("""
**How it works**
- **Failure classifier** (Random Forest): predicts whether a machine will fail within 24 hours,
  using raw sensor readings plus rolling means, volatility, 24h trends, and deviation from each
  machine's own baseline.
- **Anomaly detector** (Isolation Forest): trained only on healthy operation, so it flags
  *any* unusual behavior — including fault types it has never seen.
- Models are evaluated on machines held out from training to avoid leakage.
""")
