"""Core DeliverIQ operational logic: risk engine, idempotent alerts, rider scoring & workflows."""
import math
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Optional
import httpx
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ml_service import ml_service
from app.models import (
    AutomationRule,
    DelayAlert,
    Integration,
    Order,
    Prediction,
    Restaurant,
    Rider,
    RiderAssignment,
    WebhookEvent,
    WorkflowLog,
)
from ml.features import haversine_km

ORDER_STATUS_FLOW = ["PLACED", "PREPARING", "READY", "PICKED_UP", "DELIVERED"]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def generate_order_code(prefix: str = "ORD") -> str:
    return f"{prefix}-{secrets.randbelow(9000) + 1000}-{secrets.token_hex(2).upper()}"


def score_rider_recommendations(
    db: Session,
    restaurant: Restaurant,
    traffic: str = "Medium",
    include_offline: bool = False,
) -> list[dict[str, Any]]:
    """Rank riders using multi-factor operational scoring (distance, workload, rating, vehicle condition)."""
    query = db.query(Rider).filter(Rider.restaurant_id == restaurant.id)
    if not include_offline:
        query = query.filter(Rider.status != "OFFLINE")
    riders = query.all()
    if not riders:
        return []

    scored = []
    for r in riders:
        dist_km = haversine_km(r.current_lat, r.current_lon, restaurant.latitude, restaurant.longitude)
        # Higher score is better (0..100 scale)
        dist_penalty = min(45.0, dist_km * 7.5)
        workload_penalty = r.active_orders_count * 16.0
        status_penalty = 0.0 if r.status == "AVAILABLE" else (18.0 if r.status == "BUSY" else 50.0)
        rating_bonus = max(0.0, (r.rating - 3.5) * 8.0)
        vehicle_bonus = r.vehicle_condition * 3.5
        if traffic in {"High", "Jam"} and r.vehicle_type in {"electric_scooter", "scooter"}:
            vehicle_bonus += 2.5

        score = round(max(1.0, min(99.9, 82.0 - dist_penalty - workload_penalty - status_penalty + rating_bonus + vehicle_bonus)), 1)

        reasons = [f"{dist_km:.1f} km away"]
        if r.active_orders_count == 0:
            reasons.append("0 active orders")
        else:
            reasons.append(f"{r.active_orders_count} active order(s)")
        reasons.append(f"{r.rating:.1f}★ rating")
        if r.status == "AVAILABLE":
            reasons.append("available now")

        scored.append({
            "rider_id": r.id,
            "code": r.code,
            "name": r.name,
            "vehicle_type": r.vehicle_type,
            "vehicle_condition": r.vehicle_condition,
            "rating": r.rating,
            "status": r.status,
            "active_orders_count": r.active_orders_count,
            "distance_to_restaurant_km": round(dist_km, 2),
            "score": score,
            "is_best": False,
            "reason": ", ".join(reasons),
        })

    scored.sort(key=lambda x: x["score"], reverse=True)
    if scored:
        scored[0]["is_best"] = True
    return scored


def assign_rider_to_order(
    db: Session,
    order: Order,
    rider_id: int,
    assigned_by: str = "manager",
    reason: Optional[str] = None,
) -> RiderAssignment:
    restaurant = db.query(Restaurant).filter(Restaurant.id == order.restaurant_id).first()
    rider = db.query(Rider).filter(Rider.id == rider_id, Rider.restaurant_id == order.restaurant_id).first()
    if not rider or not restaurant:
        raise ValueError("Rider not found for this restaurant")

    # Decrement previous rider workload if reassigned
    if order.assigned_rider_id and order.assigned_rider_id != rider.id:
        prev = db.query(Rider).filter(Rider.id == order.assigned_rider_id).first()
        if prev:
            prev.active_orders_count = max(0, prev.active_orders_count - 1)
            if prev.active_orders_count == 0 and prev.status == "BUSY":
                prev.status = "AVAILABLE"

    recs = score_rider_recommendations(db, restaurant, traffic=order.traffic, include_offline=True)
    best_id = recs[0]["rider_id"] if recs else None
    chosen = next((r for r in recs if r["rider_id"] == rider.id), None)

    dist_km = chosen["distance_to_restaurant_km"] if chosen else haversine_km(
        rider.current_lat, rider.current_lon, restaurant.latitude, restaurant.longitude
    )
    score = chosen["score"] if chosen else 50.0
    is_rec = (rider.id == best_id)
    is_override = (best_id is not None and rider.id != best_id)

    order.assigned_rider_id = rider.id
    order.vehicle_type = rider.vehicle_type
    order.vehicle_condition = rider.vehicle_condition
    order.rider_age = rider.age
    order.rider_rating = rider.rating

    if order.status != "DELIVERED":
        rider.active_orders_count += 1
        if rider.active_orders_count >= 2:
            rider.status = "BUSY"

    assignment = RiderAssignment(
        order_id=order.id,
        rider_id=rider.id,
        restaurant_id=order.restaurant_id,
        distance_to_restaurant_km=dist_km,
        score=score,
        is_recommended=is_rec,
        is_override=is_override,
        reason=reason or ("Assigned top ML/rule recommendation" if is_rec else "Manual override by operator"),
        assigned_by=assigned_by,
    )
    db.add(assignment)

    db.add(WorkflowLog(
        restaurant_id=order.restaurant_id,
        order_id=order.id,
        event_type="RIDER_ASSIGNED",
        status="SUCCESS",
        summary=f"Assigned {rider.name} ({rider.code}) to {order.external_order_id}" + (" [override]" if is_override else " [recommended]"),
        details_json={"rider_id": rider.id, "score": score, "distance_km": dist_km, "is_override": is_override},
        is_simulated=order.is_simulated,
    ))
    db.flush()
    return assignment


