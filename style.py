"""Chart colors for the active light/dark mode. Keep in sync with [theme.*] in .streamlit/config.toml."""
from types import SimpleNamespace

import streamlit as st

DARK = dict(
    INK="#E8E2D6",       # main data lines
    MUTED="#6F685F",     # secondary bars and titles
    ACCENT="#3B9EFF",    # electric blue: risk, anomalies, highlights
    ACCENT_FILL="rgba(59,158,255,0.18)",
    HEALTH="#2FBFAE",
    OK="#4CAF84", WARN="#E0A63A", CRIT="#F0544A",
    BG="#171614", LINE="#3A3631", GRID="#2A2724",
    # Risk 0 → 1: graphite → deep blue → electric blue → ice (sequential, not traffic lights)
    RISK_SCALE=[[0, "#24221F"], [0.3, "#173A63"], [0.6, "#3B9EFF"], [1, "#D6ECFF"]],
)

LIGHT = dict(
    INK="#2B2925",
    MUTED="#A49C90",
    ACCENT="#1F6FD1",
    ACCENT_FILL="rgba(31,111,209,0.14)",
    HEALTH="#1E8C7E",
    OK="#2F7D5B", WARN="#B7791F", CRIT="#B42318",
    BG="#F5F2EB", LINE="#D9D2C3", GRID="#E4DED2",
    # Risk 0 → 1: paper → pale blue → blue → navy
    RISK_SCALE=[[0, "#EFEAE0"], [0.3, "#A9C8EE"], [0.6, "#1F6FD1"], [1, "#0B2E5C"]],
)

# Text colors for status words; Streamlit maps these names to the theme's own red/orange/green.
STATUS_MD = {"Healthy": "green", "Warning": "orange", "Critical": "red", "Normal": "green", "Unusual": "red",
             "Unhealthy": "red"}


def palette() -> SimpleNamespace:
    """Colors for the mode the viewer picked in Settings (dark if unknown)."""
    return SimpleNamespace(**(LIGHT if st.context.theme.type == "light" else DARK))


def status_md(word: str) -> str:
    """'Critical' -> ':red[Critical]' for metric values and markdown."""
    return f":{STATUS_MD[word]}[{word}]" if word in STATUS_MD else word


def plotly_frame(fig, height: int, **layout):
    """Transparent background, tight margins, quiet gridlines."""
    c = palette()
    fig.update_layout(height=height, margin=dict(l=0, r=0, t=10, b=0),
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", **layout)
    fig.update_xaxes(showgrid=False, linecolor=c.LINE)
    fig.update_yaxes(gridcolor=c.GRID, zeroline=False)
    return fig
