"""Idempotent Delay Alerts inbox & operator action handling."""
from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload

from app.auth import check_restaurant_access, get_optional_user, resolve_restaurant_scope
from app.database import get_db
from app.models import DelayAlert, Order, User, WorkflowLog
from app.schemas import AlertActionRequest, AlertOut
from app.services.operations import assign_rider_to_order, serialize_alert

router = APIRouter(prefix="/api/alerts", tags=["Delay Alerts"])


@router.get("", response_model=list[AlertOut])
def list_alerts(
    restaurant_id: Optional[int] = Query(default=None),
    status: Optional[str] = Query(default=None),
    risk_level: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=300),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    eff_rest_id = resolve_restaurant_scope(current_user, restaurant_id)
    q = db.query(DelayAlert).options(
        joinedload(DelayAlert.order).joinedload(Order.restaurant),
        joinedload(DelayAlert.recommended_rider),
    )
    if eff_rest_id:
        q = q.filter(DelayAlert.restaurant_id == eff_rest_id)
    if status:
        q = q.filter(DelayAlert.status == status.upper())
    if risk_level:
        q = q.filter(DelayAlert.risk_level == risk_level.upper())
    alerts = q.order_by(DelayAlert.created_at.desc()).limit(limit).all()
    return [serialize_alert(a) for a in alerts]


@router.post("/{alert_id}/action")
def action_alert(
    alert_id: int,
    payload: AlertActionRequest,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    alert = (
        db.query(DelayAlert)
        .options(joinedload(DelayAlert.order).joinedload(Order.restaurant), joinedload(DelayAlert.recommended_rider))
        .filter(DelayAlert.id == alert_id)
        .first()
    )
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    check_restaurant_access(current_user, alert.restaurant_id)

    new_status = payload.status.upper()
    if new_status not in {"OPEN", "ACKNOWLEDGED", "ACTIONED", "DISMISSED"}:
        raise HTTPException(status_code=400, detail="Invalid alert status")

    actor = current_user.full_name if current_user else "Restaurant Manager"
    actions_done = []

    if payload.assign_recommended_rider and alert.recommended_rider_id and alert.order:
        assign_rider_to_order(
            db,
            alert.order,
            alert.recommended_rider_id,
            assigned_by=actor,
            reason=f"Approved from delay alert #{alert.id}",
        )
        actions_done.append(f"Assigned rider {alert.recommended_rider.name if alert.recommended_rider else alert.recommended_rider_id}")

    if payload.update_promised_eta_to_suggested and alert.suggested_eta_min and alert.order:
        old_eta = alert.order.promised_eta_min
        alert.order.promised_eta_min = alert.suggested_eta_min
        alert.order.expected_delay_min = round((alert.order.predicted_eta_min or alert.suggested_eta_min) - alert.suggested_eta_min, 1)
        alert.order.risk_level = "LOW" if alert.order.expected_delay_min < 3 else "MEDIUM"
        actions_done.append(f"Updated customer ETA {old_eta}→{alert.suggested_eta_min} min")

    alert.status = new_status
    alert.actioned_by = actor
    alert.actioned_at = datetime.now(timezone.utc)
    if payload.action_taken:
        actions_done.append(payload.action_taken)
    alert.action_taken = "; ".join(actions_done) if actions_done else f"Marked {new_status.lower()}"

    db.add(WorkflowLog(
        restaurant_id=alert.restaurant_id,
        order_id=alert.order_id,
        alert_id=alert.id,
        event_type="ALERT_ACTIONED",
        status="APPROVED" if new_status == "ACTIONED" else "SUCCESS",
        summary=f"Alert #{alert.id} ({alert.order.external_order_id if alert.order else ''}) -> {new_status}: {alert.action_taken}",
        details_json={"actor": actor, "actions": actions_done},
        is_simulated=alert.is_simulated,
    ))
    db.commit()
    db.refresh(alert)
    return {"alert": serialize_alert(alert)}
