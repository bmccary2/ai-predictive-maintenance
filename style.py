"""Chart colors for the active light/dark mode. Keep in sync with [theme.*] in .streamlit/config.toml."""
from types import SimpleNamespace

import streamlit as st

# CAUTION and DANGER mean trouble, as on a shop floor. Use INK, SOFT and ACCENT for everything else.
DARK = dict(INK="#EEF1FF", SOFT="#A4A9C8", ACCENT="#38B6FF", CAUTION="#FFC24B", DANGER="#FF5964",
            BG="#000000", RULE="#2C2F50", GRID="#1A1C32")
LIGHT = dict(INK="#10112A", SOFT="#5A5F80", ACCENT="#0A6FC2", CAUTION="#D79A00", DANGER="#CF2436",
             BG="#F5F6FD", RULE="#BFC4E0", GRID="#DDE1F3")


def palette() -> SimpleNamespace:
    """Colors for the mode the viewer picked in Settings (dark if unknown)."""
    return SimpleNamespace(**(LIGHT if st.context.theme.type == "light" else DARK))


def plotly_frame(fig, height: int, **layout):
    """Transparent background, tight margins, quiet gridlines."""
    c = palette()
    fig.update_layout(height=height, margin=dict(l=0, r=0, t=10, b=0), paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(0,0,0,0)", font=dict(size=14, color=c.INK), **layout)
    fig.update_xaxes(gridcolor=c.GRID, linecolor=c.RULE, zeroline=False)
    fig.update_yaxes(showgrid=False, zeroline=False)
    return fig


def page_glow():
    """Purple light rising from the bottom of the page and a little blue at the top, in dark mode only."""
    if st.context.theme.type == "light":
        return
    st.html("""<style>
    [data-testid="stApp"] { background-image:
        radial-gradient(75% 38% at 55% 104%, #5b1fb366, transparent),
        radial-gradient(60% 34% at 70% -8%, #0f4f9c4d, transparent); }
    [data-testid="stHeader"] { background: #0000; }
    </style>""")
