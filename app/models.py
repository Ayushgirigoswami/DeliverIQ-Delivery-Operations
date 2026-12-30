"""SQLAlchemy ORM schema for DeliverIQ (PostgreSQL & SQLite compatible)."""
from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Restaurant(Base):
    __tablename__ = "restaurants"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    slug = Column(String(80), unique=True, nullable=False, index=True)
    city_code = Column(String(20), nullable=False, default="MUM")
    city_type = Column(String(40), nullable=False, default="Metropolitan")
    cuisine = Column(String(80), nullable=False, default="Multi-Cuisine")
    latitude = Column(Float, nullable=False, default=19.0760)
    longitude = Column(Float, nullable=False, default=72.8777)
    promised_eta_default = Column(Integer, nullable=False, default=32)
    medium_delay_threshold = Column(Integer, nullable=False, default=3)
    high_delay_threshold = Column(Integer, nullable=False, default=10)
    default_prep_time_min = Column(Integer, nullable=False, default=10)
    auto_alert_enabled = Column(Boolean, nullable=False, default=True)
    auto_recommend_rider = Column(Boolean, nullable=False, default=True)
    api_key = Column(String(128), unique=True, nullable=False, index=True)
    webhook_url = Column(String(255), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    orders = relationship("Order", back_populates="restaurant", cascade="all, delete-orphan")
    riders = relationship("Rider", back_populates="restaurant", cascade="all, delete-orphan")
    users = relationship("User", back_populates="restaurant")
    rules = relationship("AutomationRule", back_populates="restaurant", cascade="all, delete-orphan")


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(160), unique=True, nullable=False, index=True)
    full_name = Column(String(120), nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(32), nullable=False, default="manager")  # admin | manager | viewer
    restaurant_id = Column(Integer, ForeignKey("restaurants.id", ondelete="SET NULL"), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    restaurant = relationship("Restaurant", back_populates="users")


class Rider(Base):
    __tablename__ = "riders"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(40), unique=True, nullable=False, index=True)
    name = Column(String(100), nullable=False)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    age = Column(Integer, nullable=False, default=27)
    rating = Column(Float, nullable=False, default=4.6)
    vehicle_type = Column(String(40), nullable=False, default="motorcycle")  # motorcycle | scooter | electric_scooter | bicycle
    vehicle_condition = Column(Integer, nullable=False, default=1)  # 0, 1, 2
    current_lat = Column(Float, nullable=False)
    current_lon = Column(Float, nullable=False)
    status = Column(String(24), nullable=False, default="AVAILABLE")  # AVAILABLE | BUSY | OFFLINE
    active_orders_count = Column(Integer, nullable=False, default=0)
    total_completed = Column(Integer, nullable=False, default=0)
    avg_delivery_min = Column(Float, nullable=False, default=26.0)
    on_time_rate = Column(Float, nullable=False, default=91.5)
    phone = Column(String(32), nullable=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    restaurant = relationship("Restaurant", back_populates="riders")
    assignments = relationship("RiderAssignment", back_populates="rider")


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        Index("ix_orders_restaurant_status", "restaurant_id", "status"),
        Index("ix_orders_risk_created", "risk_level", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    external_order_id = Column(String(64), unique=True, nullable=False, index=True)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    assigned_rider_id = Column(Integer, ForeignKey("riders.id", ondelete="SET NULL"), nullable=True)

    customer_name = Column(String(120), nullable=False, default="Guest Customer")
    customer_address = Column(String(255), nullable=True)
    customer_lat = Column(Float, nullable=False)
    customer_lon = Column(Float, nullable=False)
    distance_km = Column(Float, nullable=False)

    order_type = Column(String(40), nullable=False, default="Meal")  # Meal | Snack | Drinks | Buffet
    weather = Column(String(40), nullable=False, default="Sunny")
    traffic = Column(String(40), nullable=False, default="Medium")
    festival = Column(Boolean, nullable=False, default=False)
    city_type = Column(String(40), nullable=False, default="Metropolitan")
    city_code = Column(String(20), nullable=False, default="MUM")
    multiple_deliveries = Column(Integer, nullable=False, default=0)
    prep_time_min = Column(Integer, nullable=False, default=10)
    promised_eta_min = Column(Integer, nullable=False, default=32)
    order_hour = Column(Integer, nullable=False, default=19)
    day_of_week = Column(Integer, nullable=False, default=4)  # 0=Mon..6=Sun

    vehicle_type = Column(String(40), nullable=False, default="motorcycle")
    vehicle_condition = Column(Integer, nullable=False, default=1)
    rider_age = Column(Integer, nullable=False, default=28)
    rider_rating = Column(Float, nullable=False, default=4.6)

    # Lifecycle: PLACED -> PREPARING -> READY -> PICKED_UP -> DELIVERED (or CANCELLED)
    status = Column(String(24), nullable=False, default="PLACED", index=True)
    predicted_eta_min = Column(Float, nullable=True)
    confidence_low_min = Column(Float, nullable=True)
    confidence_high_min = Column(Float, nullable=True)
    expected_delay_min = Column(Float, nullable=True)
    actual_eta_min = Column(Float, nullable=True)
    prediction_error_min = Column(Float, nullable=True)
    risk_level = Column(String(16), nullable=False, default="LOW")  # LOW | MEDIUM | HIGH
    delay_reason = Column(Text, nullable=True)

    is_simulated = Column(Boolean, nullable=False, default=False, index=True)
    source = Column(String(32), nullable=False, default="dashboard")  # dashboard | webhook | simulator | seed_historical
    notes = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
    delivered_at = Column(DateTime(timezone=True), nullable=True)

    restaurant = relationship("Restaurant", back_populates="orders")
    assigned_rider = relationship("Rider", foreign_keys=[assigned_rider_id])
    predictions = relationship("Prediction", back_populates="order", cascade="all, delete-orphan")
    alerts = relationship("DelayAlert", back_populates="order", cascade="all, delete-orphan")
    assignments = relationship("RiderAssignment", back_populates="order", cascade="all, delete-orphan")


class RiderAssignment(Base):
    __tablename__ = "rider_assignments"

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    rider_id = Column(Integer, ForeignKey("riders.id", ondelete="CASCADE"), nullable=False, index=True)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    distance_to_restaurant_km = Column(Float, nullable=False)
    score = Column(Float, nullable=False)
    is_recommended = Column(Boolean, nullable=False, default=False)
    is_override = Column(Boolean, nullable=False, default=False)
    reason = Column(Text, nullable=True)
    assigned_by = Column(String(120), nullable=False, default="system")
    assigned_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    order = relationship("Order", back_populates="assignments")
    rider = relationship("Rider", back_populates="assignments")


class Prediction(Base):
    __tablename__ = "predictions"

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("orders.id", ondelete="CASCADE"), nullable=True, index=True)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=True, index=True)
    model_version = Column(String(64), nullable=False)
    model_name = Column(String(64), nullable=False)
    predicted_eta_min = Column(Float, nullable=False)
    confidence_low_min = Column(Float, nullable=False)
    confidence_high_min = Column(Float, nullable=False)
    promised_eta_min = Column(Integer, nullable=False)
    expected_delay_min = Column(Float, nullable=False)
    risk_level = Column(String(16), nullable=False)
    top_factors_json = Column(JSON, nullable=True)
    input_features_json = Column(JSON, nullable=True)
    actual_eta_min = Column(Float, nullable=True)
    abs_error_min = Column(Float, nullable=True)
    is_simulated = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    order = relationship("Order", back_populates="predictions")


