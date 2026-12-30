"""Delivery Operations Simulator API endpoints."""
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import check_restaurant_access, get_optional_user
from app.database import get_db
from app.models import Order, Restaurant, User
from app.schemas import SimulationRunRequest
from app.services.simulator import SCENARIOS, run_simulation_batch

router = APIRouter(prefix="/api/simulator", tags=["Operations Simulator"])


@router.get("/scenarios")
def list_scenarios():
    return [
        {"key": k, **v}
        for k, v in SCENARIOS.items()
    ]


@router.post("/run")
def run_simulation(
    payload: SimulationRunRequest,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    check_restaurant_access(current_user, payload.restaurant_id)
    rest = db.query(Restaurant).filter(Restaurant.id == payload.restaurant_id).first()
    if not rest:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    try:
        result = run_simulation_batch(
            db,
            restaurant=rest,
            scenario_key=payload.scenario,
            order_count=payload.order_count,
            promised_eta_min=payload.promised_eta_min,
            auto_approve_recommendations=payload.auto_approve_recommendations,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    return result


@router.delete("/clear")
def clear_simulated_replay_orders(
    restaurant_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    q = db.query(Order).filter(Order.source == "simulator")
    if restaurant_id:
        check_restaurant_access(current_user, restaurant_id)
        q = q.filter(Order.restaurant_id == restaurant_id)
    count = q.count()
    for o in q.all():
        db.delete(o)
    db.commit()
    return {"cleared_orders": count}
