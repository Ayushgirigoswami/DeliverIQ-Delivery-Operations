"""Enterprise FDE API Integrations: API-key authenticated inbound order webhooks, rate limiting & event logging."""
import time
from collections import defaultdict, deque
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.auth import check_restaurant_access, get_optional_user, resolve_restaurant_scope, verify_restaurant_api_key
from app.config import settings
from app.database import get_db
from app.models import Integration, Order, Restaurant, User, WebhookEvent, WorkflowLog
from app.schemas import InboundWebhookOrder, IntegrationCreate
from app.services.operations import (
    assign_rider_to_order,
    dispatch_outbound_webhook,
    generate_order_code,
    run_prediction_for_order,
    serialize_alert,
    serialize_order,
    utcnow,
)
from ml.features import haversine_km

router = APIRouter(prefix="/api/integrations", tags=["Enterprise Integrations"])

# In-memory sliding-window rate limiter per API key (clean demo implementation; swap for Redis in multi-node prod)
_RATE_BUCKETS: dict[str, deque] = defaultdict(deque)


def _check_rate_limit(key: str, limit_per_min: int) -> bool:
    now = time.monotonic()
    q = _RATE_BUCKETS[key]
    while q and now - q[0] > 60.0:
        q.popleft()
    if len(q) >= limit_per_min:
        return False
    q.append(now)
    return True


@router.post("/webhook/order", status_code=201)
def inbound_order_webhook(
    payload: InboundWebhookOrder,
    request: Request,
    restaurant: Restaurant = Depends(verify_restaurant_api_key),
    db: Session = Depends(get_db),
):
    """External POS / order system sends an order via X-API-Key; DeliverIQ predicts ETA, assesses delay risk & recommends a rider."""
    t0 = time.perf_counter()
    pos_intg = (
        db.query(Integration)
        .filter(Integration.restaurant_id == restaurant.id, Integration.integration_type == "POS")
        .first()
    )
    limit = pos_intg.rate_limit_per_min if pos_intg else settings.WEBHOOK_RATE_LIMIT_PER_MIN

    if not _check_rate_limit(restaurant.api_key, limit):
        db.add(WebhookEvent(
            integration_id=pos_intg.id if pos_intg else None,
            restaurant_id=restaurant.id,
            direction="INBOUND",
            event_type="order.created",
            payload_json=payload.model_dump(),
            response_code=429,
            status="RATE_LIMITED",
            error_message=f"Exceeded {limit} req/min rate limit",
        ))
        db.commit()
        raise HTTPException(status_code=429, detail=f"Rate limit exceeded ({limit} requests/min)")

    dist_km = round(haversine_km(restaurant.latitude, restaurant.longitude, payload.customer_lat, payload.customer_lon), 2)
    dist_km = max(0.2, min(45.0, dist_km))
    ext_id = payload.external_order_id or generate_order_code("POS")

    # Idempotency on external_order_id
    existing = db.query(Order).filter(Order.external_order_id == ext_id).first()
    if existing:
        return {
            "idempotent_replay": True,
            "order": serialize_order(existing),
            "message": f"Order '{ext_id}' already ingested.",
        }

    order = Order(
        external_order_id=ext_id,
        restaurant_id=restaurant.id,
        customer_name=payload.customer_name,
        customer_address=payload.customer_address,
        customer_lat=payload.customer_lat,
        customer_lon=payload.customer_lon,
        distance_km=dist_km,
        order_type=payload.order_type,
        weather=payload.weather,
        traffic=payload.traffic,
        festival=payload.festival,
        city_type=restaurant.city_type,
        city_code=restaurant.city_code,
        multiple_deliveries=payload.multiple_deliveries,
        prep_time_min=payload.prep_time_min or restaurant.default_prep_time_min,
        promised_eta_min=payload.promised_eta_min or restaurant.promised_eta_default,
        order_hour=payload.order_hour if payload.order_hour is not None else 19,
        day_of_week=4,
        status="PLACED",
        is_simulated=False,
        source="webhook",
        notes=payload.notes or f"Ingested via inbound POS API from {request.client.host if request.client else 'external'}",
    )
    db.add(order)
    db.flush()

    pred_result, alert, recs = run_prediction_for_order(db, order, restaurant, trigger_workflows=True)
    if payload.auto_assign_rider and recs:
        assign_rider_to_order(db, order, recs[0]["rider_id"], assigned_by="pos_webhook_auto")

    latency = round((time.perf_counter() - t0) * 1000.0, 1)
    db.add(WebhookEvent(
        integration_id=pos_intg.id if pos_intg else None,
        restaurant_id=restaurant.id,
        direction="INBOUND",
        event_type="order.created",
        payload_json=payload.model_dump(),
        response_code=201,
        status="SUCCESS",
        latency_ms=latency,
    ))
    if pos_intg:
        pos_intg.total_calls += 1
        pos_intg.last_status = "SUCCESS"
        pos_intg.last_called_at = utcnow()

    db.add(WorkflowLog(
        restaurant_id=restaurant.id,
        order_id=order.id,
        event_type="POS_WEBHOOK_INGESTED",
        status="SUCCESS",
        summary=f"External order {ext_id} ingested via API ({latency:.0f}ms) · ETA {pred_result['predicted_eta_min']:.0f}m [{pred_result['risk_level']}]",
        details_json={"latency_ms": latency, "risk_level": pred_result["risk_level"]},
    ))
    db.commit()
    db.refresh(order)

    return {
        "status": "accepted",
        "latency_ms": latency,
        "restaurant": restaurant.name,
        "order": serialize_order(order),
        "prediction": pred_result,
        "delay_alert": serialize_alert(alert) if alert else None,
        "recommended_rider": recs[0] if recs else None,
    }


