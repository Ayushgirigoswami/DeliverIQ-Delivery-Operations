"""Pydantic v2 request and response schemas for DeliverIQ API."""
from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, Field, ConfigDict


# ---------- Auth ----------
class LoginRequest(BaseModel):
    email: str
    password: str


class RegisterRequest(BaseModel):
    email: str
    full_name: str
    password: str = Field(min_length=6)
    role: str = "manager"
    restaurant_id: Optional[int] = None


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    full_name: str
    role: str
    restaurant_id: Optional[int] = None
    is_active: bool


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ---------- Restaurants ----------
class RestaurantCreate(BaseModel):
    name: str
    city_code: str = "MUM"
    city_type: str = "Metropolitan"
    cuisine: str = "Multi-Cuisine"
    latitude: float = 19.0760
    longitude: float = 72.8777
    promised_eta_default: int = 32
    medium_delay_threshold: int = 3
    high_delay_threshold: int = 10
    default_prep_time_min: int = 10
    auto_alert_enabled: bool = True
    auto_recommend_rider: bool = True
    webhook_url: Optional[str] = None


class RestaurantUpdate(BaseModel):
    name: Optional[str] = None
    cuisine: Optional[str] = None
    promised_eta_default: Optional[int] = None
    medium_delay_threshold: Optional[int] = None
    high_delay_threshold: Optional[int] = None
    default_prep_time_min: Optional[int] = None
    auto_alert_enabled: Optional[bool] = None
    auto_recommend_rider: Optional[bool] = None
    webhook_url: Optional[str] = None
    is_active: Optional[bool] = None


class RestaurantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    slug: str
    city_code: str
    city_type: str
    cuisine: str
    latitude: float
    longitude: float
    promised_eta_default: int
    medium_delay_threshold: int
    high_delay_threshold: int
    default_prep_time_min: int
    auto_alert_enabled: bool
    auto_recommend_rider: bool
    api_key: str
    webhook_url: Optional[str] = None
    is_active: bool
    created_at: datetime


# ---------- Predictions ----------
class PredictionRequest(BaseModel):
    restaurant_id: Optional[int] = None
    restaurant_lat: float = 19.0760
    restaurant_lon: float = 72.8777
    customer_lat: float = 19.1260
    customer_lon: float = 72.9177
    weather: str = "Sunny"
    traffic: str = "Medium"
    city_type: str = "Metropolitan"
    city_code: str = "MUM"
    order_type: str = "Meal"
    vehicle_type: str = "motorcycle"
    vehicle_condition: int = Field(default=1, ge=0, le=2)
    rider_age: int = Field(default=28, ge=15, le=65)
    rider_rating: float = Field(default=4.6, ge=1.0, le=5.0)
    multiple_deliveries: int = Field(default=0, ge=0, le=4)
    festival: bool = False
    prep_time_min: int = Field(default=10, ge=2, le=45)
    order_hour: int = Field(default=19, ge=0, le=23)
    day_of_week: int = Field(default=4, ge=0, le=6)
    promised_eta_min: int = Field(default=32, ge=10, le=120)
    model_version: Optional[str] = None


class FactorContribution(BaseModel):
    feature: str
    label: str
    value: Any
    impact_min: float


class PredictionResponse(BaseModel):
    model_version: str
    model_name: str
    distance_km: float
    predicted_eta_min: float
    confidence_low_min: float
    confidence_high_min: float
    confidence_level: str = "80% interval (residual-based)"
    promised_eta_min: int
    expected_delay_min: float
    risk_level: str
    delay_reason: str
    top_factors: list[FactorContribution]


# ---------- Riders ----------
class RiderCreate(BaseModel):
    name: str
    restaurant_id: int
    age: int = Field(default=27, ge=18, le=60)
    rating: float = Field(default=4.6, ge=1.0, le=5.0)
    vehicle_type: str = "motorcycle"
    vehicle_condition: int = Field(default=1, ge=0, le=2)
    current_lat: Optional[float] = None
    current_lon: Optional[float] = None
    status: str = "AVAILABLE"
    phone: Optional[str] = None


class RiderUpdate(BaseModel):
    status: Optional[str] = None
    current_lat: Optional[float] = None
    current_lon: Optional[float] = None
    rating: Optional[float] = None
    vehicle_condition: Optional[int] = None


class RiderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    name: str
    restaurant_id: int
    age: int
    rating: float
    vehicle_type: str
    vehicle_condition: int
    current_lat: float
    current_lon: float
    status: str
    active_orders_count: int
    total_completed: int
    avg_delivery_min: float
    on_time_rate: float
    phone: Optional[str] = None
    updated_at: datetime


class RiderRecommendationOut(BaseModel):
    rider_id: int
    code: str
    name: str
    vehicle_type: str
    vehicle_condition: int
    rating: float
    status: str
    active_orders_count: int
    distance_to_restaurant_km: float
    score: float
    is_best: bool
    reason: str


class AssignRiderRequest(BaseModel):
    rider_id: int
    reason: Optional[str] = None


