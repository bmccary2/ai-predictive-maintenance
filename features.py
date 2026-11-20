"""Feature engineering shared by training and the dashboard."""
import pandas as pd

SENSORS = ["temperature", "vibration", "pressure", "rpm", "power"]
WINDOWS = [6, 24]  # hours


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    """Add rolling-window features per machine. Input must have machine_id, timestamp, SENSORS."""
    df = df.sort_values(["machine_id", "timestamp"]).reset_index(drop=True)
    g = df.groupby("machine_id", group_keys=False)
    for s in SENSORS:
        for w in WINDOWS:
            df[f"{s}_mean_{w}h"] = g[s].transform(lambda x: x.rolling(w, min_periods=1).mean())
            df[f"{s}_std_{w}h"] = g[s].transform(lambda x: x.rolling(w, min_periods=2).std()).fillna(0)
        # Trend: change vs. 24 hours ago (captures slow degradation)
        df[f"{s}_delta_24h"] = g[s].transform(lambda x: x - x.shift(24)).fillna(0)
        # Deviation from this machine's own long-run baseline
        df[f"{s}_vs_baseline"] = df[s] - g[s].transform(lambda x: x.expanding().median())
    return df


def feature_columns(df: pd.DataFrame) -> list[str]:
    extra = [c for c in df.columns if any(c.startswith(f"{s}_") for s in SENSORS)]
    return SENSORS + extra
