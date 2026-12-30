"""ML Model Registry, comparison metrics, version switching & live What-If ETA prediction."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.ml_service import ml_service
from app.models import ModelMetric, Restaurant
from app.schemas import PredictionRequest

router = APIRouter(prefix="/api/models", tags=["ML Engine"])


@router.get("")
def get_models_summary():
    if not ml_service.loaded:
        raise HTTPException(status_code=503, detail="ML models not trained yet. Run `python ml/train.py`.")
    return {
        "active_model_version": ml_service.active_version,
        "dataset_file": ml_service.metadata.get("dataset_file"),
        "raw_rows": ml_service.metadata.get("raw_rows"),
        "clean_rows": ml_service.metadata.get("clean_rows"),
        "dropped_rows": ml_service.metadata.get("dropped_rows"),
        "split_strategy": ml_service.metadata.get("split_strategy"),
        "leakage_note": ml_service.metadata.get("leakage_note"),
        "models": ml_service.list_models(),
    }


@router.post("/activate/{model_version}")
def activate_model_version(model_version: str, db: Session = Depends(get_db)):
    if not ml_service.loaded:
        raise HTTPException(status_code=503, detail="ML models not loaded")
    try:
        info = ml_service.switch_active_model(model_version)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    # Persist active flag in DB registry
    db.query(ModelMetric).update({ModelMetric.is_active: False})
    row = db.query(ModelMetric).filter(ModelMetric.model_version == model_version).first()
    if row:
        row.is_active = True
    db.commit()
    return {"active_model_version": model_version, "model": info}


@router.post("/predict")
def predict_eta(payload: PredictionRequest, db: Session = Depends(get_db)):
    if not ml_service.loaded:
        raise HTTPException(status_code=503, detail="ML models not trained yet.")

    med_thresh = 3
    high_thresh = 10
    rlat, rlon = payload.restaurant_lat, payload.restaurant_lon
    city_code, city_type = payload.city_code, payload.city_type

    if payload.restaurant_id:
        rest = db.query(Restaurant).filter(Restaurant.id == payload.restaurant_id).first()
        if rest:
            rlat, rlon = rest.latitude, rest.longitude
            city_code, city_type = rest.city_code, rest.city_type
            med_thresh = rest.medium_delay_threshold
            high_thresh = rest.high_delay_threshold

    result = ml_service.predict(
        restaurant_lat=rlat,
        restaurant_lon=rlon,
        customer_lat=payload.customer_lat,
        customer_lon=payload.customer_lon,
        weather=payload.weather,
        traffic=payload.traffic,
        city_type=city_type,
        city_code=city_code,
        order_type=payload.order_type,
        vehicle_type=payload.vehicle_type,
        vehicle_condition=payload.vehicle_condition,
        rider_age=payload.rider_age,
        rider_rating=payload.rider_rating,
        multiple_deliveries=payload.multiple_deliveries,
        festival=payload.festival,
        prep_time_min=payload.prep_time_min,
        order_hour=payload.order_hour,
        day_of_week=payload.day_of_week,
        promised_eta_min=payload.promised_eta_min,
        medium_threshold=med_thresh,
        high_threshold=high_thresh,
        model_version=payload.model_version,
    )
    return result
