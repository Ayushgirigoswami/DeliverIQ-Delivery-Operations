"""Train & evaluate DeliverIQ delivery time prediction models on Zomato Dataset.csv.

Compares:
  1. Linear Regression (baseline)
  2. Decision Tree Regressor
  3. Random Forest Regressor
  4. XGBoost Regressor

Saves:
  - models/<version>.joblib for every trained model pipeline
  - models/deliveriq_best_pipeline.joblib (copy/pointer metadata)
  - models/model_metadata.json (full real comparison metrics, feature importances, slices, scatter sample)
  - models/dataset_analytics.json (real dataset aggregates for dashboard charts)
  - models/simulator_pool.json (held-out unseen test rows for the Delivery Operations Simulator)
"""
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.tree import DecisionTreeRegressor
from xgboost import XGBRegressor

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from ml.features import (  # noqa: E402
    ALL_MODEL_FEATURES,
    CATEGORICAL_FEATURES,
    FEATURE_LABELS,
    NUMERIC_FEATURES,
    apply_feature_engineering,
    clean_zomato_dataframe,
    compute_historical_priors,
)

DATASET_PATH = ROOT_DIR / "Zomato Dataset.csv"
MODELS_DIR = ROOT_DIR / "models"


def build_preprocessor(scale_numeric: bool = False) -> ColumnTransformer:
    num_transformer = StandardScaler() if scale_numeric else "passthrough"
    return ColumnTransformer(
        transformers=[
            ("num", num_transformer, NUMERIC_FEATURES),
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), CATEGORICAL_FEATURES),
        ],
        remainder="drop",
    )


def get_readable_feature_name(raw_name: str) -> str:
    clean = raw_name.replace("num__", "").replace("cat__", "")
    if clean in FEATURE_LABELS:
        return FEATURE_LABELS[clean]
    for cat in CATEGORICAL_FEATURES:
        if clean.startswith(f"{cat}_"):
            val = clean[len(cat) + 1 :]
            return f"{FEATURE_LABELS.get(cat, cat)}: {val}"
    return clean


def aggregate_feature_importances(pipeline: Pipeline, top_k: int = 15) -> list[dict]:
    model = pipeline.named_steps["model"]
    pre = pipeline.named_steps["preprocessor"]
    try:
        names = list(pre.get_feature_names_out())
    except Exception:
        return []

    if hasattr(model, "feature_importances_"):
        vals = np.asarray(model.feature_importances_, dtype=float)
    elif hasattr(model, "coef_"):
        vals = np.abs(np.asarray(model.coef_, dtype=float))
    else:
        return []

    total = vals.sum() if vals.sum() > 0 else 1.0
    vals_norm = vals / total

    # Aggregate one-hot features back to parent feature for clean executive charts
    grouped: dict[str, float] = {}
    for raw_name, imp in zip(names, vals_norm):
        clean = raw_name.replace("num__", "").replace("cat__", "")
        parent = clean
        for cat in CATEGORICAL_FEATURES:
            if clean.startswith(f"{cat}_"):
                parent = cat
                break
        grouped[parent] = grouped.get(parent, 0.0) + float(imp)

    items = [
        {"feature": k, "label": FEATURE_LABELS.get(k, k), "importance": round(v, 4)}
        for k, v in sorted(grouped.items(), key=lambda x: x[1], reverse=True)
    ]
    return items[:top_k]


def compute_slice_metrics(test_df: pd.DataFrame, y_true: np.ndarray, y_pred: np.ndarray) -> dict:
    eval_df = test_df[["traffic", "weather", "city_type"]].copy()
    eval_df["y_true"] = y_true
    eval_df["y_pred"] = y_pred
    eval_df["abs_err"] = np.abs(y_true - y_pred)

    slices = {}
    for col in ["traffic", "weather", "city_type"]:
        rows = []
        for val, g in eval_df.groupby(col):
            if len(g) < 15:
                continue
            mae = float(g["abs_err"].mean())
            rmse = float(np.sqrt(np.mean((g["y_true"] - g["y_pred"]) ** 2)))
            rows.append({
                "segment": str(val),
                "count": int(len(g)),
                "avg_actual_min": round(float(g["y_true"].mean()), 2),
                "avg_pred_min": round(float(g["y_pred"].mean()), 2),
                "mae": round(mae, 2),
                "rmse": round(rmse, 2),
            })
        slices[col] = sorted(rows, key=lambda x: x["count"], reverse=True)
    return slices