def create_idempotent_delay_alert(
    db: Session,
    order: Order,
    restaurant: Restaurant,
    prediction_result: dict[str, Any],
    recommended_rider: Optional[dict[str, Any]] = None,
) -> tuple[Optional[DelayAlert], bool]:
    """Create a delay alert idempotently so repeated predictions NEVER create duplicates."""
    risk = prediction_result["risk_level"]
    if risk == "LOW" or not restaurant.auto_alert_enabled:
        return None, False

    # Idempotency key ties alert to order + risk tier (only 1 alert per order per risk bucket)
    idem_key = f"order:{order.id}:risk:{risk}"
    existing = db.query(DelayAlert).filter(DelayAlert.idempotency_key == idem_key).first()
    if existing:
        # Update numeric estimate cleanly if still open without duplicating
        if existing.status == "OPEN":
            existing.predicted_eta_min = prediction_result["predicted_eta_min"]
            existing.predicted_delay_min = prediction_result["expected_delay_min"]
            existing.reason_summary = prediction_result["delay_reason"]
            if recommended_rider:
                existing.recommended_rider_id = recommended_rider["rider_id"]
        return existing, False

    suggested_eta = int(math.ceil(prediction_result["predicted_eta_min"] / 5.0) * 5)
    delay_val = max(0.0, prediction_result["expected_delay_min"])
    title = f"{risk.title()} Delay Risk · {order.external_order_id} (+{delay_val:.0f} min)"
    message = (
        f"Predicted ETA is {prediction_result['predicted_eta_min']:.0f} min vs "
        f"{order.promised_eta_min} min promised. "
        + (f"Recommended rider: {recommended_rider['name']} ({recommended_rider['distance_to_restaurant_km']:.1f} km away)." if recommended_rider else "Assign an available rider to recover ETA.")
    )

    alert = DelayAlert(
        order_id=order.id,
        restaurant_id=restaurant.id,
        idempotency_key=idem_key,
        risk_level=risk,
        predicted_eta_min=prediction_result["predicted_eta_min"],
        promised_eta_min=order.promised_eta_min,
        predicted_delay_min=round(delay_val, 1),
        title=title,
        message=message,
        reason_summary=prediction_result["delay_reason"],
        recommended_rider_id=recommended_rider["rider_id"] if recommended_rider else None,
        suggested_eta_min=suggested_eta,
        status="OPEN",
        is_simulated=order.is_simulated,
    )
    try:
        with db.begin_nested():
            db.add(alert)
            db.flush()
    except IntegrityError:
        existing = db.query(DelayAlert).filter(DelayAlert.idempotency_key == idem_key).first()
        return existing, False

    return alert, True


