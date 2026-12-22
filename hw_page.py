"""'Hardware health' dashboard page: error log, drive health, battery health, and forecasts."""
from datetime import datetime

import altair as alt
import pandas as pd
import streamlit as st

import fixes
import hw_health as hh
from fix_ui import render_fixes
from pc_monitor import load_history
from pc_page import COLLECTOR_VERSION, get_collector
from style import palette, status_md

EVENT_DAYS = 90
BATTERY_REPLACE_AT = 70  # % of original capacity; a common point where laptop makers suggest replacing
LATENCY_LIMITS_MS = {"SSD": (5, 20), "HDD": (30, 80)}  # (warning, critical) for typical daily response time


# ---------------------------------------------------------------- cached data sources
@st.cache_data(ttl=600, show_spinner="Reading the Windows event log...")
def events() -> pd.DataFrame:
    return hh.read_hardware_events(EVENT_DAYS)


@st.cache_data(ttl=600, show_spinner=False)
def drives() -> pd.DataFrame:
    return hh.read_drives()


@st.cache_data(ttl=60, show_spinner=False)
def drive_smart() -> pd.DataFrame:
    return hh.read_drive_smart()


@st.cache_data(ttl=3600, show_spinner="Reading the battery report...")
def battery() -> hh.BatteryInfo | None:
    return hh.read_battery()


@st.cache_data(ttl=300, show_spinner=False)
def pc_history() -> pd.DataFrame:
    return load_history()


def _when(d: datetime | None) -> str:
    if d is None:
        return "not heading there"
    months = (d - datetime.now()).days / 30.4
    if months <= 0:
        return "now"
    if months < 1:
        return f"~{max(1, round(months * 30.4))} days ({d:%b %d})"
    if months < 24:
        return f"~{months:.0f} months ({d:%b %Y})"
    return f"~{months / 12:.1f} years ({d:%Y})"


