"""Chart colors for the active light/dark mode. Keep in sync with [theme.*] in .streamlit/config.toml."""
from types import SimpleNamespace

import streamlit as st

# CAUTION and DANGER mean trouble, as on a shop floor. Use INK, SOFT and ACCENT for everything else.
DARK = dict(INK="#E9EDE2", SOFT="#A3B0A6", ACCENT="#8CC9A8", CAUTION="#F3C34B", DANGER="#FF6B4A",
            BG="#1A2620", RULE="#43564B", GRID="#2C3D34")
LIGHT = dict(INK="#18241E", SOFT="#5C6B62", ACCENT="#2E6E51", CAUTION="#D79A00", DANGER="#C8351D",
             BG="#E8EDE6", RULE="#B4C1B6", GRID="#D3DCD2")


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