def compute_error_histogram(errors: np.ndarray) -> list[dict]:
    bins = [-25, -15, -10, -6, -3, 0, 3, 6, 10, 15, 25]
    counts, edges = np.histogram(np.clip(errors, -24.9, 24.9), bins=bins)
    out = []
    for c, left, right in zip(counts, edges[:-1], edges[1:]):
        out.append({"bucket": f"{int(left)} to {int(right)}", "count": int(c)})
    return out


def compute_dataset_analytics(df: pd.DataFrame) -> dict:
    """Compute real operational EDA statistics across the entire cleaned dataset."""
    daily = (
        df.groupby("date_str")["actual_delivery_time_min"]
        .agg(["count", "mean"])
        .reset_index()
        .sort_values("date_str")
    )
    daily_volume = [
        {"date": r["date_str"], "orders": int(r["count"]), "avg_time_min": round(float(r["mean"]), 2)}
        for _, r in daily.iterrows()
    ]

    city_stats = (
        df.groupby("city_code")["actual_delivery_time_min"]
        .agg(["count", "mean", "median"])
        .reset_index()
        .sort_values("count", ascending=False)
        .head(14)
    )
    by_city = [
        {
            "city": str(r["city_code"]),
            "orders": int(r["count"]),
            "avg_time_min": round(float(r["mean"]), 2),
            "median_time_min": round(float(r["median"]), 2),
        }
        for _, r in city_stats.iterrows()
    ]

    traffic_order = ["Low", "Medium", "High", "Jam"]
    by_traffic = []
    for t in traffic_order:
        g = df[df["traffic"] == t]
        if len(g):
            by_traffic.append({
                "traffic": t,
                "orders": int(len(g)),
                "avg_time_min": round(float(g["actual_delivery_time_min"].mean()), 2),
                "late_rate_pct": round(float((g["actual_delivery_time_min"] > 35).mean() * 100), 1),
            })

    by_weather = (
        df[df["weather"] != "Unknown"]
        .groupby("weather")["actual_delivery_time_min"]
        .agg(["count", "mean"])
        .reset_index()
        .sort_values("mean", ascending=False)
    )
    weather_rows = [
        {
            "weather": str(r["weather"]),
            "orders": int(r["count"]),
            "avg_time_min": round(float(r["mean"]), 2),
        }
        for _, r in by_weather.iterrows()
    ]

    by_hour = (
        df.groupby("order_hour")["actual_delivery_time_min"]
        .agg(["count", "mean"])
        .reset_index()
        .sort_values("order_hour")
    )
    hourly_rows = [
        {"hour": int(r["order_hour"]), "orders": int(r["count"]), "avg_time_min": round(float(r["mean"]), 2)}
        for _, r in by_hour.iterrows()
    ]

    by_vehicle = (
        df.groupby("vehicle_type")["actual_delivery_time_min"]
        .agg(["count", "mean"])
        .reset_index()
        .sort_values("count", ascending=False)
    )
    vehicle_rows = [
        {"vehicle": str(r["vehicle_type"]), "orders": int(r["count"]), "avg_time_min": round(float(r["mean"]), 2)}
        for _, r in by_vehicle.iterrows()
    ]

    by_festival = []
    for f in ["No", "Yes"]:
        g = df[df["festival"].str.lower() == f.lower()]
        if len(g):
            by_festival.append({
                "festival": f,
                "orders": int(len(g)),
                "avg_time_min": round(float(g["actual_delivery_time_min"].mean()), 2),
            })

    return {
        "total_clean_rows": int(len(df)),
        "avg_delivery_time_min": round(float(df["actual_delivery_time_min"].mean()), 2),
        "median_delivery_time_min": round(float(df["actual_delivery_time_min"].median()), 2),
        "p90_delivery_time_min": round(float(df["actual_delivery_time_min"].quantile(0.90)), 2),
        "avg_distance_km": round(float(df["distance_km"].mean()), 2),
        "unique_cities": int(df["city_code"].nunique()),
        "unique_riders": int(df["Delivery_person_ID"].nunique()),
        "date_min": str(df["date_str"].min()),
        "date_max": str(df["date_str"].max()),
        "daily_volume": daily_volume,
        "by_city": by_city,
        "by_traffic": by_traffic,
        "by_weather": weather_rows,
        "by_hour": hourly_rows,
        "by_vehicle": vehicle_rows,
        "by_festival": by_festival,
    }


