"""Intelligent rider management, recommendations & assignment history."""
import secrets
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload

from app.auth import check_restaurant_access, get_optional_user, resolve_restaurant_scope
from app.database import get_db
from app.models import Restaurant, Rider, RiderAssignment, User
from app.schemas import RiderCreate, RiderOut, RiderRecommendationOut, RiderUpdate
from app.services.operations import score_rider_recommendations

router = APIRouter(prefix="/api/riders", tags=["Riders"])


@router.get("", response_model=list[RiderOut])
def list_riders(
    restaurant_id: Optional[int] = Query(default=None),
    status: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    eff_rest_id = resolve_restaurant_scope(current_user, restaurant_id)
    q = db.query(Rider)
    if eff_rest_id:
        q = q.filter(Rider.restaurant_id == eff_rest_id)
    if status:
        q = q.filter(Rider.status == status.upper())
    return q.order_by(Rider.restaurant_id.asc(), Rider.id.asc()).all()


@router.get("/recommendations", response_model=list[RiderRecommendationOut])
def recommend_riders(
    restaurant_id: int = Query(...),
    traffic: str = Query(default="Medium"),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    check_restaurant_access(current_user, restaurant_id)
    rest = db.query(Restaurant).filter(Restaurant.id == restaurant_id).first()
    if not rest:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    return score_rider_recommendations(db, rest, traffic=traffic)


@router.get("/assignments/history")
def assignment_history(
    restaurant_id: Optional[int] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    eff_rest_id = resolve_restaurant_scope(current_user, restaurant_id)
    q = db.query(RiderAssignment).options(
        joinedload(RiderAssignment.rider),
        joinedload(RiderAssignment.order),
    )
    if eff_rest_id:
        q = q.filter(RiderAssignment.restaurant_id == eff_rest_id)
    rows = q.order_by(RiderAssignment.assigned_at.desc()).limit(limit).all()
    return [
        {
            "id": a.id,
            "order_id": a.order_id,
            "external_order_id": a.order.external_order_id if a.order else None,
            "rider_id": a.rider_id,
            "rider_name": a.rider.name if a.rider else None,
            "rider_code": a.rider.code if a.rider else None,
            "distance_to_restaurant_km": a.distance_to_restaurant_km,
            "score": a.score,
            "is_recommended": a.is_recommended,
            "is_override": a.is_override,
            "reason": a.reason,
            "assigned_by": a.assigned_by,
            "assigned_at": a.assigned_at,
        }
        for a in rows
    ]


@router.post("", response_model=RiderOut, status_code=201)
def create_rider(
    payload: RiderCreate,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    check_restaurant_access(current_user, payload.restaurant_id)
    rest = db.query(Restaurant).filter(Restaurant.id == payload.restaurant_id).first()
    if not rest:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    rider = Rider(
        code=f"{rest.city_code}-R{secrets.token_hex(2).upper()}",
        name=payload.name.strip(),
        restaurant_id=rest.id,
        age=payload.age,
        rating=payload.rating,
        vehicle_type=payload.vehicle_type,
        vehicle_condition=payload.vehicle_condition,
        current_lat=payload.current_lat if payload.current_lat is not None else round(rest.latitude + 0.012, 6),
        current_lon=payload.current_lon if payload.current_lon is not None else round(rest.longitude + 0.01, 6),
        status=payload.status.upper(),
        phone=payload.phone,
    )
    db.add(rider)
    db.commit()
    db.refresh(rider)
    return rider


@router.patch("/{rider_id}", response_model=RiderOut)
def update_rider(
    rider_id: int,
    payload: RiderUpdate,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    rider = db.query(Rider).filter(Rider.id == rider_id).first()
    if not rider:
        raise HTTPException(status_code=404, detail="Rider not found")
    check_restaurant_access(current_user, rider.restaurant_id)
    for k, v in payload.model_dump(exclude_unset=True).items():
        if k == "status" and v:
            v = v.upper()
        setattr(rider, k, v)
    db.commit()
    db.refresh(rider)
    return rider
