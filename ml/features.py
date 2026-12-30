"""Shared feature engineering & data cleaning for training and live inference.

Zero training/serving skew: both `ml/train.py` and `app/ml_service.py` call these functions.
"""
import math
import re
from typing import Any
import numpy as np
import pandas as pd

TRAFFIC_MAP = {
    "Low": 1,
    "Medium": 2,
    "High": 3,
    "Jam": 4,
}

WEATHER_MAP = {
    "Sunny": 1,
    "Cloudy": 2,
    "Windy": 3,
    "Fog": 3,
    "Sandstorms": 4,
    "Stormy": 4,
}

CITY_NAME_FIX = {
    "Metropolitian": "Metropolitan",
    "Metropolitan": "Metropolitan",
    "Urban": "Urban",
    "Semi-Urban": "Semi-Urban",
}

NUMERIC_FEATURES = [
    "distance_km",
    "rider_age",
    "rider_rating",
    "vehicle_condition",
    "multiple_deliveries",
    "prep_time_min",
    "order_hour",
    "day_of_week",
    "is_weekend",
    "is_peak_hour",
    "hour_sin",
    "hour_cos",
    "traffic_severity",
    "weather_severity",
    "distance_x_traffic",
    "distance_x_weather",
    "distance_x_multiple",
    "festival_flag",
    "hist_city_avg_min",
    "hist_city_traffic_avg_min",
]

CATEGORICAL_FEATURES = [
    "weather",
    "traffic",
    "order_type",
    "vehicle_type",
    "city_type",
    "city_code",
]

ALL_MODEL_FEATURES = NUMERIC_FEATURES + CATEGORICAL_FEATURES