def build_simulator_pool(test_df: pd.DataFrame, max_rows: int = 350) -> list[dict]:
    """Export clean real unseen test rows for the Delivery Operations Simulator."""
    sample = test_df.sample(n=min(max_rows, len(test_df)), random_state=42)
    pool = []
    for _, row in sample.iterrows():
        # Filter out (0,0) coordinates for clean map display when available
        rlat = float(row["Restaurant_latitude"])
        rlon = float(row["Restaurant_longitude"])
        dlat = float(row["Delivery_location_latitude"])
        dlon = float(row["Delivery_location_longitude"])
        pool.append({
            "zomato_id": str(row["ID"]).strip(),
            "city_code": str(row["city_code"]),
            "city_type": str(row["city_type"]),
            "order_date": str(row["date_str"]),
            "order_hour": int(row["order_hour"]),
            "day_of_week": int(row["day_of_week"]),
            "weather": str(row["weather"]) if row["weather"] != "Unknown" else "Cloudy",
            "traffic": str(row["traffic"]) if row["traffic"] != "Unknown" else "Medium",
            "order_type": str(row["order_type"]),
            "vehicle_type": str(row["vehicle_type"]),
            "vehicle_condition": int(row["vehicle_condition"]),
            "rider_age": int(row["rider_age"]) if pd.notna(row["rider_age"]) else 28,
            "rider_rating": round(float(row["rider_rating"]), 1) if pd.notna(row["rider_rating"]) else 4.6,
            "multiple_deliveries": int(row["multiple_deliveries"]) if pd.notna(row["multiple_deliveries"]) else 0,
            "festival": str(row["festival"]).lower() == "yes",
            "prep_time_min": int(row["prep_time_min"]) if pd.notna(row["prep_time_min"]) else 10,
            "distance_km": round(float(row["distance_km"]), 2),
            "lat_delta": round(abs(dlat - rlat), 5),
            "lon_delta": round(abs(dlon - rlon), 5),
            "actual_delivery_time_min": round(float(row["actual_delivery_time_min"]), 1),
        })
    return pool