# ---------------------------------------------------------------- page
def render():
    get_collector(COLLECTOR_VERSION)  # keep collecting history for the forecasts

    st.caption(f"THIS COMPUTER · LAST {EVENT_DAYS} DAYS OF HARDWARE RECORDS")
    st.title("Hardware health")
    st.caption("Reads Windows' own hardware records for early signs of failure. Nothing leaves this PC.")
    with st.sidebar:
        if st.button(":material/refresh: Re-run checks", width="stretch"):
            st.cache_data.clear()
            st.rerun()

    ev, dr, smart, batt, pc = events(), drives(), drive_smart(), battery(), pc_history()
    media = dr["type"].iloc[0] if not dr.empty and dr["type"].iloc[0] in LATENCY_LIMITS_MS else "SSD"
    b_fc = hh.battery_forecast(batt, BATTERY_REPLACE_AT) if batt else None
    d_fc = hh.disk_space_forecast(pc)
    free_gb, total_gb = hh.disk_free_gb()

    lat = pc[["timestamp", "disk_latency_ms"]].dropna() if "disk_latency_ms" in pc else pd.DataFrame()
    recent_lat = lat[lat.timestamp > lat.timestamp.max() - pd.Timedelta("24h")] if len(lat) >= 12 else None
    _, lat_trend = hh.daily_trend(pc, "disk_latency_ms")
    _, temp_trend = hh.daily_trend(pc, "cpu_temp_c")

    # ---- Detected + predicted issues, each with a fix playbook ----
    issues = fixes.hardware_issues(
        events=ev, drives=dr, smart=smart, battery=batt, battery_forecast=b_fc, disk_forecast=d_fc,
        free_gb=free_gb, total_gb=total_gb,
        latency_typical_ms=recent_lat.disk_latency_ms.median() if recent_lat is not None else None,
        latency_limits=LATENCY_LIMITS_MS[media], latency_trend=lat_trend, temp_trend=temp_trend,
    )

    with st.container(horizontal=True):
        st.metric(f"Hardware events ({EVENT_DAYS}d)", len(ev), border=True,
                  help="Real hardware problems Windows logged: hardware errors, disk errors, blue screens, ...")
        st.metric("Drive status", status_md(dr["health"].iloc[0]) if not dr.empty else "Unknown", border=True)
        if batt:
            st.metric("Battery health", f"{batt.health_percent:.0f}%", border=True,
                      help="Charge it can hold now vs. when new.")
        st.metric("Free disk space", f"{free_gb:.0f} GB", f"{100 * free_gb / total_gb:.0f}% of {total_gb:.0f} GB",
                  delta_color="off", delta_arrow="off", border=True)

    problems = [i for i in issues if i.severity != "info"]
    if not problems:
        st.success("No signs of hardware trouble found.", icon=":material/verified:")
    else:
        n_crit = sum(i.severity == "critical" for i in problems)
        text = f"{len(problems)} issue(s) found" + (f", {n_crit} needing attention now" if n_crit else "") + "."
        (st.error if n_crit else st.warning)(text, icon=":material/warning:")
    render_fixes(issues, key_prefix="hw")

    tab_ev, tab_drive, tab_batt, tab_fc = st.tabs(
        [":material/report: Error log", ":material/hard_drive: Drive", ":material/battery_full: Battery",
         ":material/trending_up: Forecasts"]
    )

    # ---- 1. Error log ----
    with tab_ev:
        if ev.empty:
            st.success(f"No hardware errors in the last {EVENT_DAYS} days.", icon=":material/check_circle:")
        else:
            weekly = (ev.assign(week=ev.time.dt.to_period("W").dt.start_time)
                      .groupby(["week", "category"]).size().rename("events").reset_index())
            st.bar_chart(weekly, x="week", y="events", color="category", height=220, x_label="",
                         alt="Hardware events per week by type")
            st.dataframe(
                ev[["time", "category", "severity", "meaning", "message", "event_id", "source"]],
                hide_index=True, alt="Hardware events from the Windows System log",
                column_config={"time": st.column_config.DatetimeColumn("Time", format="MMM D, YYYY h:mm a"),
                               "message": st.column_config.TextColumn("Windows message", width="large")},
            )
        with st.expander("What's checked"):
            st.table(pd.DataFrame([{"Event": r.category, "Means": r.meaning, "Severity": r.severity}
                                   for r in hh.EVENT_RULES]), hide_index=True)

    # ---- 2. Drive ----
    with tab_drive:
        if dr.empty:
            st.info("Windows didn't report any drives.")
        else:
            st.dataframe(dr, hide_index=True, alt="Physical drives reported by Windows",
                         column_config={"size_gb": st.column_config.NumberColumn("Size (GB)", format="%d")})
        st.subheader("SSD wear")
        if smart.empty:
            st.info("Start LibreHardwareMonitor (see **My PC (live)**) to see SSD wear, spare blocks, and total data "
                    "written. Windows only shares those with administrator tools.", icon=":material/info:")
        else:
            for _, d in smart.iterrows():
                with st.container(horizontal=True):
                    if pd.notna(d.get("life_left_percent")):
                        st.metric(f"{d.drive}: life left", f"{d.life_left_percent:.0f}%", border=True,
                                  help="Share of the drive's rated write endurance still left.")
                    if pd.notna(d.get("spare_percent")):
                        st.metric("Spare blocks", f"{d.spare_percent:.0f}%", border=True,
                                  help="Reserve blocks for replacing worn ones. Below the threshold means failure risk.")
                    if pd.notna(d.get("written_gb")):
                        st.metric("Data written", f"{d.written_gb / 1000:.1f} TB", border=True)
                    if pd.notna(d.get("temp_c")):
                        st.metric("Temperature", f"{d.temp_c:.0f} °C", border=True)

        st.subheader("Response time")
        st.caption("How long the drive takes to answer each read/write. A drive that is starting to fail "
                   "often gets slower before it shows errors.")
        if len(lat) < 12:
            st.info("Collecting response times. Check back in a few minutes.", icon=":material/hourglass:")
        else:
            warn, crit = LATENCY_LIMITS_MS[media]
            recent = lat[lat.timestamp > lat.timestamp.max() - pd.Timedelta("24h")]
            typical_ms = recent.disk_latency_ms.median()
            p95 = recent.disk_latency_ms.quantile(0.95)
            with st.container(horizontal=True):
                st.metric("Typical (24h)", f"{typical_ms:.2f} ms", border=True)
                st.metric("Slowest 5% (24h)", f"{p95:.1f} ms", border=True)
                st.metric("Healthy range", f"under {warn} ms", media, delta_color="off", delta_arrow="off", border=True)
            if typical_ms >= crit:
                st.error(f"Typical response time is very slow for an {media}. Back up and check the drive.")
            elif typical_ms >= warn:
                st.warning(f"Response time is slower than usual for an {media}.")
            per_min = recent.set_index("timestamp").disk_latency_ms.resample("1min").median().dropna().reset_index()
            st.line_chart(per_min, x="timestamp", y="disk_latency_ms", height=200, x_label="",
                          y_label="ms", alt="Disk response time, per-minute median")

    # ---- 3. Battery ----
    with tab_batt:
        if batt is None:
            st.info("No battery found. This looks like a desktop PC.")
        else:
            with st.container(horizontal=True):
                st.metric("Health", f"{batt.health_percent:.0f}%", border=True)
                st.metric("Holds now", f"{batt.full_mwh / 1000:.1f} Wh", border=True)
                st.metric("When new", f"{batt.design_mwh / 1000:.1f} Wh", border=True)
                if batt.cycles:
                    st.metric("Charge cycles", batt.cycles, border=True)
                if b_fc:
                    st.metric(f"Reaches {BATTERY_REPLACE_AT}%", _when(b_fc.hits_at).split(" (")[0], border=True)
            if not batt.history.empty:
                st.altair_chart(_battery_chart(batt, b_fc), alt="Battery capacity over time with projection")
                st.caption(f"Capacity history from Windows' battery report ({len(batt.history)} readings since "
                           f"{batt.history.date.min():%b %Y}). Dashed line: projected trend. "
                           f"Red line: {BATTERY_REPLACE_AT}%, a common point to replace a laptop battery.")

    # ---- 4. Forecasts ----
    with tab_fc:
        span_h = ((pc.timestamp.max() - pc.timestamp.min()).total_seconds() / 3600) if len(pc) > 1 else 0
        st.caption(f"Forecasts fit a trend line through history. This PC has {span_h:.1f} hours of collected "
                   "history so far; it collects whenever the dashboard is running.")

        with st.container(border=True):
            st.markdown("**:material/battery_alert: Battery reaches "
                        f"{BATTERY_REPLACE_AT}% of original capacity**")
            if batt is None:
                st.caption("No battery.")
            elif b_fc is None:
                st.caption("Not enough battery history yet.")
            else:
                st.markdown(f"### {_when(b_fc.hits_at)}")
                st.caption(f"Losing {abs(b_fc.slope_per_month):.2f}% of capacity per month over the last year "
                           f"(fit quality {b_fc.r2:.0%}{'' if b_fc.confident else ', low confidence'}).")

        with st.container(border=True):
            st.markdown("**:material/hard_drive: System drive full**")
            if d_fc is None:
                st.markdown(f"### {free_gb:.0f} GB free now")
                st.caption(f"Needs at least 1 day of collected history to project a trend "
                           f"({min(span_h, 24):.0f}/24 hours so far).")
            else:
                st.markdown(f"### {_when(d_fc.hits_at)}")
                st.caption(f"{free_gb:.0f} GB free; usage changing {d_fc.slope_per_month:+.1f} percentage points "
                           f"per month (fit quality {d_fc.r2:.0%}{'' if d_fc.confident else ', low confidence'}).")

        for col, label, unit, icon in [("cpu_temp_c", "CPU temperature", "°C", "thermostat"),
                                       ("disk_latency_ms", "Disk response time", "ms", "speed")]:
            daily, fc = hh.daily_trend(pc, col)
            with st.container(border=True):
                st.markdown(f"**:material/{icon}: {label} trend**")
                if fc is None:
                    need = "Needs LibreHardwareMonitor and " if col == "cpu_temp_c" and daily.empty else "Needs "
                    st.caption(f"{need}at least 3 days of history ({len(daily)}/3 days so far).")
                    continue
                base = daily.median()
                rising_fast = fc.slope_per_month > (2 if unit == "°C" else 0.5 * base)
                verdict = "Rising, worth watching" if rising_fast and fc.confident else "Stable"
                st.markdown(f"### {verdict}")
                st.caption(f"Daily typical value {base:.1f} {unit}, changing {fc.slope_per_month:+.2f} {unit} per month "
                           f"(fit quality {fc.r2:.0%}).")
                st.line_chart(daily.rename(label), height=150, alt=f"Daily {label}")


