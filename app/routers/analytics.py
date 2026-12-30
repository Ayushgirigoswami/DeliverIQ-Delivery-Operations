"""Dashboard KPIs, operational monitoring & real Zomato dataset analytics."""
from typing import Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth import get_optional_user, resolve_restaurant_scope
from app.ml_service import ml_service
from app.models import DelayAlert, Order, Prediction, Restaurant, Rider, User
from app.database import get_db

router = APIRouter(prefix="/api/analytics", tags=["Analytics"])


@router.get("/overview")
def get_overview_kpis(
    restaurant_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    eff_rest_id = resolve_restaurant_scope(current_user, restaurant_id)

    order_q = db.query(Order)
    rider_q = db.query(Rider)
    alert_q = db.query(DelayAlert)
    pred_q = db.query(Prediction)
    rest_q = db.query(Restaurant)

    if eff_rest_id:
        order_q = order_q.filter(Order.restaurant_id == eff_rest_id)
        rider_q = rider_q.filter(Rider.restaurant_id == eff_rest_id)
        alert_q = alert_q.filter(DelayAlert.restaurant_id == eff_rest_id)
        pred_q = pred_q.filter(Prediction.restaurant_id == eff_rest_id)
        rest_q = rest_q.filter(Restaurant.id == eff_rest_id)

    orders = order_q.all()
    riders = rider_q.all()
    open_alerts = alert_q.filter(DelayAlert.status == "OPEN").count()
    restaurants = rest_q.all()

    total_orders = len(orders)
    active_orders = [o for o in orders if o.status in {"PLACED", "PREPARING", "READY", "PICKED_UP"}]
    completed_orders = [o for o in orders if o.status == "DELIVERED" and o.actual_eta_min is not None]
    delayed_active = [o for o in active_orders if o.risk_level in {"HIGH", "MEDIUM"}]
    high_risk_active = [o for o in active_orders if o.risk_level == "HIGH"]

    on_time_count = sum(1 for o in completed_orders if o.actual_eta_min <= o.promised_eta_min)
    on_time_pct = round((on_time_count / len(completed_orders)) * 100.0, 1) if completed_orders else 0.0

    avg_delivery_min = (
        round(sum(o.actual_eta_min for o in completed_orders) / len(completed_orders), 1)
        if completed_orders
        else (
            round(sum(o.predicted_eta_min for o in orders if o.predicted_eta_min) / max(1, sum(1 for o in orders if o.predicted_eta_min)), 1)
        )
    )

    err_values = [abs(o.actual_eta_min - o.predicted_eta_min) for o in completed_orders if o.predicted_eta_min is not None]
    avg_pred_error = round(sum(err_values) / len(err_values), 2) if err_values else None

    online_riders = [r for r in riders if r.status != "OFFLINE"]
    busy_riders = [r for r in online_riders if r.active_orders_count > 0 or r.status == "BUSY"]
    rider_utilization = round((len(busy_riders) / len(online_riders)) * 100.0, 1) if online_riders else 0.0

    # Restaurant performance comparison
    rest_perf = []
    all_rests = db.query(Restaurant).all() if not eff_rest_id else restaurants
    for r in all_rests:
        r_orders = [o for o in orders if o.restaurant_id == r.id]
        r_comp = [o for o in r_orders if o.status == "DELIVERED" and o.actual_eta_min is not None]
        r_late = sum(1 for o in r_orders if o.risk_level == "HIGH")
        r_avg = round(sum(o.actual_eta_min for o in r_comp) / len(r_comp), 1) if r_comp else (
            round(sum(o.predicted_eta_min for o in r_orders if o.predicted_eta_min) / max(1, len(r_orders)), 1) if r_orders else 0.0
        )
        r_ot = round((sum(1 for o in r_comp if o.actual_eta_min <= o.promised_eta_min) / len(r_comp)) * 100.0, 1) if r_comp else 0.0
        rest_perf.append({
            "restaurant_id": r.id,
            "name": r.name,
            "city_code": r.city_code,
            "total_orders": len(r_orders),
            "high_risk_orders": r_late,
            "avg_delivery_min": r_avg,
            "on_time_rate_pct": r_ot,
        })

    # Live prediction vs actual scatter from completed orders in DB
    live_monitoring = [
        {
            "external_order_id": o.external_order_id,
            "predicted": o.predicted_eta_min,
            "actual": o.actual_eta_min,
            "error": round(o.actual_eta_min - o.predicted_eta_min, 2) if o.predicted_eta_min else 0.0,
            "traffic": o.traffic,
            "weather": o.weather,
        }
        for o in completed_orders[-40:]
        if o.predicted_eta_min is not None
    ]

    active_model_info = ml_service.get_model_info() if ml_service.loaded else {}

    return {
        "kpis": {
            "total_orders": total_orders,
            "active_orders": len(active_orders),
            "completed_orders": len(completed_orders),
            "delayed_risk_orders": len(delayed_active),
            "high_risk_orders": len(high_risk_active),
            "open_alerts": open_alerts,
            "avg_delivery_time_min": avg_delivery_min,
            "on_time_delivery_pct": on_time_pct,
            "avg_prediction_error_min": avg_pred_error,
            "rider_utilization_pct": rider_utilization,
            "total_riders": len(riders),
            "online_riders": len(online_riders),
        },
        "active_model": {
            "version": active_model_info.get("model_version"),
            "name": active_model_info.get("model_name"),
            "mae": active_model_info.get("mae"),
            "rmse": active_model_info.get("rmse"),
            "r2": active_model_info.get("r2"),
        },
        "restaurant_comparison": rest_perf,
        "live_pred_vs_actual": live_monitoring,
    }


@router.get("/dataset")
def get_dataset_analytics():
    """Return real EDA aggregates across the full cleaned Zomato Dataset.csv."""
    if not ml_service.loaded:
        return {}
    return ml_service.dataset_analytics