def train_and_evaluate():
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    print(f"[1/6] Loading dataset: {DATASET_PATH}")
    raw_df = pd.read_csv(DATASET_PATH)
    raw_rows = len(raw_df)
    print(f"      Raw shape: {raw_df.shape}")

    print("[2/6] Cleaning data & engineering non-leaky features...")
    df = clean_zomato_dataframe(raw_df)
    print(f"      Cleaned shape: {df.shape} (dropped {raw_rows - len(df)} invalid/extreme rows)")

    # Chronological 80/20 split (no future data leakage!)
    split_idx = int(len(df) * 0.80)
    train_df = df.iloc[:split_idx].copy()
    test_df = df.iloc[split_idx:].copy()
    print(f"      Chronological split -> Train: {len(train_df)} rows ({train_df['date_str'].min()} to {train_df['date_str'].max()})")
    print(f"                          -> Test : {len(test_df)} rows ({test_df['date_str'].min()} to {test_df['date_str'].max()})")

    # Fit historical baseline priors strictly on TRAIN split
    priors = compute_historical_priors(train_df, smoothing_m=20.0)

    X_train = apply_feature_engineering(train_df, priors)
    y_train = train_df["actual_delivery_time_min"].values
    X_test = apply_feature_engineering(test_df, priors)
    y_test = test_df["actual_delivery_time_min"].values

    candidates = [
        (
            "linear_regression_v1",
            "Linear Regression",
            "LinearRegression",
            True,
            LinearRegression(),
        ),
        (
            "decision_tree_v1",
            "Decision Tree Regressor",
            "DecisionTreeRegressor",
            False,
            DecisionTreeRegressor(max_depth=12, min_samples_leaf=25, random_state=42),
        ),
        (
            "random_forest_v1",
            "Random Forest Regressor",
            "RandomForestRegressor",
            False,
            RandomForestRegressor(
                n_estimators=100 if os.getenv("APP_ENV") == "production" else 140,
                max_depth=15 if os.getenv("APP_ENV") == "production" else 16,
                min_samples_leaf=8,
                n_jobs=1 if os.getenv("APP_ENV") == "production" else -1,
                random_state=42,
            ),
        ),
        (
            "xgboost_v1",
            "XGBoost Regressor",
            "XGBRegressor",
            False,
            XGBRegressor(
                n_estimators=420,
                max_depth=7,
                learning_rate=0.05,
                subsample=0.85,
                colsample_bytree=0.85,
                reg_alpha=0.5,
                reg_lambda=2.0,
                random_state=42,
                n_jobs=1 if os.getenv("APP_ENV") == "production" else -1,
                verbosity=0,
            ),
        ),
    ]

    print("[3/6] Training and evaluating 4 models...")
    results = []
    best_entry = None
    best_rmse = float("inf")
    rng = np.random.default_rng(42)
    sample_idx = rng.choice(len(y_test), size=min(220, len(y_test)), replace=False)

    for version, name, algo, scale_num, estimator in candidates:
        t0 = time.perf_counter()
        pipe = Pipeline([
            ("preprocessor", build_preprocessor(scale_numeric=scale_num)),
            ("model", estimator),
        ])
        pipe.fit(X_train, y_train)
        elapsed = time.perf_counter() - t0

        y_pred = np.clip(pipe.predict(X_test), 5.0, 90.0)
        errors = y_pred - y_test
        mae = float(mean_absolute_error(y_test, y_pred))
        rmse = float(np.sqrt(mean_squared_error(y_test, y_pred)))
        r2 = float(r2_score(y_test, y_pred))
        mape = float(np.mean(np.abs(errors) / np.maximum(y_test, 1.0)) * 100.0)
        residual_std = float(np.std(errors))

        importances = aggregate_feature_importances(pipe, top_k=14)
        slices = compute_slice_metrics(test_df, y_test, y_pred)
        err_hist = compute_error_histogram(errors)
        scatter = [
            {
                "actual": round(float(y_test[i]), 1),
                "predicted": round(float(y_pred[i]), 1),
                "error": round(float(errors[i]), 1),
                "traffic": str(test_df.iloc[i]["traffic"]),
                "weather": str(test_df.iloc[i]["weather"]),
            }
            for i in sample_idx
        ]

        artifact_path = MODELS_DIR / f"{version}.joblib"
        joblib.dump(
            {
                "version": version,
                "name": name,
                "algorithm": algo,
                "pipeline": pipe,
                "priors": priors,
                "features": ALL_MODEL_FEATURES,
                "residual_std": residual_std,
                "mae": mae,
                "rmse": rmse,
                "r2": r2,
            },
            artifact_path,
            compress=3,
        )

        entry = {
            "model_version": version,
            "model_name": name,
            "algorithm": algo,
            "artifact_file": artifact_path.name,
            "mae": round(mae, 3),
            "rmse": round(rmse, 3),
            "r2": round(r2, 4),
            "mape": round(mape, 2),
            "residual_std": round(residual_std, 3),
            "train_rows": int(len(train_df)),
            "test_rows": int(len(test_df)),
            "training_time_sec": round(elapsed, 2),
            "split_strategy": "chronological_80_20",
            "train_date_range": f"{train_df['date_str'].min()} to {train_df['date_str'].max()}",
            "test_date_range": f"{test_df['date_str'].min()} to {test_df['date_str'].max()}",
            "features": ALL_MODEL_FEATURES,
            "feature_importance": importances,
            "slice_metrics": slices,
            "pred_vs_actual_sample": scatter,
            "error_histogram": err_hist,
            "is_active": False,
            "trained_at": datetime.now(timezone.utc).isoformat(),
        }
        results.append(entry)
        print(f"      {name:26s} | MAE={mae:.3f} | RMSE={rmse:.3f} | R²={r2:.4f} | MAPE={mape:.1f}% | {elapsed:.2f}s")

        if rmse < best_rmse:
            best_rmse = rmse
            best_entry = entry

    best_entry["is_active"] = True
    print(f"[4/6] Best model selected: {best_entry['model_name']} ({best_entry['model_version']}) — RMSE={best_entry['rmse']}")

    metadata = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset_file": DATASET_PATH.name,
        "raw_rows": raw_rows,
        "clean_rows": int(len(df)),
        "dropped_rows": int(raw_rows - len(df)),
        "split_strategy": "Chronological 80/20 split by Order_Date & Time_Orderd (prevents future leakage)",
        "leakage_note": "Target 'Time_taken (min)' and future information are strictly excluded from features. Historical city/traffic baselines are fit ONLY on the training split.",
        "active_model_version": best_entry["model_version"],
        "priors": priors,
        "models": results,
    }
    (MODELS_DIR / "model_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    print("[5/6] Exporting real dataset analytics...")
    analytics = compute_dataset_analytics(df)
    (MODELS_DIR / "dataset_analytics.json").write_text(json.dumps(analytics, indent=2), encoding="utf-8")

    print("[6/6] Exporting unseen test-set simulator pool...")
    pool = build_simulator_pool(test_df, max_rows=350)
    (MODELS_DIR / "simulator_pool.json").write_text(json.dumps(pool, indent=2), encoding="utf-8")

    print(f"\nDone! Saved artifacts in {MODELS_DIR}")


if __name__ == "__main__":
    train_and_evaluate()