def dispatch_outbound_webhook(
    db: Session,
    restaurant: Restaurant,
    event_type: str,
    payload: dict[str, Any],
    integration: Optional[Integration] = None,
) -> WebhookEvent:
    """Send an outbound webhook event (gracefully logs simulated/local delivery if unreachable)."""
    target_url = (integration.endpoint_url if integration else None) or restaurant.webhook_url
    status = "SUCCESS"
    code = 200
    err = None
    t0 = time.perf_counter()

    if target_url and target_url.startswith(("http://", "https://")) and "example." not in target_url:
        try:
            resp = httpx.post(
                target_url,
                json={"event": event_type, "restaurant_id": restaurant.id, "data": payload},
                timeout=3.5,
            )
            code = resp.status_code
            if resp.status_code >= 400:
                status = "FAILED"
                err = f"HTTP {resp.status_code}"
        except Exception as exc:
            status = "FAILED"
            code = 0
            err = str(exc)[:220]
    else:
        # Demo sandbox endpoint — record cleanly as simulated outbound notification
        status = "SUCCESS"
        code = 202

    latency = round((time.perf_counter() - t0) * 1000.0, 1)
    evt = WebhookEvent(
        integration_id=integration.id if integration else None,
        restaurant_id=restaurant.id,
        direction="OUTBOUND",
        event_type=event_type,
        payload_json=payload,
        response_code=code,
        status=status,
        error_message=err,
        latency_ms=latency,
    )
    db.add(evt)

    if integration:
        integration.total_calls += 1
        integration.last_status = status
        integration.last_error = err
        integration.last_called_at = utcnow()
        if status == "FAILED":
            integration.failed_calls += 1
    db.flush()
    return evt


def evaluate_automation_rules(
    db: Session,
    order: Order,
    restaurant: Restaurant,
    prediction_result: dict[str, Any],
    alert: Optional[DelayAlert],
    recommended_rider: Optional[dict[str, Any]],
) -> list[WorkflowLog]:
    """Evaluate configurable per-restaurant business rules and log workflow actions."""
    rules = (
        db.query(AutomationRule)
        .filter(AutomationRule.restaurant_id == restaurant.id, AutomationRule.is_active.is_(True))
        .all()
    )
    logs: list[WorkflowLog] = []
    delay_val = float(prediction_result["expected_delay_min"])
    risk = prediction_result["risk_level"]

    for rule in rules:
        if delay_val < rule.trigger_delay_min:
            continue
        if rule.risk_level != "ANY" and rule.risk_level != risk:
            continue
        if rule.traffic_filter and rule.traffic_filter.lower() != order.traffic.lower():
            continue
        if rule.weather_filter and rule.weather_filter.lower() != order.weather.lower():
            continue

        actions = rule.actions_json or []
        rule.executions_count += 1
        wf_status = "PENDING_APPROVAL" if rule.require_approval else "SUCCESS"
        summary = f"Rule '{rule.name}' triggered for {order.external_order_id} (+{delay_val:.0f} min delay)"
        wf = WorkflowLog(
            restaurant_id=restaurant.id,
            order_id=order.id,
            rule_id=rule.id,
            alert_id=alert.id if alert else None,
            event_type="AUTOMATION_RULE_TRIGGERED",
            status=wf_status,
            summary=summary,
            details_json={
                "actions": actions,
                "require_approval": rule.require_approval,
                "predicted_eta_min": prediction_result["predicted_eta_min"],
                "promised_eta_min": order.promised_eta_min,
                "recommended_rider": recommended_rider["name"] if recommended_rider else None,
            },
            is_simulated=order.is_simulated,
        )
        db.add(wf)
        logs.append(wf)

        # If outbound webhook action requested & not paused for approval
        if "outbound_webhook" in actions and not rule.require_approval:
            intg = (
                db.query(Integration)
                .filter(
                    Integration.restaurant_id == restaurant.id,
                    Integration.integration_type.in_(["WEBHOOK", "NOTIFICATION"]),
                    Integration.is_active.is_(True),
                )
                .first()
            )
            dispatch_outbound_webhook(
                db,
                restaurant,
                event_type="delay.alert.triggered",
                payload={
                    "order_id": order.external_order_id,
                    "risk_level": risk,
                    "predicted_eta_min": prediction_result["predicted_eta_min"],
                    "promised_eta_min": order.promised_eta_min,
                    "delay_min": delay_val,
                    "recommended_rider": recommended_rider["name"] if recommended_rider else None,
                },
                integration=intg,
            )

    db.flush()
    return logs