class DelayAlert(Base):
    __tablename__ = "delay_alerts"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_delay_alert_idempotency"),
    )

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    idempotency_key = Column(String(160), nullable=False, index=True)
    risk_level = Column(String(16), nullable=False)
    predicted_eta_min = Column(Float, nullable=False)
    promised_eta_min = Column(Integer, nullable=False)
    predicted_delay_min = Column(Float, nullable=False)
    title = Column(String(200), nullable=False)
    message = Column(Text, nullable=False)
    reason_summary = Column(Text, nullable=True)
    recommended_rider_id = Column(Integer, ForeignKey("riders.id", ondelete="SET NULL"), nullable=True)
    suggested_eta_min = Column(Integer, nullable=True)
    status = Column(String(24), nullable=False, default="OPEN", index=True)  # OPEN | ACKNOWLEDGED | ACTIONED | DISMISSED
    action_taken = Column(String(255), nullable=True)
    actioned_by = Column(String(120), nullable=True)
    is_simulated = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    actioned_at = Column(DateTime(timezone=True), nullable=True)

    order = relationship("Order", back_populates="alerts")
    recommended_rider = relationship("Rider", foreign_keys=[recommended_rider_id])


class AutomationRule(Base):
    __tablename__ = "automation_rules"

    id = Column(Integer, primary_key=True, index=True)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(140), nullable=False)
    description = Column(Text, nullable=True)
    trigger_delay_min = Column(Float, nullable=False, default=10.0)
    risk_level = Column(String(16), nullable=False, default="HIGH")  # ANY | MEDIUM | HIGH
    traffic_filter = Column(String(40), nullable=True)  # optional e.g. Jam
    weather_filter = Column(String(40), nullable=True)  # optional e.g. Stormy
    actions_json = Column(JSON, nullable=False, default=list)  # ["create_alert", "recommend_rider", "notify_manager", "update_eta_suggestion", "outbound_webhook"]
    require_approval = Column(Boolean, nullable=False, default=True)
    is_active = Column(Boolean, nullable=False, default=True)
    executions_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    restaurant = relationship("Restaurant", back_populates="rules")


