"""Streamlit cards that show suggested fixes for detected/predicted issues."""
import streamlit as st

import hw_health as hh
from fixes import PLAYBOOKS, Issue, maker_steps, run_action

ICONS = {"critical": ":material/error:", "warning": ":material/warning:", "info": ":material/lightbulb:"}
BADGES = {"critical": ("Act now", "red"), "warning": ("Fix soon", "orange"), "info": ("Prevent", "blue")}


@st.cache_data(ttl=86400, show_spinner=False)
def system_info() -> dict:
    return hh.read_system()


@st.cache_data(ttl=3600, show_spinner=False)
def drive_names() -> list[str]:
    d = hh.read_drives()
    return d["drive"].tolist() if not d.empty else []


def _open(action):
    try:
        run_action(action)
        st.toast(f"Opened: {action.label.removeprefix('Open ')}", icon=":material/open_in_new:")
    except OSError as e:
        st.toast(f"Couldn't open {action.label}: {e}", icon=":material/error:")


def render_fixes(issues: list[Issue], key_prefix: str, title: str = "Suggested fixes",
                 expand_first: bool = True) -> None:
    """One expandable card per issue with ordered steps and buttons that open the right tool."""
    if not issues:
        return
    sysinfo = system_info()
    drives = drive_names()
    st.subheader(f":material/build: {title}")
    st.caption("Ordered from quickest to most involved. Buttons only *open* Windows tools; "
               "nothing is changed unless you do it there.")
    for n, issue in enumerate(issues):
        pb = PLAYBOOKS[issue.key]
        badge, color = BADGES[issue.severity]
        label = f"{issue.headline}  :{color}-badge[{'Predicted' if issue.predicted else badge}]"
        expanded = expand_first and n == 0 and issue.severity != "info"
        with st.expander(label, expanded=expanded, icon=ICONS[issue.severity], key=f"{key_prefix}_exp_{issue.key}"):
            st.markdown(f"**What we found:** {issue.evidence}")
            st.caption(pb.why)
            steps = [*issue.extra_steps, *maker_steps(issue.key, sysinfo["maker"], drives), *pb.steps]
            for i, step in enumerate(steps, start=1):
                with st.container(horizontal=True, vertical_alignment="center"):
                    effort = f" :gray[· {step.effort}]" if step.effort else ""
                    st.markdown(f"**{i}.** {step.text}{effort}", width="stretch")
                    if step.action:
                        st.button(step.action.label, key=f"{key_prefix}_{issue.key}_{i}",
                                  on_click=_open, args=(step.action,), width="content",
                                  icon=":material/open_in_new:")
            if sysinfo["model"]:
                st.caption(f"Tips tailored for your {sysinfo['model']}.")
