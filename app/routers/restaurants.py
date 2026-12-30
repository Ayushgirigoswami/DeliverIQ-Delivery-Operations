"""Multi-restaurant tenant CRUD & configurable delay rule thresholds."""
import re
import secrets
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import check_restaurant_access, get_optional_user
from app.database import get_db
from app.models import AutomationRule, Restaurant, Rider, User
from app.schemas import RestaurantCreate, RestaurantOut, RestaurantUpdate

router = APIRouter(prefix="/api/restaurants", tags=["Restaurants"])


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "restaurant"
    return f"{base}-{secrets.token_hex(2)}"


@router.get("", response_model=list[RestaurantOut])
def list_restaurants(
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    q = db.query(Restaurant)
    if current_user and current_user.role != "admin" and current_user.restaurant_id:
        q = q.filter(Restaurant.id == current_user.restaurant_id)
    return q.order_by(Restaurant.id.asc()).all()


@router.get("/{restaurant_id}", response_model=RestaurantOut)
def get_restaurant(
    restaurant_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    check_restaurant_access(current_user, restaurant_id)
    rest = db.query(Restaurant).filter(Restaurant.id == restaurant_id).first()
    if not rest:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    return rest


@router.post("", response_model=RestaurantOut, status_code=201)
def create_restaurant(
    payload: RestaurantCreate,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    if current_user and current_user.role not in {"admin", "manager"}:
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    rest = Restaurant(
        name=payload.name.strip(),
        slug=_slugify(payload.name),
        city_code=payload.city_code.upper().strip(),
        city_type=payload.city_type,
        cuisine=payload.cuisine,
        latitude=payload.latitude,
        longitude=payload.longitude,
        promised_eta_default=payload.promised_eta_default,
        medium_delay_threshold=payload.medium_delay_threshold,
        high_delay_threshold=payload.high_delay_threshold,
        default_prep_time_min=payload.default_prep_time_min,
        auto_alert_enabled=payload.auto_alert_enabled,
        auto_recommend_rider=payload.auto_recommend_rider,
        api_key=f"diq_{payload.city_code.lower()[:4]}_{secrets.token_hex(10)}",
        webhook_url=payload.webhook_url,
    )
    db.add(rest)
    db.flush()

    # Seed 2 starter riders & 1 escalation rule so new tenants work immediately
    db.add_all([
        Rider(
            code=f"{rest.city_code}-R{rest.id}1",
            name="Starter Rider A",
            restaurant_id=rest.id,
            vehicle_type="scooter",
            vehicle_condition=2,
            current_lat=round(rest.latitude + 0.01, 6),
            current_lon=round(rest.longitude + 0.01, 6),
            status="AVAILABLE",
        ),
        Rider(
            code=f"{rest.city_code}-R{rest.id}2",
            name="Starter Rider B",
            restaurant_id=rest.id,
            vehicle_type="motorcycle",
            vehicle_condition=1,
            current_lat=round(rest.latitude - 0.018, 6),
            current_lon=round(rest.longitude + 0.012, 6),
            status="AVAILABLE",
        ),
        AutomationRule(
            restaurant_id=rest.id,
            name="Default High Delay Escalation",
            trigger_delay_min=float(rest.high_delay_threshold),
            risk_level="HIGH",
            actions_json=["create_alert", "recommend_rider", "notify_manager"],
            require_approval=True,
            is_active=True,
        ),
    ])
    db.commit()
    db.refresh(rest)
    return rest


@router.patch("/{restaurant_id}", response_model=RestaurantOut)
def update_restaurant(
    restaurant_id: int,
    payload: RestaurantUpdate,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    check_restaurant_access(current_user, restaurant_id)
    rest = db.query(Restaurant).filter(Restaurant.id == restaurant_id).first()
    if not rest:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(rest, field, value)
    db.commit()
    db.refresh(rest)
    return rest


@router.post("/{restaurant_id}/rotate-key", response_model=RestaurantOut)
def rotate_api_key(
    restaurant_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    check_restaurant_access(current_user, restaurant_id)
    rest = db.query(Restaurant).filter(Restaurant.id == restaurant_id).first()
    if not rest:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    rest.api_key = f"diq_{rest.city_code.lower()[:4]}_{secrets.token_hex(10)}"
    db.commit()
    db.refresh(rest)
    return rest