FEATURE_LABELS = {
    "distance_km": "Delivery Distance (km)",
    "rider_age": "Rider Age",
    "rider_rating": "Rider Rating",
    "vehicle_condition": "Vehicle Condition",
    "multiple_deliveries": "Batched Deliveries",
    "prep_time_min": "Kitchen Prep Time (min)",
    "order_hour": "Order Hour",
    "day_of_week": "Day of Week",
    "is_weekend": "Weekend Order",
    "is_peak_hour": "Peak Hour (Lunch/Dinner)",
    "hour_sin": "Time of Day (sin)",
    "hour_cos": "Time of Day (cos)",
    "traffic_severity": "Traffic Severity",
    "weather_severity": "Weather Severity",
    "distance_x_traffic": "Distance × Traffic Load",
    "distance_x_weather": "Distance × Weather Risk",
    "distance_x_multiple": "Distance × Multi-Drop",
    "festival_flag": "Festival Surge",
    "hist_city_avg_min": "City Historical Baseline",
    "hist_city_traffic_avg_min": "City × Traffic Baseline",
    "weather": "Weather Condition",
    "traffic": "Traffic Density",
    "order_type": "Order Type",
    "vehicle_type": "Vehicle Type",
    "city_type": "City Tier",
    "city_code": "City",
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in kilometers between two GPS points."""
    r = 6371.0
    p1 = math.radians(float(lat1))
    p2 = math.radians(float(lat2))
    dp = math.radians(float(lat2) - float(lat1))
    dl = math.radians(float(lon2) - float(lon1))
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return r * c


def vectorized_haversine_km(lat1, lon1, lat2, lon2) -> np.ndarray:
    """Vectorized Haversine distance in km (uses abs on Zomato corrupted signs safely)."""
    r = 6371.0
    p1 = np.radians(np.abs(np.asarray(lat1, dtype=float)))
    p2 = np.radians(np.abs(np.asarray(lat2, dtype=float)))
    l1 = np.radians(np.abs(np.asarray(lon1, dtype=float)))
    l2 = np.radians(np.abs(np.asarray(lon2, dtype=float)))
    dp = p2 - p1
    dl = l2 - l1
    a = np.sin(dp / 2.0) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2.0) ** 2
    c = 2.0 * np.arctan2(np.sqrt(a), np.sqrt(np.clip(1.0 - a, 0.0, 1.0)))
    return r * c


def parse_excel_or_hhmm_minutes(val: Any) -> float | None:
    """Parse time values that may be 'HH:MM', 'HH:MM:SS', or Excel day fraction (e.g. 0.45833)."""
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return None
    s = str(val).strip()
    if not s or s.lower() in {"nan", "null", "none"}:
        return None
    if ":" in s:
        parts = s.split(":")
        try:
            hh = int(parts[0]) % 24
            mm = int(parts[1]) % 60
            return float(hh * 60 + mm)
        except ValueError:
            return None
    try:
        frac = float(s)
        if 0.0 <= frac <= 1.5:
            mins = round((frac % 1.0) * 1440.0)
            return float(mins % 1440)
    except ValueError:
        return None
    return None


def extract_city_code(delivery_person_id: Any) -> str:
    if not delivery_person_id:
        return "OTHER"
    s = str(delivery_person_id).strip().upper()
    m = re.match(r"^([A-Z]+)RES", s)
    return m.group(1) if m else "OTHER"


def normalize_str(val: Any, default: str) -> str:
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return default
    s = str(val).strip()
    if not s or s.lower() in {"nan", "null", "none"}:
        return default
    return s


def clean_zomato_dataframe(raw_df: pd.DataFrame) -> pd.DataFrame:
    """Clean raw Zomato Dataset.csv and derive base non-leaky features."""
    df = raw_df.copy()
    df.columns = [c.strip() for c in df.columns]

    # Target
    target_col = "Time_taken (min)"
    df[target_col] = pd.to_numeric(
        df[target_col].astype(str).str.replace(r"[^0-9.]", "", regex=True),
        errors="coerce",
    )
    df = df.dropna(subset=[target_col]).copy()
    df["actual_delivery_time_min"] = df[target_col].astype(float)

    # Filter clearly impossible targets
    df = df[(df["actual_delivery_time_min"] >= 5) & (df["actual_delivery_time_min"] <= 120)].copy()

    # Strings & categoricals
    df["weather"] = df["Weather_conditions"].apply(lambda v: normalize_str(v, "Unknown")).str.replace("conditions ", "", regex=False).str.strip()
    df["traffic"] = df["Road_traffic_density"].apply(lambda v: normalize_str(v, "Unknown"))
    df["order_type"] = df["Type_of_order"].apply(lambda v: normalize_str(v, "Meal"))
    df["vehicle_type"] = df["Type_of_vehicle"].apply(lambda v: normalize_str(v, "motorcycle"))
    df["festival"] = df["Festival"].apply(lambda v: normalize_str(v, "No"))
    df["city_type"] = df["City"].apply(lambda v: CITY_NAME_FIX.get(normalize_str(v, "Metropolitan"), "Metropolitan"))
    df["city_code"] = df["Delivery_person_ID"].apply(extract_city_code)

    # Numeric cleanup
    df["rider_age"] = pd.to_numeric(df["Delivery_person_Age"], errors="coerce")
    df["rider_rating"] = pd.to_numeric(df["Delivery_person_Ratings"], errors="coerce")
    df.loc[df["rider_rating"] > 5.0, "rider_rating"] = 5.0
    df.loc[df["rider_rating"] < 1.0, "rider_rating"] = np.nan
    df["vehicle_condition"] = pd.to_numeric(df["Vehicle_condition"], errors="coerce").fillna(1).clip(0, 2)
    df["multiple_deliveries"] = pd.to_numeric(df["multiple_deliveries"], errors="coerce")

    # Coordinates & distance (handle (0, 0) + small offset gracefully — Zomato encodes delta directly)
    for col in ["Restaurant_latitude", "Restaurant_longitude", "Delivery_location_latitude", "Delivery_location_longitude"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
    dist = vectorized_haversine_km(
        df["Restaurant_latitude"],
        df["Restaurant_longitude"],
        df["Delivery_location_latitude"],
        df["Delivery_location_longitude"],
    )
    df["distance_km"] = np.round(dist, 3)
    # Remove extreme corrupt GPS distances (> 50 km in city food delivery)
    df = df[(df["distance_km"] >= 0.1) & (df["distance_km"] <= 50.0)].copy()

    # Date & time parsing (supports Excel fractions!)
    df["order_date"] = pd.to_datetime(df["Order_Date"], format="%d-%m-%Y", errors="coerce")
    df["order_mins"] = df["Time_Orderd"].apply(parse_excel_or_hhmm_minutes)
    df["picked_mins"] = df["Time_Order_picked"].apply(parse_excel_or_hhmm_minutes)

    # Infer missing order_mins from picked_mins - 10 min where available
    missing_order = df["order_mins"].isna() & df["picked_mins"].notna()
    df.loc[missing_order, "order_mins"] = (df.loc[missing_order, "picked_mins"] - 10.0) % 1440.0

    # Preparation time (handle midnight wrap-around safely)
    raw_prep = (df["picked_mins"] - df["order_mins"]) % 1440.0
    raw_prep = raw_prep.where((raw_prep >= 2.0) & (raw_prep <= 60.0), np.nan)
    df["prep_time_min"] = raw_prep

    df["order_hour"] = np.floor(df["order_mins"].fillna(19 * 60) / 60.0).astype(int) % 24
    df["day_of_week"] = df["order_date"].dt.dayofweek.fillna(4).astype(int)
    df["date_str"] = df["order_date"].dt.strftime("%Y-%m-%d").fillna("2022-03-15")

    # Sort chronologically for leak-free temporal split
    df = df.sort_values(["order_date", "order_mins"], na_position="first").reset_index(drop=True)
    return df


def compute_historical_priors(train_df: pd.DataFrame, smoothing_m: float = 20.0) -> dict[str, Any]:
    """Compute leak-free historical delivery baseline priors STRICTLY on train split."""
    global_mean = float(train_df["actual_delivery_time_min"].mean())

    city_stats = train_df.groupby("city_code")["actual_delivery_time_min"].agg(["mean", "count"])
    city_map = {}
    for code, row in city_stats.iterrows():
        city_map[str(code)] = float(
            (row["count"] * row["mean"] + smoothing_m * global_mean) / (row["count"] + smoothing_m)
        )

    ct_stats = train_df.groupby(["city_code", "traffic"])["actual_delivery_time_min"].agg(["mean", "count"])
    ct_map = {}
    for (code, traffic), row in ct_stats.iterrows():
        parent = city_map.get(str(code), global_mean)
        ct_map[f"{code}__{traffic}"] = float(
            (row["count"] * row["mean"] + smoothing_m * parent) / (row["count"] + smoothing_m)
        )

    medians = {
        "rider_age": float(train_df["rider_age"].median()),
        "rider_rating": float(train_df["rider_rating"].median()),
        "multiple_deliveries": float(train_df["multiple_deliveries"].median()),
        "prep_time_min": float(train_df["prep_time_min"].median()),
    }
    return {
        "global_mean": global_mean,
        "city_map": city_map,
        "city_traffic_map": ct_map,
        "medians": medians,
    }


def apply_feature_engineering(df: pd.DataFrame, priors: dict[str, Any]) -> pd.DataFrame:
    """Build exact model feature matrix using train-only priors & medians."""
    out = df.copy()
    medians = priors["medians"]
    global_mean = priors["global_mean"]
    city_map = priors["city_map"]
    ct_map = priors["city_traffic_map"]

    out["rider_age"] = pd.to_numeric(out["rider_age"], errors="coerce").fillna(medians["rider_age"]).clip(15, 65)
    out["rider_rating"] = pd.to_numeric(out["rider_rating"], errors="coerce").fillna(medians["rider_rating"]).clip(1.0, 5.0)
    out["vehicle_condition"] = pd.to_numeric(out["vehicle_condition"], errors="coerce").fillna(1).clip(0, 2)
    out["multiple_deliveries"] = pd.to_numeric(out["multiple_deliveries"], errors="coerce").fillna(medians["multiple_deliveries"]).clip(0, 4)
    out["prep_time_min"] = pd.to_numeric(out["prep_time_min"], errors="coerce").fillna(medians["prep_time_min"]).clip(2, 60)
    out["distance_km"] = pd.to_numeric(out["distance_km"], errors="coerce").fillna(6.0).clip(0.1, 50.0)
    out["order_hour"] = pd.to_numeric(out["order_hour"], errors="coerce").fillna(19).astype(int) % 24
    out["day_of_week"] = pd.to_numeric(out["day_of_week"], errors="coerce").fillna(4).astype(int) % 7

    out["is_weekend"] = (out["day_of_week"] >= 5).astype(int)
    out["is_peak_hour"] = out["order_hour"].isin([12, 13, 14, 19, 20, 21, 22]).astype(int)
    out["hour_sin"] = np.sin(2.0 * np.pi * out["order_hour"] / 24.0)
    out["hour_cos"] = np.cos(2.0 * np.pi * out["order_hour"] / 24.0)

    out["weather"] = out["weather"].astype(str).str.strip().replace({"": "Sunny", "nan": "Sunny", "Unknown": "Sunny"})
    out["traffic"] = out["traffic"].astype(str).str.strip().replace({"": "Medium", "nan": "Medium", "Unknown": "Medium"})
    out["order_type"] = out["order_type"].astype(str).str.strip().replace({"": "Meal", "nan": "Meal"})
    out["vehicle_type"] = out["vehicle_type"].astype(str).str.strip().replace({"": "motorcycle", "nan": "motorcycle"})
    out["city_type"] = out["city_type"].astype(str).str.strip().apply(lambda v: CITY_NAME_FIX.get(v, v))
    out["city_code"] = out["city_code"].astype(str).str.strip().str.upper()

    out["traffic_severity"] = out["traffic"].map(TRAFFIC_MAP).fillna(2).astype(float)
    out["weather_severity"] = out["weather"].map(WEATHER_MAP).fillna(2).astype(float)
    out["distance_x_traffic"] = out["distance_km"] * out["traffic_severity"]
    out["distance_x_weather"] = out["distance_km"] * out["weather_severity"]
    out["distance_x_multiple"] = out["distance_km"] * (1.0 + out["multiple_deliveries"])

    fest_vals = out["festival"].astype(str).str.strip().str.lower()
    out["festival_flag"] = fest_vals.isin(["yes", "true", "1"]).astype(int)

    out["hist_city_avg_min"] = out["city_code"].map(city_map).fillna(global_mean)
    keys = out["city_code"] + "__" + out["traffic"]
    out["hist_city_traffic_avg_min"] = keys.map(ct_map).fillna(out["hist_city_avg_min"])

    return out[ALL_MODEL_FEATURES]
