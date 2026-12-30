"""Configurable automation rules, workflow execution logs & worker controls."""
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.auth import check_restaurant_access, get_optional_user, resolve_restaurant_scope
from app.database import get_db
from app.models import AutomationRule, Restaurant, User, WorkflowLog
from app.schemas import AutomationRuleCreate, AutomationRuleUpdate
from app.services.worker import run_worker_cycle, worker_state

router = APIRouter(prefix="/api/automation", tags=["Automation & Workflows"])


@router.get("/rules")
def list_rules(
    restaurant_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    eff_rest_id = resolve_restaurant_scope(current_user, restaurant_id)
    q = db.query(AutomationRule)
    if eff_rest_id:
        q = q.filter(AutomationRule.restaurant_id == eff_rest_id)
    rules = q.order_by(AutomationRule.restaurant_id.asc(), AutomationRule.id.asc()).all()
    return [
        {
            "id": r.id,
            "restaurant_id": r.restaurant_id,
            "name": r.name,
            "description": r.description,
            "trigger_delay_min": r.trigger_delay_min,
            "risk_level": r.risk_level,
            "traffic_filter": r.traffic_filter,
            "weather_filter": r.weather_filter,
            "actions_json": r.actions_json or [],
            "require_approval": r.require_approval,
            "is_active": r.is_active,
            "executions_count": r.executions_count,
            "created_at": r.created_at,
        }
        for r in rules
    ]


@router.post("/rules", status_code=201)
def create_rule(
    payload: AutomationRuleCreate,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    check_restaurant_access(current_user, payload.restaurant_id)
    if not db.query(Restaurant).filter(Restaurant.id == payload.restaurant_id).first():
        raise HTTPException(status_code=404, detail="Restaurant not found")
    rule = AutomationRule(**payload.model_dump())
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return {
        "id": rule.id,
        "restaurant_id": rule.restaurant_id,
        "name": rule.name,
        "description": rule.description,
        "trigger_delay_min": rule.trigger_delay_min,
        "risk_level": rule.risk_level,
        "traffic_filter": rule.traffic_filter,
        "weather_filter": rule.weather_filter,
        "actions_json": rule.actions_json,
        "require_approval": rule.require_approval,
        "is_active": rule.is_active,
        "executions_count": rule.executions_count,
    }


@router.patch("/rules/{rule_id}")
def update_rule(
    rule_id: int,
    payload: AutomationRuleUpdate,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    rule = db.query(AutomationRule).filter(AutomationRule.id == rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    check_restaurant_access(current_user, rule.restaurant_id)
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(rule, k, v)
    db.commit()
    db.refresh(rule)
    return {"id": rule.id, "is_active": rule.is_active, "name": rule.name, "trigger_delay_min": rule.trigger_delay_min}


@router.delete("/rules/{rule_id}")
def delete_rule(
    rule_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    rule = db.query(AutomationRule).filter(AutomationRule.id == rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    check_restaurant_access(current_user, rule.restaurant_id)
    db.delete(rule)
    db.commit()
    return {"deleted": True, "rule_id": rule_id}


@router.get("/logs")
def list_workflow_logs(
    restaurant_id: Optional[int] = Query(default=None),
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=80, ge=1, le=300),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    eff_rest_id = resolve_restaurant_scope(current_user, restaurant_id)
    q = db.query(WorkflowLog)
    if eff_rest_id:
        q = q.filter(WorkflowLog.restaurant_id == eff_rest_id)
    if status:
        q = q.filter(WorkflowLog.status == status.upper())
    logs = q.order_by(WorkflowLog.created_at.desc()).limit(limit).all()
    return [
        {
            "id": l.id,
            "restaurant_id": l.restaurant_id,
            "order_id": l.order_id,
            "rule_id": l.rule_id,
            "alert_id": l.alert_id,
            "event_type": l.event_type,
            "status": l.status,
            "summary": l.summary,
            "details": l.details_json,
            "retry_count": l.retry_count,
            "error_message": l.error_message,
            "is_simulated": l.is_simulated,
            "created_at": l.created_at,
        }
        for l in logs
    ]


@router.post("/logs/{log_id}/retry")
def retry_workflow_log(
    log_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    log = db.query(WorkflowLog).filter(WorkflowLog.id == log_id).first()
    if not log:
        raise HTTPException(status_code=404, detail="Workflow log not found")
    check_restaurant_access(current_user, log.restaurant_id)
    log.retry_count += 1
    log.status = "RETRIED"
    log.error_message = None
    db.commit()
    return {"id": log.id, "status": log.status, "retry_count": log.retry_count}


@router.get("/worker/status")
def get_worker_status():
    return worker_state


@router.post("/worker/run-now")
def trigger_worker_now():
    result = run_worker_cycle()
    return {"triggered": True, "result": result, "worker": worker_state}