def run_prediction_for_order(
    db: Session,
    order: Order,
    restaurant: Restaurant,
    trigger_workflows: bool = True,
) -> tuple[dict[str, Any], Optional[DelayAlert], list[dict[str, Any]]]:
    """Run ML prediction, save Prediction row, evaluate Delay Risk Engine, alert idempotently, and trigger rules."""
    pred_result = ml_service.predict(
        distance_km=order.distance_km,
        restaurant_lat=restaurant.latitude,
        restaurant_lon=restaurant.longitude,
        customer_lat=order.customer_lat,
        customer_lon=order.customer_lon,
        weather=order.weather,
        traffic=order.traffic,
        city_type=order.city_type,
        city_code=order.city_code,
        order_type=order.order_type,
        vehicle_type=order.vehicle_type,
        vehicle_condition=order.vehicle_condition,
        rider_age=order.rider_age,
        rider_rating=order.rider_rating,
        multiple_deliveries=order.multiple_deliveries,
        festival=order.festival,
        prep_time_min=order.prep_time_min,
        order_hour=order.order_hour,
        day_of_week=order.day_of_week,
        promised_eta_min=order.promised_eta_min,
        medium_threshold=restaurant.medium_delay_threshold,
        high_threshold=restaurant.high_delay_threshold,
    )

    order.predicted_eta_min = pred_result["predicted_eta_min"]
    order.confidence_low_min = pred_result["confidence_low_min"]
    order.confidence_high_min = pred_result["confidence_high_min"]
    order.expected_delay_min = pred_result["expected_delay_min"]
    order.risk_level = pred_result["risk_level"]
    order.delay_reason = pred_result["delay_reason"]

    pred_row = Prediction(
        order_id=order.id,
        restaurant_id=restaurant.id,
        model_version=pred_result["model_version"],
        model_name=pred_result["model_name"],
        predicted_eta_min=pred_result["predicted_eta_min"],
        confidence_low_min=pred_result["confidence_low_min"],
        confidence_high_min=pred_result["confidence_high_min"],
        promised_eta_min=order.promised_eta_min,
        expected_delay_min=pred_result["expected_delay_min"],
        risk_level=pred_result["risk_level"],
        top_factors_json=pred_result["top_factors"],
        input_features_json=pred_result["input_features"],
        actual_eta_min=order.actual_eta_min,
        abs_error_min=round(abs(order.actual_eta_min - pred_result["predicted_eta_min"]), 2)
        if order.actual_eta_min is not None
        else None,
        is_simulated=order.is_simulated,
    )
    db.add(pred_row)
    db.flush()

    recs = score_rider_recommendations(db, restaurant, traffic=order.traffic)
    best_rider = recs[0] if recs else None

    alert = None
    if trigger_workflows and order.status != "DELIVERED":
        alert, created = create_idempotent_delay_alert(db, order, restaurant, pred_result, best_rider)
        if created:
            db.add(WorkflowLog(
                restaurant_id=restaurant.id,
                order_id=order.id,
                alert_id=alert.id,
                event_type="DELAY_ALERT_CREATED",
                status="SUCCESS",
                summary=f"Alert created for {order.external_order_id}: {alert.risk_level} risk (+{alert.predicted_delay_min:.0f} min)",
                details_json={
                    "idempotency_key": alert.idempotency_key,
                    "predicted_eta_min": alert.predicted_eta_min,
                    "promised_eta_min": alert.promised_eta_min,
                    "recommended_rider": best_rider["name"] if best_rider else None,
                },
                is_simulated=order.is_simulated,
            ))
            evaluate_automation_rules(db, order, restaurant, pred_result, alert, best_rider)

    db.flush()
    return pred_result, alert, recs