class WorkflowLog(Base):
    __tablename__ = "workflow_logs"

    id = Column(Integer, primary_key=True, index=True)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    order_id = Column(Integer, ForeignKey("orders.id", ondelete="SET NULL"), nullable=True, index=True)
    rule_id = Column(Integer, ForeignKey("automation_rules.id", ondelete="SET NULL"), nullable=True)
    alert_id = Column(Integer, ForeignKey("delay_alerts.id", ondelete="SET NULL"), nullable=True)
    event_type = Column(String(64), nullable=False, index=True)
    status = Column(String(24), nullable=False, default="SUCCESS")  # SUCCESS | FAILED | PENDING_APPROVAL | RETRIED | APPROVED | REJECTED
    summary = Column(String(255), nullable=False)
    details_json = Column(JSON, nullable=True)
    retry_count = Column(Integer, nullable=False, default=0)
    error_message = Column(Text, nullable=True)
    is_simulated = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class Integration(Base):
    __tablename__ = "integrations"

    id = Column(Integer, primary_key=True, index=True)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    integration_type = Column(String(32), nullable=False)  # POS | WEBHOOK | MAPPING | NOTIFICATION
    endpoint_url = Column(String(255), nullable=True)
    auth_header = Column(String(120), nullable=True)
    secret_masked = Column(String(64), nullable=True)
    rate_limit_per_min = Column(Integer, nullable=False, default=60)
    retry_max = Column(Integer, nullable=False, default=3)
    is_active = Column(Boolean, nullable=False, default=True)
    last_status = Column(String(32), nullable=True)
    last_error = Column(Text, nullable=True)
    total_calls = Column(Integer, nullable=False, default=0)
    failed_calls = Column(Integer, nullable=False, default=0)
    last_called_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class WebhookEvent(Base):
    __tablename__ = "webhook_events"

    id = Column(Integer, primary_key=True, index=True)
    integration_id = Column(Integer, ForeignKey("integrations.id", ondelete="SET NULL"), nullable=True)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    direction = Column(String(16), nullable=False)  # INBOUND | OUTBOUND
    event_type = Column(String(64), nullable=False)
    payload_json = Column(JSON, nullable=True)
    response_code = Column(Integer, nullable=True)
    status = Column(String(24), nullable=False, default="SUCCESS")  # SUCCESS | FAILED | RATE_LIMITED | RETRIED
    error_message = Column(Text, nullable=True)
    retry_count = Column(Integer, nullable=False, default=0)
    latency_ms = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class ModelMetric(Base):
    __tablename__ = "model_metrics"

    id = Column(Integer, primary_key=True, index=True)
    model_version = Column(String(64), unique=True, nullable=False, index=True)
    model_name = Column(String(80), nullable=False)
    algorithm = Column(String(64), nullable=False)
    mae = Column(Float, nullable=False)
    rmse = Column(Float, nullable=False)
    r2 = Column(Float, nullable=False)
    mape = Column(Float, nullable=True)
    residual_std = Column(Float, nullable=False, default=5.0)
    train_rows = Column(Integer, nullable=False)
    test_rows = Column(Integer, nullable=False)
    is_active = Column(Boolean, nullable=False, default=False)
    training_time_sec = Column(Float, nullable=True)
    split_strategy = Column(String(120), nullable=False, default="chronological_80_20")
    features_json = Column(JSON, nullable=True)
    feature_importance_json = Column(JSON, nullable=True)
    slice_metrics_json = Column(JSON, nullable=True)
    pred_vs_actual_sample_json = Column(JSON, nullable=True)
    error_histogram_json = Column(JSON, nullable=True)
    trained_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