@router.get("")
def list_integrations(
    restaurant_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    eff_rest_id = resolve_restaurant_scope(current_user, restaurant_id)
    q = db.query(Integration)
    if eff_rest_id:
        q = q.filter(Integration.restaurant_id == eff_rest_id)
    return q.order_by(Integration.restaurant_id.asc(), Integration.id.asc()).all()


@router.post("", status_code=201)
def create_integration(
    payload: IntegrationCreate,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    check_restaurant_access(current_user, payload.restaurant_id)
    intg = Integration(
        restaurant_id=payload.restaurant_id,
        name=payload.name,
        integration_type=payload.integration_type.upper(),
        endpoint_url=payload.endpoint_url,
        auth_header=payload.auth_header,
        secret_masked="tok_••••••",
        rate_limit_per_min=payload.rate_limit_per_min,
        retry_max=payload.retry_max,
        is_active=payload.is_active,
        last_status="READY",
    )
    db.add(intg)
    db.commit()
    db.refresh(intg)
    return intg


@router.post("/{integration_id}/test")
def test_integration(
    integration_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    intg = db.query(Integration).filter(Integration.id == integration_id).first()
    if not intg:
        raise HTTPException(status_code=404, detail="Integration not found")
    check_restaurant_access(current_user, intg.restaurant_id)
    rest = db.query(Restaurant).filter(Restaurant.id == intg.restaurant_id).first()
    evt = dispatch_outbound_webhook(
        db,
        rest,
        event_type="integration.ping",
        payload={"integration_id": intg.id, "name": intg.name, "test": True},
        integration=intg,
    )
    db.commit()
    return {"integration_id": intg.id, "status": evt.status, "response_code": evt.response_code, "latency_ms": evt.latency_ms}


@router.get("/events")
def list_webhook_events(
    restaurant_id: Optional[int] = Query(default=None),
    limit: int = Query(default=60, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    eff_rest_id = resolve_restaurant_scope(current_user, restaurant_id)
    q = db.query(WebhookEvent)
    if eff_rest_id:
        q = q.filter(WebhookEvent.restaurant_id == eff_rest_id)
    return q.order_by(WebhookEvent.created_at.desc()).limit(limit).all()