def record_actual_delivery_outcome(db: Session, order: Order, actual_eta_min: float) -> None:
    """Record ground-truth delivery duration and update prediction monitoring metrics."""
    order.actual_eta_min = round(float(actual_eta_min), 1)
    order.status = "DELIVERED"
    order.delivered_at = utcnow()
    if order.predicted_eta_min is not None:
        order.prediction_error_min = round(order.actual_eta_min - order.predicted_eta_min, 2)

    # Update all Prediction rows for this order for live monitoring
    preds = db.query(Prediction).filter(Prediction.order_id == order.id).all()
    for p in preds:
        p.actual_eta_min = order.actual_eta_min
        p.abs_error_min = round(abs(order.actual_eta_min - p.predicted_eta_min), 2)

    # Free rider capacity and update rider average stats
    if order.assigned_rider_id:
        rider = db.query(Rider).filter(Rider.id == order.assigned_rider_id).first()
        if rider:
            rider.active_orders_count = max(0, rider.active_orders_count - 1)
            if rider.active_orders_count == 0 and rider.status == "BUSY":
                rider.status = "AVAILABLE"
            old_total = rider.total_completed
            rider.total_completed += 1
            rider.avg_delivery_min = round(
                (rider.avg_delivery_min * old_total + order.actual_eta_min) / rider.total_completed, 1
            )
            on_time = 100.0 if order.actual_eta_min <= order.promised_eta_min else 0.0
            rider.on_time_rate = round(
                (rider.on_time_rate * old_total + on_time) / rider.total_completed, 1
            )

    db.add(WorkflowLog(
        restaurant_id=order.restaurant_id,
        order_id=order.id,
        event_type="DELIVERY_OUTCOME_RECORDED",
        status="SUCCESS",
        summary=(
            f"{order.external_order_id} delivered in {order.actual_eta_min:.0f}m "
            f"(pred {order.predicted_eta_min:.0f}m, err {abs(order.prediction_error_min or 0):.1f}m)"
            if order.predicted_eta_min is not None
            else f"{order.external_order_id} delivered in {order.actual_eta_min:.0f}m"
        ),
        details_json={
            "actual_eta_min": order.actual_eta_min,
            "predicted_eta_min": order.predicted_eta_min,
            "prediction_error_min": order.prediction_error_min,
            "on_time": order.actual_eta_min <= order.promised_eta_min,
        },
        is_simulated=order.is_simulated,
    ))
    db.flush()


def serialize_order(order: Order) -> dict[str, Any]:
    return {
        "id": order.id,
        "external_order_id": order.external_order_id,
        "restaurant_id": order.restaurant_id,
        "restaurant_name": order.restaurant.name if order.restaurant else None,
        "assigned_rider_id": order.assigned_rider_id,
        "assigned_rider_name": order.assigned_rider.name if order.assigned_rider else None,
        "customer_name": order.customer_name,
        "customer_address": order.customer_address,
        "customer_lat": order.customer_lat,
        "customer_lon": order.customer_lon,
        "distance_km": round(order.distance_km, 2),
        "order_type": order.order_type,
        "weather": order.weather,
        "traffic": order.traffic,
        "festival": order.festival,
        "city_type": order.city_type,
        "city_code": order.city_code,
        "multiple_deliveries": order.multiple_deliveries,
        "prep_time_min": order.prep_time_min,
        "promised_eta_min": order.promised_eta_min,
        "order_hour": order.order_hour,
        "day_of_week": order.day_of_week,
        "vehicle_type": order.vehicle_type,
        "vehicle_condition": order.vehicle_condition,
        "rider_age": order.rider_age,
        "rider_rating": order.rider_rating,
        "status": order.status,
        "predicted_eta_min": order.predicted_eta_min,
        "confidence_low_min": order.confidence_low_min,
        "confidence_high_min": order.confidence_high_min,
        "expected_delay_min": order.expected_delay_min,
        "actual_eta_min": order.actual_eta_min,
        "prediction_error_min": order.prediction_error_min,
        "risk_level": order.risk_level,
        "delay_reason": order.delay_reason,
        "is_simulated": order.is_simulated,
        "source": order.source,
        "notes": order.notes,
        "created_at": order.created_at,
        "updated_at": order.updated_at,
        "delivered_at": order.delivered_at,
    }


def serialize_alert(alert: DelayAlert) -> dict[str, Any]:
    return {
        "id": alert.id,
        "order_id": alert.order_id,
        "external_order_id": alert.order.external_order_id if alert.order else None,
        "restaurant_id": alert.restaurant_id,
        "restaurant_name": alert.order.restaurant.name if (alert.order and alert.order.restaurant) else None,
        "risk_level": alert.risk_level,
        "predicted_eta_min": alert.predicted_eta_min,
        "promised_eta_min": alert.promised_eta_min,
        "predicted_delay_min": alert.predicted_delay_min,
        "title": alert.title,
        "message": alert.message,
        "reason_summary": alert.reason_summary,
        "recommended_rider_id": alert.recommended_rider_id,
        "recommended_rider_name": alert.recommended_rider.name if alert.recommended_rider else None,
        "suggested_eta_min": alert.suggested_eta_min,
        "status": alert.status,
        "action_taken": alert.action_taken,
        "actioned_by": alert.actioned_by,
        "is_simulated": alert.is_simulated,
        "created_at": alert.created_at,
        "actioned_at": alert.actioned_at,
    }
