"""Interactive pieces drawn in the browser: the plant floor and the linked strip charts.

The front-end lives in web/. Restart the server after editing it: components register at import.
"""
from base64 import b64encode
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

WEB = Path(__file__).resolve().parent / "web"
MAX_POINTS = 1500  # per strip; more than this is finer than a screen can show


def _web(*names: str) -> str:
    return "\n".join((WEB / n).read_text(encoding="utf-8") for n in names)


_FLOOR = st.components.v2.component(
    "plant_floor",
    html="""
<div class="root">
  <header class="head"><h1 class="title"></h1><p class="sub"></p></header>
  <div class="hall">
    <div class="floor" role="group" aria-label="Machines"></div>
    <section class="sheet" aria-label="Selected machine">
      <h2 class="name"></h2><p class="say"></p><div class="gauges"></div>
      <button type="button" class="key open"></button>
    </section>
  </div>
  <section class="record" aria-label="Risk record">
    <div class="controls">
      <button type="button" class="key play">Play</button>
      <span class="when num"></span>
      <button type="button" class="key motion"></button>
      <span class="hint">Drag the record to move through time. One row per machine.</span>
    </div>
    <div class="tape" role="slider" tabindex="0" aria-label="Plant time" aria-valuemin="0">
      <canvas></canvas><i class="row-mark mark"></i><i class="head-line line"></i><span class="peek"></span>
    </div>
    <div class="days"></div>
  </section>
</div>""",
    css=_web("shared.css", "floor.css"),
    js=_web("shared.js", "floor.js"),
)

_STRIPS = st.components.v2.component(
    "strip_charts",
    html="""
<div class="root">
  <div class="wrap">
    <aside class="side">
      <div class="stage"></div>
      <p class="moment num"></p><p class="risk"></p><p class="note"></p>
    </aside>
    <div>
      <div class="bar"><span class="help"></span><button type="button" class="key reset">Show all</button></div>
      <div class="paper">
        <div class="strips"></div>
        <div class="over" tabindex="0" role="group" aria-label="Sensor charts. Left and right arrow keys read values, Escape resets the zoom.">
          <i class="brush"></i><div class="hair"><span></span></div>
        </div>
      </div>
      <div class="axis"></div>
    </div>
  </div>
</div>""",
    css=_web("shared.css", "strips.css"),
    js=_web("shared.js", "strips.js"),
)


_OPENING = st.components.v2.component(
    "opening", html="<span hidden></span>", css=":host { display: none; }", js=_web("shared.js", "opening.js"),
)


def opening():
    """Full-screen hardware zoom-out, once per browser tab. Skipped when the viewer prefers reduced motion."""
    st.html("<style>.st-key-opening-slot { position: absolute; }</style>")
    with st.container(key="opening-slot"):
        _OPENING(key="opening", data={"replay": st.session_state.get("opening_replays", 0)})


def replay_opening():
    """Sidebar button that plays the opening again."""
    def again():
        st.session_state.opening_replays = st.session_state.get("opening_replays", 0) + 1
    st.sidebar.button("Replay the opening", type="tertiary", on_click=again)


def _ms(times) -> list[int]:
    return (pd.DatetimeIndex(times).as_unit("ms").asi8).tolist()


def _b64(a: np.ndarray) -> str:
    return b64encode(np.nan_to_num(a).clip(0, 255).astype(np.uint8).tobytes()).decode()


@st.cache_data(show_spinner=False)
def floor_data(scored: pd.DataFrame, sensors: list[dict], warn: float, high: float) -> dict:
    """Pack every machine's history into bytes, one per reading, so the browser can replay it alone."""
    times = pd.DatetimeIndex(np.sort(scored.timestamp.unique()))
    if len(times) > MAX_POINTS * 2:
        times = times[np.linspace(0, len(times) - 1, MAX_POINTS * 2).astype(int)]

    def grid(col):
        wide = scored.pivot_table(index="timestamp", columns="machine_id", values=col, aggfunc="last")
        return wide.ffill().bfill().reindex(times, method="ffill").to_numpy(float).T  # machine x time

    out = []
    for s in sensors:
        g = grid(s["key"])
        lo, hi = np.nanmin(g), np.nanmax(g)
        usual = scored.groupby("machine_id")[s["key"]].median()
        spread = (scored[s["key"]] - scored.machine_id.map(usual)).abs().quantile(0.8)
        out.append({**s, "min": lo, "max": hi if hi > lo else lo + 1, "usual": usual.tolist(), "spread": spread,
                    "data": _b64(np.round((g - lo) / ((hi - lo) or 1) * 255))})
    ids = [str(i) for i in sorted(scored.machine_id.unique())]
    risk = _b64(np.round(grid("risk_smooth") * 100))
    return {"ids": ids, "times": _ms(times), "sensors": out, "risk": risk,
            "odd": _b64(grid("anomaly_flag")), "warn": warn, "high": high,
            "token": f"{len(ids)}-{len(times)}-{hash(risk)}"}


def plant_floor(data: dict, now: int, on_now) -> str | None:
    """Draw the floor. Calls on_now(hour index) after the viewer settles on a time; returns a machine to open."""
    result = _FLOOR(
        key="floor", data={**data, "now": now},
        on_now_change=lambda: on_now(st.session_state.floor.now), on_open_change=lambda: None,
    )
    return result.open


def _thin(times: pd.Series, columns: dict[str, pd.Series]):
    """Shorten long history, keeping the most unusual reading in each slice so spikes survive."""
    n = len(times)
    if n <= MAX_POINTS:
        return times, columns
    edges = np.linspace(0, n, MAX_POINTS + 1).astype(int)
    out = {}
    for name, col in columns.items():
        a = col.to_numpy(float)
        dev = np.nan_to_num(np.abs(a - np.nanmedian(a)), nan=-1)
        out[name] = pd.Series([a[i + dev[i:j].argmax()] for i, j in zip(edges[:-1], edges[1:])])
    return times.iloc[edges[:-1]], out


def strip_charts(times: pd.Series, rows: list[dict], *, key: str, chart_id: str, help: str,
                 flags: list[int] | None = None, machine: dict | None = None) -> None:
    """Stacked charts sharing one crosshair. Each row: key, name, unit, digits, values, and optional
    usual / limits / min / max / tall / area / flags / floor0."""
    if len(times) > MAX_POINTS:
        flags = [int(i * MAX_POINTS / len(times)) for i in flags or []]
    times, thinned = _thin(times.reset_index(drop=True), {r["key"]: r["values"].reset_index(drop=True) for r in rows})
    packed = [{**r, "values": [None if pd.isna(v) else round(float(v), 4) for v in thinned[r["key"]]]} for r in rows]
    _STRIPS(key=key, data={"id": chart_id, "times": _ms(times), "rows": packed, "help": help,
                           "flags": flags or [], "machine": machine})
