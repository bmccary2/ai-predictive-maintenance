"""Train two models:

1. IsolationForest  - unsupervised anomaly detector, fit only on healthy data.
2. RandomForest     - supervised classifier predicting failure within 24h.

Train/test split is by machine so the test set contains machines never seen in training.
"""
import json
from pathlib import Path

import joblib
import pandas as pd
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.metrics import average_precision_score, classification_report, roc_auc_score
from sklearn.model_selection import GroupShuffleSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from features import SENSORS, build_features, feature_columns

DATA = Path("data/sensor_data.csv")
MODELS = Path("models")


def main():
    if not DATA.exists():
        raise SystemExit("No data found. Run: python generate_data.py")
    df = pd.read_csv(DATA, parse_dates=["timestamp"])
    df = build_features(df)
    feats = feature_columns(df)
    X, y = df[feats], df["failure_soon"]

    split = GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=0)
    tr, te = next(split.split(X, y, groups=df["machine_id"]))

    # --- Failure classifier ---
    clf = RandomForestClassifier(
        n_estimators=300, max_depth=14, min_samples_leaf=5,
        class_weight="balanced_subsample", n_jobs=-1, random_state=0,
    )
    clf.fit(X.iloc[tr], y.iloc[tr])
    proba = clf.predict_proba(X.iloc[te])[:, 1]
    pred = (proba >= 0.5).astype(int)
    print("=== Failure-within-24h classifier (held-out machines) ===")
    print(classification_report(y.iloc[te], pred, digits=3))
    roc = roc_auc_score(y.iloc[te], proba)
    ap = average_precision_score(y.iloc[te], proba)
    print(f"ROC-AUC: {roc:.3f}   PR-AUC: {ap:.3f}")

    # --- Anomaly detector (healthy data only) ---
    healthy = df.iloc[tr]
    healthy = healthy[healthy["fault_type"] == "none"]
    iso = make_pipeline(
        StandardScaler(),
        IsolationForest(n_estimators=300, contamination=0.01, random_state=0),
    )
    iso.fit(healthy[feats])
    anom = iso.predict(X.iloc[te]) == -1
    test = df.iloc[te]
    print("\n=== Anomaly detector ===")
    print(f"Flag rate on healthy rows:   {anom[test.fault_type.values == 'none'].mean():.1%}")
    print(f"Flag rate on degrading rows: {anom[test.fault_type.values != 'none'].mean():.1%}")
    print(f"Flag rate on at-risk rows:   {anom[test.failure_soon.values == 1].mean():.1%}")

    importances = (
        pd.Series(clf.feature_importances_, index=feats).sort_values(ascending=False).head(15)
    )

    MODELS.mkdir(exist_ok=True)
    joblib.dump({"model": clf, "features": feats}, MODELS / "failure_classifier.joblib")
    joblib.dump({"model": iso, "features": feats}, MODELS / "anomaly_detector.joblib")
    (MODELS / "metrics.json").write_text(json.dumps({
        "roc_auc": roc,
        "pr_auc": ap,
        "test_machines": sorted(test.machine_id.unique().tolist()),
        "top_features": importances.round(4).to_dict(),
    }, indent=2))
    print(f"\nSaved models to {MODELS.resolve()}")


if __name__ == "__main__":
    main()