# ---------- Orders ----------
class OrderCreate(BaseModel):
    external_order_id: Optional[str] = None
    restaurant_id: int
    customer_name: str = "Guest Customer"
    customer_address: Optional[str] = None
    customer_lat: float
    customer_lon: float
    order_type: str = "Meal"
    weather: str = "Sunny"
    traffic: str = "Medium"
    festival: bool = False
    multiple_deliveries: int = Field(default=0, ge=0, le=4)
    prep_time_min: Optional[int] = Field(default=None, ge=2, le=60)
    promised_eta_min: Optional[int] = Field(default=None, ge=10, le=120)
    order_hour: Optional[int] = Field(default=None, ge=0, le=23)
    day_of_week: Optional[int] = Field(default=None, ge=0, le=6)
    auto_assign_rider: bool = False
    notes: Optional[str] = None
    is_simulated: bool = False


class OrderUpdate(BaseModel):
    status: Optional[str] = None
    weather: Optional[str] = None
    traffic: Optional[str] = None
    promised_eta_min: Optional[int] = None
    prep_time_min: Optional[int] = None
    actual_eta_min: Optional[float] = None
    multiple_deliveries: Optional[int] = None
    notes: Optional[str] = None


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    external_order_id: str
    restaurant_id: int
    restaurant_name: Optional[str] = None
    assigned_rider_id: Optional[int] = None
    assigned_rider_name: Optional[str] = None
    customer_name: str
    customer_address: Optional[str] = None
    customer_lat: float
    customer_lon: float
    distance_km: float
    order_type: str
    weather: str
    traffic: str
    festival: bool
    city_type: str
    city_code: str
    multiple_deliveries: int
    prep_time_min: int
    promised_eta_min: int
    order_hour: int
    day_of_week: int
    vehicle_type: str
    vehicle_condition: int
    rider_age: int
    rider_rating: float
    status: str
    predicted_eta_min: Optional[float] = None
    confidence_low_min: Optional[float] = None
    confidence_high_min: Optional[float] = None
    expected_delay_min: Optional[float] = None
    actual_eta_min: Optional[float] = None
    prediction_error_min: Optional[float] = None
    risk_level: str
    delay_reason: Optional[str] = None
    is_simulated: bool
    source: str
    notes: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    delivered_at: Optional[datetime] = None


# ---------- Alerts & Automation ----------
class AlertActionRequest(BaseModel):
    status: str  # ACKNOWLEDGED | ACTIONED | DISMISSED
    action_taken: Optional[str] = None
    assign_recommended_rider: bool = False
    update_promised_eta_to_suggested: bool = False


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    order_id: int
    external_order_id: Optional[str] = None
    restaurant_id: int
    restaurant_name: Optional[str] = None
    risk_level: str
    predicted_eta_min: float
    promised_eta_min: int
    predicted_delay_min: float
    title: str
    message: str
    reason_summary: Optional[str] = None
    recommended_rider_id: Optional[int] = None
    recommended_rider_name: Optional[str] = None
    suggested_eta_min: Optional[int] = None
    status: str
    action_taken: Optional[str] = None
    actioned_by: Optional[str] = None
    is_simulated: bool
    created_at: datetime
    actioned_at: Optional[datetime] = None


class AutomationRuleCreate(BaseModel):
    restaurant_id: int
    name: str
    description: Optional[str] = None
    trigger_delay_min: float = 10.0
    risk_level: str = "HIGH"
    traffic_filter: Optional[str] = None
    weather_filter: Optional[str] = None
    actions_json: list[str] = Field(default_factory=lambda: ["create_alert", "recommend_rider", "notify_manager"])
    require_approval: bool = True
    is_active: bool = True


class AutomationRuleUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    trigger_delay_min: Optional[float] = None
    risk_level: Optional[str] = None
    traffic_filter: Optional[str] = None
    weather_filter: Optional[str] = None
    actions_json: Optional[list[str]] = None
    require_approval: Optional[bool] = None
    is_active: Optional[bool] = None


class IntegrationCreate(BaseModel):
    restaurant_id: int
    name: str
    integration_type: str = "WEBHOOK"
    endpoint_url: Optional[str] = None
    auth_header: Optional[str] = None
    rate_limit_per_min: int = 60
    retry_max: int = 3
    is_active: bool = True


class InboundWebhookOrder(BaseModel):
    external_order_id: Optional[str] = None
    customer_name: str = "External POS Customer"
    customer_address: Optional[str] = None
    customer_lat: float
    customer_lon: float
    order_type: str = "Meal"
    weather: str = "Cloudy"
    traffic: str = "High"
    festival: bool = False
    multiple_deliveries: int = 0
    prep_time_min: Optional[int] = None
    promised_eta_min: Optional[int] = None
    order_hour: Optional[int] = None
    auto_assign_rider: bool = False
    notes: Optional[str] = None


class SimulationRunRequest(BaseModel):
    restaurant_id: int
    scenario: str = "rainy_heavy_traffic"  # normal | rainy_heavy_traffic | festival_surge | rider_shortage
    order_count: int = Field(default=6, ge=1, le=20)
    promised_eta_min: Optional[int] = None
    auto_approve_recommendations: bool = False