def _battery_chart(batt: hh.BatteryInfo, fc: hh.Forecast | None) -> alt.Chart:
    c = palette()
    h = batt.history[["date", "health_percent"]]
    y = alt.Y("health_percent:Q", title="Capacity vs. new (%)",
              scale=alt.Scale(domain=[max(0, min(h.health_percent.min(), BATTERY_REPLACE_AT) - 10), 102]))
    line = alt.Chart(h).mark_line(color=c.INK, strokeWidth=1.5).encode(x=alt.X("date:T", title=None, axis=alt.Axis(format="%b %Y")), y=y,
                                           tooltip=["date:T", alt.Tooltip("health_percent:Q", format=".1f")])
    layers = [line, alt.Chart(pd.DataFrame({"y": [BATTERY_REPLACE_AT]}))
              .mark_rule(color=c.CRIT, strokeDash=[4, 4]).encode(y="y:Q")]
    if fc and fc.hits_at and fc.hits_at > datetime.now():
        proj = pd.DataFrame({"date": [h.date.max(), pd.Timestamp(fc.hits_at)],
                             "health_percent": [h.health_percent.iloc[-1], BATTERY_REPLACE_AT]})
        layers.append(alt.Chart(proj).mark_line(color=c.ACCENT, strokeDash=[6, 4]).encode(x="date:T", y=y))
    return alt.layer(*layers).properties(height=280)
