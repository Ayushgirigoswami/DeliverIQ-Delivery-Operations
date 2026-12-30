"""Smart Order Management CRUD, lifecycle tracking, ML prediction & rider assignment."""
from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload

from app.auth import check_restaurant_access, get_optional_user, resolve_restaurant_scope
from app.database import get_db
from app.models import DelayAlert, Order, Prediction, Restaurant, User, WorkflowLog
from app.schemas import AssignRiderRequest, OrderCreate, OrderOut, OrderUpdate
from app.services.operations import (
    assign_rider_to_order,
    generate_order_code,
    record_actual_delivery_outcome,
    run_prediction_for_order,
    score_rider_recommendations,
    serialize_alert,
    serialize_order,
)
from ml.features import haversine_km

router = APIRouter(prefix="/api/orders", tags=["Orders"])


@router.get("", response_model=list[OrderOut])
def list_orders(
    restaurant_id: Optional[int] = Query(default=None),
    status: Optional[str] = Query(default=None),
    risk_level: Optional[str] = Query(default=None),
    include_simulated: bool = Query(default=True),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    eff_rest_id = resolve_restaurant_scope(current_user, restaurant_id)
    q = db.query(Order).options(joinedload(Order.restaurant), joinedload(Order.assigned_rider))
    if eff_rest_id:
        q = q.filter(Order.restaurant_id == eff_rest_id)
    if status:
        if status.upper() == "ACTIVE":
            q = q.filter(Order.status.in_(["PLACED", "PREPARING", "READY", "PICKED_UP"]))
        else:
            q = q.filter(Order.status == status.upper())
    if risk_level:
        q = q.filter(Order.risk_level == risk_level.upper())
    if not include_simulated:
        q = q.filter(Order.is_simulated.is_(False))
    orders = q.order_by(Order.created_at.desc()).limit(limit).all()
    return [serialize_order(o) for o in orders]


@router.get("/{order_id}")
def get_order_detail(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    order = (
        db.query(Order)
        .options(joinedload(Order.restaurant), joinedload(Order.assigned_rider))
        .filter(Order.id == order_id)
        .first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    check_restaurant_access(current_user, order.restaurant_id)

    latest_pred = (
        db.query(Prediction)
        .filter(Prediction.order_id == order.id)
        .order_by(Prediction.created_at.desc())
        .first()
    )
    alerts = db.query(DelayAlert).filter(DelayAlert.order_id == order.id).order_by(DelayAlert.created_at.desc()).all()
    logs = db.query(WorkflowLog).filter(WorkflowLog.order_id == order.id).order_by(WorkflowLog.created_at.desc()).all()
    recs = score_rider_recommendations(db, order.restaurant, traffic=order.traffic) if order.restaurant else []

    return {
        "order": serialize_order(order),
        "latest_prediction": {
            "model_version": latest_pred.model_version,
            "model_name": latest_pred.model_name,
            "predicted_eta_min": latest_pred.predicted_eta_min,
            "confidence_low_min": latest_pred.confidence_low_min,
            "confidence_high_min": latest_pred.confidence_high_min,
            "top_factors": latest_pred.top_factors_json or [],
        } if latest_pred else None,
        "recommended_riders": recs,
        "alerts": [serialize_alert(a) for a in alerts],
        "workflow_logs": [
            {
                "id": l.id,
                "event_type": l.event_type,
                "status": l.status,
                "summary": l.summary,
                "details": l.details_json,
                "created_at": l.created_at,
            }
            for l in logs
        ],
    }


@router.post("", status_code=201)
def create_order(
    payload: OrderCreate,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    check_restaurant_access(current_user, payload.restaurant_id)
    rest = db.query(Restaurant).filter(Restaurant.id == payload.restaurant_id).first()
    if not rest:
        raise HTTPException(status_code=404, detail="Restaurant not found")

    now = datetime.now(timezone.utc)
    dist_km = round(haversine_km(rest.latitude, rest.longitude, payload.customer_lat, payload.customer_lon), 2)
    dist_km = max(0.2, min(45.0, dist_km))
    ext_id = payload.external_order_id or generate_order_code("ORD")

    if db.query(Order).filter(Order.external_order_id == ext_id).first():
        raise HTTPException(status_code=400, detail=f"Order ID '{ext_id}' already exists")

    order = Order(
        external_order_id=ext_id,
        restaurant_id=rest.id,
        customer_name=payload.customer_name.strip(),
        customer_address=payload.customer_address,
        customer_lat=payload.customer_lat,
        customer_lon=payload.customer_lon,
        distance_km=dist_km,
        order_type=payload.order_type,
        weather=payload.weather,
        traffic=payload.traffic,
        festival=payload.festival,
        city_type=rest.city_type,
        city_code=rest.city_code,
        multiple_deliveries=payload.multiple_deliveries,
        prep_time_min=payload.prep_time_min or rest.default_prep_time_min,
        promised_eta_min=payload.promised_eta_min or rest.promised_eta_default,
        order_hour=payload.order_hour if payload.order_hour is not None else now.hour,
        day_of_week=payload.day_of_week if payload.day_of_week is not None else now.weekday(),
        status="PLACED",
        is_simulated=payload.is_simulated,
        source="dashboard",
        notes=payload.notes,
    )
    db.add(order)
    db.flush()

    pred_result, alert, recs = run_prediction_for_order(db, order, rest, trigger_workflows=True)
    if payload.auto_assign_rider and recs:
        assign_rider_to_order(
            db, order, recs[0]["rider_id"], assigned_by="auto_dispatch", reason="Auto-assigned best scored rider at order creation"
        )

    db.commit()
    db.refresh(order)
    return {
        "order": serialize_order(order),
        "prediction": pred_result,
        "alert": serialize_alert(alert) if alert else None,
        "recommended_riders": recs,
    }


@router.patch("/{order_id}")
def update_order(
    order_id: int,
    payload: OrderUpdate,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    check_restaurant_access(current_user, order.restaurant_id)
    rest = db.query(Restaurant).filter(Restaurant.id == order.restaurant_id).first()

    repredict = False
    updates = payload.model_dump(exclude_unset=True)
    actual_eta = updates.pop("actual_eta_min", None)
    new_status = updates.pop("status", None)

    for k, v in updates.items():
        if getattr(order, k) != v:
            setattr(order, k, v)
            if k in {"weather", "traffic", "promised_eta_min", "prep_time_min", "multiple_deliveries"}:
                repredict = True

    if new_status:
        order.status = new_status.upper()

    if repredict and order.status != "DELIVERED":
        run_prediction_for_order(db, order, rest, trigger_workflows=True)

    if actual_eta is not None:
        record_actual_delivery_outcome(db, order, actual_eta)
    elif new_status and new_status.upper() == "DELIVERED" and order.actual_eta_min is None:
        # Record actual ETA equal to elapsed or predicted fallback if user did not enter exact value
        fallback_actual = round((order.predicted_eta_min or order.promised_eta_min), 1)
        record_actual_delivery_outcome(db, order, fallback_actual)

    db.commit()
    db.refresh(order)
    return {"order": serialize_order(order)}


@router.post("/{order_id}/predict")
def repredict_order(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    """Re-run ML ETA prediction on an order (safe & idempotent for alerts!)."""
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    check_restaurant_access(current_user, order.restaurant_id)
    rest = db.query(Restaurant).filter(Restaurant.id == order.restaurant_id).first()
    pred_result, alert, recs = run_prediction_for_order(db, order, rest, trigger_workflows=True)
    db.commit()
    db.refresh(order)
    return {
        "order": serialize_order(order),
        "prediction": pred_result,
        "alert": serialize_alert(alert) if alert else None,
        "recommended_riders": recs,
    }


@router.post("/{order_id}/assign-rider")
def assign_rider(
    order_id: int,
    payload: AssignRiderRequest,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    check_restaurant_access(current_user, order.restaurant_id)
    rest = db.query(Restaurant).filter(Restaurant.id == order.restaurant_id).first()

    actor = current_user.full_name if current_user else "ops_manager"
    try:
        assignment = assign_rider_to_order(db, order, payload.rider_id, assigned_by=actor, reason=payload.reason)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    # Refresh prediction with the assigned rider's real rating/vehicle attributes
    pred_result, _, _ = run_prediction_for_order(db, order, rest, trigger_workflows=True)
    db.commit()
    db.refresh(order)
    return {
        "order": serialize_order(order),
        "assignment": {
            "id": assignment.id,
            "rider_id": assignment.rider_id,
            "distance_to_restaurant_km": assignment.distance_to_restaurant_km,
            "score": assignment.score,
            "is_recommended": assignment.is_recommended,
            "is_override": assignment.is_override,
            "reason": assignment.reason,
        },
        "updated_prediction": pred_result,
    }


@router.delete("/{order_id}")
def delete_order(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    check_restaurant_access(current_user, order.restaurant_id)
    db.delete(order)
    db.commit()
    return {"deleted": True, "order_id": order_id}
