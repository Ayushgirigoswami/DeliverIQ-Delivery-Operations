"""ML Inference Service with model registry switching, uncertainty bands & local explanations."""
import json
from pathlib import Path
from typing import Any, Optional
import joblib
import numpy as np
import pandas as pd
from xgboost import DMatrix

from app.config import settings
from ml.features import (
    CATEGORICAL_FEATURES,
    FEATURE_LABELS,
    apply_feature_engineering,
    haversine_km,
)


class MLService:
    def __init__(self, model_dir: str | Path | None = None):
        self.model_dir = Path(model_dir or settings.MODEL_DIR)
        self.metadata: dict[str, Any] = {}
        self.artifacts: dict[str, dict[str, Any]] = {}
        self.active_version: Optional[str] = None
        self.dataset_analytics: dict[str, Any] = {}
        self.simulator_pool: list[dict[str, Any]] = []
        self.loaded = False

    def _verify_active_pipeline(self) -> bool:
        """Run a lightweight 1-row predict check to catch sklearn/xgboost pickle mismatches."""
        if not self.active_version or self.active_version not in self.artifacts:
            return False
        try:
            artifact = self.artifacts[self.active_version]
            sample = pd.DataFrame([{
                "distance_km": 5.0,
                "rider_age": 28,
                "rider_rating": 4.6,
                "vehicle_condition": 1,
                "multiple_deliveries": 0,
                "prep_time_min": 10,
                "order_hour": 19,
                "day_of_week": 4,
                "weather": "Sunny",
                "traffic": "Medium",
                "order_type": "Meal",
                "vehicle_type": "motorcycle",
                "festival": "No",
                "city_type": "Metropolitan",
                "city_code": "MUM",
            }])
            X_df = apply_feature_engineering(sample, artifact["priors"])
            _ = artifact["pipeline"].predict(X_df)
            return True
        except Exception as exc:
            print(f"[MLService] Loaded pipeline failed self-check ({type(exc).__name__}: {exc}).")
            return False

    def load(self) -> None:
        meta_path = self.model_dir / "model_metadata.json"
        if not meta_path.exists():
            self.loaded = False
            return

        self.metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        self.active_version = self.metadata.get("active_model_version")
        self.artifacts = {}

        for m in self.metadata.get("models", []):
            artifact_path = self.model_dir / m["artifact_file"]
            if artifact_path.exists():
                try:
                    self.artifacts[m["model_version"]] = joblib.load(artifact_path)
                except Exception as exc:
                    print(f"[MLService] Failed to load {artifact_path.name}: {exc}")

        if self.active_version not in self.artifacts and self.artifacts:
            self.active_version = next(iter(self.artifacts.keys()))

        # If pickled artifacts fail due to sklearn/xgboost version drift on cloud deploy, retrain once automatically
        if self.artifacts and not self._verify_active_pipeline():
            dataset_path = Path(settings.DATASET_PATH)
            if dataset_path.exists():
                print("[MLService] Retraining models to match installed runtime versions...")
                from ml.train import train_and_evaluate
                train_and_evaluate()
                self.metadata = json.loads(meta_path.read_text(encoding="utf-8"))
                self.active_version = self.metadata.get("active_model_version")
                self.artifacts = {}
                for m in self.metadata.get("models", []):
                    artifact_path = self.model_dir / m["artifact_file"]
                    if artifact_path.exists():
                        self.artifacts[m["model_version"]] = joblib.load(artifact_path)

        analytics_path = self.model_dir / "dataset_analytics.json"
        if analytics_path.exists():
            self.dataset_analytics = json.loads(analytics_path.read_text(encoding="utf-8"))

        pool_path = self.model_dir / "simulator_pool.json"
        if pool_path.exists():
            self.simulator_pool = json.loads(pool_path.read_text(encoding="utf-8"))

        self.loaded = bool(self.artifacts)

    def switch_active_model(self, version: str) -> dict[str, Any]:
        if version not in self.artifacts:
            raise ValueError(f"Model version '{version}' not found")
        self.active_version = version
        self.metadata["active_model_version"] = version
        for m in self.metadata.get("models", []):
            m["is_active"] = (m["model_version"] == version)
        return self.get_model_info(version)

    def get_model_info(self, version: Optional[str] = None) -> dict[str, Any]:
        v = version or self.active_version
        for m in self.metadata.get("models", []):
            if m["model_version"] == v:
                return m
        return {}

    def list_models(self) -> list[dict[str, Any]]:
        out = []
        for m in self.metadata.get("models", []):
            copy = dict(m)
            copy["is_active"] = (m["model_version"] == self.active_version)
            out.append(copy)
        return out

    def _compute_local_factors(
        self,
        artifact: dict[str, Any],
        X_df: pd.DataFrame,
        raw_inputs: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Compute per-prediction local factor contributions (TreeSHAP via XGBoost pred_contribs, or ablation fallback)."""
        pipe = artifact["pipeline"]
        pre = pipe.named_steps["preprocessor"]
        model = pipe.named_steps["model"]
        X_trans = pre.transform(X_df)
        names = list(pre.get_feature_names_out())

        grouped: dict[str, float] = {}
        try:
            if hasattr(model, "get_booster"):
                booster = model.get_booster()
                dm = DMatrix(X_trans)
                contribs = booster.predict(dm, pred_contribs=True)[0][:-1]  # drop bias term
                for raw_name, c in zip(names, contribs):
                    clean = raw_name.replace("num__", "").replace("cat__", "")
                    parent = clean
                    for cat in CATEGORICAL_FEATURES:
                        if clean.startswith(f"{cat}_"):
                            parent = cat
                            break
                    grouped[parent] = grouped.get(parent, 0.0) + float(c)
            elif hasattr(model, "coef_"):
                coefs = np.asarray(model.coef_, dtype=float)
                contribs = coefs * X_trans[0]
                for raw_name, c in zip(names, contribs):
                    clean = raw_name.replace("num__", "").replace("cat__", "")
                    parent = clean
                    for cat in CATEGORICAL_FEATURES:
                        if clean.startswith(f"{cat}_"):
                            parent = cat
                            break
                    grouped[parent] = grouped.get(parent, 0.0) + float(c)
            else:
                # Lightweight ablation for tree / RF models against global mean baseline
                base_pred = float(pipe.predict(X_df)[0])
                priors = artifact["priors"]
                test_row = X_df.copy()
                if raw_inputs["traffic"] in {"High", "Jam"}:
                    test_row["traffic"] = "Low"
                    test_row["traffic_severity"] = 1.0
                    test_row["distance_x_traffic"] = test_row["distance_km"] * 1.0
                    grouped["traffic"] = base_pred - float(pipe.predict(test_row)[0])
                test_row = X_df.copy()
                if raw_inputs["weather"] != "Sunny":
                    test_row["weather"] = "Sunny"
                    test_row["weather_severity"] = 1.0
                    test_row["distance_x_weather"] = test_row["distance_km"] * 1.0
                    grouped["weather"] = base_pred - float(pipe.predict(test_row)[0])
                test_row = X_df.copy()
                avg_dist = 6.0
                if abs(raw_inputs["distance_km"] - avg_dist) > 1.0:
                    test_row["distance_km"] = avg_dist
                    test_row["distance_x_traffic"] = avg_dist * test_row["traffic_severity"]
                    grouped["distance_km"] = base_pred - float(pipe.predict(test_row)[0])
                test_row = X_df.copy()
                if raw_inputs["multiple_deliveries"] > 0:
                    test_row["multiple_deliveries"] = 0.0
                    test_row["distance_x_multiple"] = test_row["distance_km"]
                    grouped["multiple_deliveries"] = base_pred - float(pipe.predict(test_row)[0])
                test_row = X_df.copy()
                if raw_inputs["rider_rating"] < 4.5 or raw_inputs["rider_rating"] > 4.7:
                    test_row["rider_rating"] = priors["medians"]["rider_rating"]
                    grouped["rider_rating"] = base_pred - float(pipe.predict(test_row)[0])
        except Exception:
            grouped = {}

        # Select top impactful features with human-readable values
        display_values = {
            "distance_km": f"{raw_inputs['distance_km']:.1f} km",
            "traffic": raw_inputs["traffic"],
            "traffic_severity": raw_inputs["traffic"],
            "weather": raw_inputs["weather"],
            "weather_severity": raw_inputs["weather"],
            "multiple_deliveries": f"{raw_inputs['multiple_deliveries']} extra",
            "rider_rating": f"{raw_inputs['rider_rating']:.1f}★",
            "rider_age": f"{raw_inputs['rider_age']} yrs",
            "vehicle_condition": f"Cond {raw_inputs['vehicle_condition']}/2",
            "vehicle_type": raw_inputs["vehicle_type"],
            "prep_time_min": f"{raw_inputs['prep_time_min']} min",
            "festival_flag": "Yes" if raw_inputs["festival"] else "No",
            "city_type": raw_inputs["city_type"],
            "city_code": raw_inputs["city_code"],
            "order_type": raw_inputs["order_type"],
            "distance_x_traffic": f"{raw_inputs['distance_km']:.1f}km · {raw_inputs['traffic']}",
            "distance_x_weather": f"{raw_inputs['distance_km']:.1f}km · {raw_inputs['weather']}",
            "distance_x_multiple": f"{raw_inputs['distance_km']:.1f}km · {raw_inputs['multiple_deliveries']} extra",
            "order_hour": f"{raw_inputs['order_hour']:02d}:00",
            "is_peak_hour": "Peak" if raw_inputs["order_hour"] in {12, 13, 14, 19, 20, 21, 22} else "Off-peak",
            "hist_city_avg_min": "City avg",
            "hist_city_traffic_avg_min": "City×Traffic avg",
        }

        items = [
            {
                "feature": k,
                "label": FEATURE_LABELS.get(k, k),
                "value": display_values.get(k, ""),
                "impact_min": round(float(v), 2),
            }
            for k, v in grouped.items()
            if abs(v) >= 0.15
        ]
        items.sort(key=lambda x: abs(x["impact_min"]), reverse=True)
        return items[:6]

    def build_delay_reason(
        self,
        expected_delay: float,
        risk_level: str,
        factors: list[dict[str, Any]],
        raw_inputs: dict[str, Any],
    ) -> str:
        if risk_level == "LOW":
            return "On-track delivery under current traffic, distance, and weather conditions."
        positives = [f for f in factors if f["impact_min"] > 0.3]
        parts = []
        if raw_inputs["traffic"] in {"Jam", "High"}:
            parts.append(f"{raw_inputs['traffic'].lower()} traffic")
        if raw_inputs["weather"] in {"Stormy", "Fog", "Sandstorms", "Windy"}:
            parts.append(f"{raw_inputs['weather'].lower()} weather")
        if raw_inputs["distance_km"] >= 8.0:
            parts.append(f"long distance ({raw_inputs['distance_km']:.1f} km)")
        if raw_inputs["multiple_deliveries"] >= 2:
            parts.append(f"batched deliveries ({raw_inputs['multiple_deliveries']} stops)")
        if raw_inputs["festival"]:
            parts.append("festival demand surge")
        if not parts and positives:
            parts = [f"{p['label'].lower()} (+{p['impact_min']:.1f}m)" for p in positives[:2]]
        if not parts:
            parts = ["current operational load"]
        return f"Predicted +{max(0.0, expected_delay):.0f} min delay driven by {', '.join(parts[:3])}."

    def predict(
        self,
        *,
        distance_km: Optional[float] = None,
        restaurant_lat: float = 19.0760,
        restaurant_lon: float = 72.8777,
        customer_lat: float = 19.1260,
        customer_lon: float = 72.9177,
        weather: str = "Sunny",
        traffic: str = "Medium",
        city_type: str = "Metropolitan",
        city_code: str = "MUM",
        order_type: str = "Meal",
        vehicle_type: str = "motorcycle",
        vehicle_condition: int = 1,
        rider_age: int = 28,
        rider_rating: float = 4.6,
        multiple_deliveries: int = 0,
        festival: bool = False,
        prep_time_min: int = 10,
        order_hour: int = 19,
        day_of_week: int = 4,
        promised_eta_min: int = 32,
        medium_threshold: int = 3,
        high_threshold: int = 10,
        model_version: Optional[str] = None,
    ) -> dict[str, Any]:
        if not self.loaded:
            raise RuntimeError("ML model artifacts are not loaded. Run `python ml/train.py` first.")

        version = model_version or self.active_version
        if version not in self.artifacts:
            version = self.active_version
        artifact = self.artifacts[version]

        dist = (
            float(distance_km)
            if distance_km is not None
            else haversine_km(restaurant_lat, restaurant_lon, customer_lat, customer_lon)
        )
        dist = max(0.1, min(50.0, round(dist, 3)))

        raw_inputs = {
            "distance_km": dist,
            "rider_age": rider_age,
            "rider_rating": rider_rating,
            "vehicle_condition": vehicle_condition,
            "multiple_deliveries": multiple_deliveries,
            "prep_time_min": prep_time_min,
            "order_hour": order_hour,
            "day_of_week": day_of_week,
            "weather": weather,
            "traffic": traffic,
            "order_type": order_type,
            "vehicle_type": vehicle_type,
            "festival": "Yes" if festival else "No",
            "city_type": city_type,
            "city_code": city_code.upper(),
        }

        raw_df = pd.DataFrame([raw_inputs])
        X_df = apply_feature_engineering(raw_df, artifact["priors"])
        pipe = artifact["pipeline"]
        pred = float(np.clip(pipe.predict(X_df)[0], 5.0, 90.0))

        # 80% prediction interval using validation residual std (z = 1.28)
        residual_std = float(artifact.get("residual_std", 4.5))
        half_band = 1.28 * residual_std
        low = max(5.0, round(pred - half_band, 1))
        high = round(pred + half_band, 1)
        pred_round = round(pred, 1)

        expected_delay = round(pred_round - float(promised_eta_min), 1)
        if expected_delay >= high_threshold:
            risk_level = "HIGH"
        elif expected_delay >= medium_threshold:
            risk_level = "MEDIUM"
        else:
            risk_level = "LOW"

        raw_inputs_bool = dict(raw_inputs)
        raw_inputs_bool["festival"] = bool(festival)
        top_factors = self._compute_local_factors(artifact, X_df, raw_inputs_bool)
        delay_reason = self.build_delay_reason(expected_delay, risk_level, top_factors, raw_inputs_bool)

        return {
            "model_version": version,
            "model_name": artifact["name"],
            "distance_km": round(dist, 2),
            "predicted_eta_min": pred_round,
            "confidence_low_min": low,
            "confidence_high_min": high,
            "confidence_level": "80% interval (test residual std)",
            "promised_eta_min": int(promised_eta_min),
            "expected_delay_min": expected_delay,
            "risk_level": risk_level,
            "delay_reason": delay_reason,
            "top_factors": top_factors,
            "input_features": raw_inputs_bool,
        }


ml_service = MLService()
