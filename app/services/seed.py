"""Idempotent database seeding with multi-restaurant demo data grounded in real ML outputs."""
import random
import secrets
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session

from app.auth import hash_password
from app.ml_service import ml_service
from app.models import (
    AutomationRule,
    Integration,
    ModelMetric,
    Order,
    Prediction,
    Restaurant,
    Rider,
    User,
    WorkflowLog,
)
from app.services.operations import (
    assign_rider_to_order,
    generate_order_code,
    run_prediction_for_order,
)


def seed_model_metrics(db: Session) -> None:
    """Sync real trained model evaluation metrics into the model_metrics table."""
    if not ml_service.loaded:
        return
    for m in ml_service.list_models():
        existing = db.query(ModelMetric).filter(ModelMetric.model_version == m["model_version"]).first()
        if existing:
            existing.is_active = bool(m["is_active"])
            continue
        db.add(ModelMetric(
            model_version=m["model_version"],
            model_name=m["model_name"],
            algorithm=m["algorithm"],
            mae=m["mae"],
            rmse=m["rmse"],
            r2=m["r2"],
            mape=m.get("mape"),
            residual_std=m.get("residual_std", 4.5),
            train_rows=m["train_rows"],
            test_rows=m["test_rows"],
            is_active=bool(m["is_active"]),
            training_time_sec=m.get("training_time_sec"),
            split_strategy=m.get("split_strategy", "chronological_80_20"),
            features_json=m.get("features"),
            feature_importance_json=m.get("feature_importance"),
            slice_metrics_json=m.get("slice_metrics"),
            pred_vs_actual_sample_json=m.get("pred_vs_actual_sample"),
            error_histogram_json=m.get("error_histogram"),
        ))
    db.commit()


def seed_database(db: Session) -> None:
    """Populate initial restaurants, RBAC users, riders, rules, integrations & demo orders."""
    seed_model_metrics(db)

    if db.query(Restaurant).count() > 0:
        return

    restaurants_data = [
        {
            "name": "Pizza Hub Mumbai",
            "slug": "pizza-hub-mumbai",
            "city_code": "MUM",
            "city_type": "Metropolitan",
            "cuisine": "Italian & Pizza",
            "latitude": 19.1219,
            "longitude": 72.8624,
            "promised_eta_default": 32,
            "medium_delay_threshold": 3,
            "high_delay_threshold": 9,
            "default_prep_time_min": 10,
            "api_key": f"diq_mum_{secrets.token_hex(10)}",
            "webhook_url": "https://example.com/webhooks/pizzahub-mumbai",
        },
        {
            "name": "Spice Route Bengaluru",
            "slug": "spice-route-bengaluru",
            "city_code": "BANG",
            "city_type": "Metropolitan",
            "cuisine": "North & South Indian",
            "latitude": 12.9716,
            "longitude": 77.6146,
            "promised_eta_default": 34,
            "medium_delay_threshold": 3,
            "high_delay_threshold": 10,
            "default_prep_time_min": 12,
            "api_key": f"diq_bang_{secrets.token_hex(10)}",
            "webhook_url": "https://example.com/webhooks/spiceroute-blr",
        },
        {
            "name": "Burger Craft Pune",
            "slug": "burger-craft-pune",
            "city_code": "PUNE",
            "city_type": "Metropolitan",
            "cuisine": "Burgers & Fast Casual",
            "latitude": 18.5624,
            "longitude": 73.9166,
            "promised_eta_default": 28,
            "medium_delay_threshold": 3,
            "high_delay_threshold": 8,
            "default_prep_time_min": 8,
            "api_key": f"diq_pune_{secrets.token_hex(10)}",
            "webhook_url": "https://example.com/webhooks/burgercraft-pune",
        },
    ]

    restaurants = []
    for rd in restaurants_data:
        r = Restaurant(**rd)
        db.add(r)
        restaurants.append(r)
    db.flush()

    # Demo RBAC users
    users = [
        User(
            email="admin@deliveriq.ai",
            full_name="Ayesha Khan (Platform Admin)",
            password_hash=hash_password("admin123"),
            role="admin",
            restaurant_id=None,
        ),
        User(
            email="manager@pizzahub.in",
            full_name="Rahul Verma (Pizza Hub Mgr)",
            password_hash=hash_password("manager123"),
            role="manager",
            restaurant_id=restaurants[0].id,
        ),
        User(
            email="manager@spiceroute.in",
            full_name="Kavya Nair (Spice Route Mgr)",
            password_hash=hash_password("manager123"),
            role="manager",
            restaurant_id=restaurants[1].id,
        ),
    ]
    db.add_all(users)

    # Riders per restaurant
    rider_templates = [
        ("Arjun Singh", 25, 4.9, "electric_scooter", 2, 0.008, 0.006, 142, 22.8, 95.8),
        ("Vikram Patel", 29, 4.7, "motorcycle", 1, 0.018, -0.012, 218, 25.4, 92.1),
        ("Sameer Shaikh", 33, 4.4, "scooter", 1, 0.025, 0.014, 189, 27.9, 88.4),
        ("Deepak Yadav", 24, 4.8, "motorcycle", 2, 0.012, 0.010, 96, 23.6, 94.0),
        ("Ritesh Kumar", 31, 4.5, "electric_scooter", 1, 0.032, -0.009, 165, 26.2, 90.2),
    ]

    for rest in restaurants:
        for idx, (name, age, rating, veh, cond, dlat, dlon, comp, avg_m, otr) in enumerate(rider_templates):
            db.add(Rider(
                code=f"{rest.city_code}-R{idx + 1:02d}",
                name=name,
                restaurant_id=rest.id,
                age=age,
                rating=rating,
                vehicle_type=veh,
                vehicle_condition=cond,
                current_lat=round(rest.latitude + dlat, 6),
                current_lon=round(rest.longitude + dlon, 6),
                status="AVAILABLE" if idx < 4 else "OFFLINE",
                active_orders_count=0,
                total_completed=comp,
                avg_delivery_min=avg_m,
                on_time_rate=otr,
                phone=f"+91-98{idx + 1}0{rest.id}45{10 + idx}",
            ))

        # Automation rules per restaurant
        db.add_all([
            AutomationRule(
                restaurant_id=rest.id,
                name="High Delay Escalation (>10 min)",
                description="Flag order, notify restaurant manager, recommend nearest available rider, and suggest ETA update.",
                trigger_delay_min=float(rest.high_delay_threshold),
                risk_level="HIGH",
                actions_json=["create_alert", "recommend_rider", "notify_manager", "update_eta_suggestion", "outbound_webhook"],
                require_approval=True,
                is_active=True,
            ),
            AutomationRule(
                restaurant_id=rest.id,
                name="Traffic Jam Early Warning",
                description="Trigger proactive alert when traffic is Jam and expected delay exceeds 3 min.",
                trigger_delay_min=float(rest.medium_delay_threshold),
                risk_level="MEDIUM",
                traffic_filter="Jam",
                actions_json=["create_alert", "recommend_rider"],
                require_approval=False,
                is_active=True,
            ),
        ])

        # Integrations per restaurant
        db.add_all([
            Integration(
                restaurant_id=rest.id,
                name=f"{rest.name} POS Order Sync",
                integration_type="POS",
                endpoint_url=f"/api/integrations/webhook/order",
                auth_header="X-API-Key",
                secret_masked=rest.api_key[:12] + "••••••",
                rate_limit_per_min=60,
                retry_max=3,
                is_active=True,
                last_status="SUCCESS",
            ),
            Integration(
                restaurant_id=rest.id,
                name="Manager Alert Outbound Webhook",
                integration_type="WEBHOOK",
                endpoint_url=rest.webhook_url,
                auth_header="Bearer",
                secret_masked="whsec_••••••",
                rate_limit_per_min=120,
                retry_max=3,
                is_active=True,
                last_status="SUCCESS",
            ),
            Integration(
                restaurant_id=rest.id,
                name="SMS / WhatsApp ETA Notifier",
                integration_type="NOTIFICATION",
                endpoint_url="https://example.com/notify/sms",
                auth_header="X-Token",
                secret_masked="msg_••••••",
                rate_limit_per_min=90,
                retry_max=3,
                is_active=True,
                last_status="SUCCESS",
            ),
        ])

    db.flush()

    if not ml_service.loaded:
        db.commit()
        return

    # Seed realistic demo active orders + historical completed monitoring records (clearly tagged is_simulated=True)
    rng = random.Random(42)
    pool = ml_service.simulator_pool
    now = datetime.now(timezone.utc)

    active_scenarios = [
        # (rest_idx, customer, weather, traffic, dist_dlat, dist_dlon, multi, fest, promised, status, hour)
        (0, "Rohan Kulkarni", "Stormy", "Jam", 0.068, 0.058, 2, False, 30, "PREPARING", 20),
        (0, "Ananya Iyer", "Cloudy", "High", 0.042, 0.036, 1, False, 30, "READY", 19),
        (0, "Kabir Mehta", "Sunny", "Low", 0.021, 0.019, 0, False, 32, "PICKED_UP", 14),
        (1, "Sneha Reddy", "Fog", "Jam", 0.074, 0.064, 2, True, 32, "PLACED", 21),
        (1, "Divya Menon", "Windy", "Medium", 0.038, 0.031, 0, False, 34, "PREPARING", 18),
        (2, "Meera Kapoor", "Sandstorms", "Jam", 0.061, 0.054, 1, False, 26, "READY", 20),
        (2, "Siddharth Rao", "Sunny", "Medium", 0.025, 0.022, 0, False, 28, "PLACED", 13),
    ]

    for i, (r_idx, cust, weather, traffic, dlat, dlon, multi, fest, promised, status, hour) in enumerate(active_scenarios):
        rest = restaurants[r_idx]
        dist_km = round(((dlat * 111) ** 2 + (dlon * 102) ** 2) ** 0.5, 2)
        order = Order(
            external_order_id=f"ORD-{1024 + i}",
            restaurant_id=rest.id,
            customer_name=cust,
            customer_address=f"Sector {i + 2}, {rest.city_code} Metro",
            customer_lat=round(rest.latitude + dlat, 6),
            customer_lon=round(rest.longitude + dlon, 6),
            distance_km=dist_km,
            order_type=rng.choice(["Meal", "Snack", "Drinks", "Buffet"]),
            weather=weather,
            traffic=traffic,
            festival=fest,
            city_type=rest.city_type,
            city_code=rest.city_code,
            multiple_deliveries=multi,
            prep_time_min=rest.default_prep_time_min,
            promised_eta_min=promised,
            order_hour=hour,
            day_of_week=4,
            status=status,
            is_simulated=True,
            source="seed_demo",
            notes="Pre-seeded demo order for interactive platform walkthrough.",
            created_at=now - timedelta(minutes=8 + i * 5),
        )
        db.add(order)
        db.flush()
        run_prediction_for_order(db, order, rest, trigger_workflows=True)

        # Assign a rider to PICKED_UP orders
        if status == "PICKED_UP":
            rider = db.query(Rider).filter(Rider.restaurant_id == rest.id, Rider.status == "AVAILABLE").first()
            if rider:
                assign_rider_to_order(db, order, rider.id, assigned_by="system")

    # Seed 18 completed historical orders drawn directly from unseen Zomato test rows so monitoring charts shine
    hist_sample = rng.sample(pool, k=min(18, len(pool)))
    for j, row in enumerate(hist_sample):
        rest = restaurants[j % len(restaurants)]
        order = Order(
            external_order_id=generate_order_code("HIS"),
            restaurant_id=rest.id,
            customer_name=f"Historical Order {row['zomato_id']}",
            customer_address=f"Zomato Test Record · {row['city_code']}",
            customer_lat=round(rest.latitude + (row["lat_delta"] or 0.04), 6),
            customer_lon=round(rest.longitude + (row["lon_delta"] or 0.04), 6),
            distance_km=row["distance_km"],
            order_type=row["order_type"],
            weather=row["weather"],
            traffic=row["traffic"],
            festival=row["festival"],
            city_type=row["city_type"],
            city_code=row["city_code"],
            multiple_deliveries=row["multiple_deliveries"],
            prep_time_min=row["prep_time_min"],
            promised_eta_min=rest.promised_eta_default,
            order_hour=row["order_hour"],
            day_of_week=row["day_of_week"],
            vehicle_type=row["vehicle_type"],
            vehicle_condition=row["vehicle_condition"],
            rider_age=row["rider_age"],
            rider_rating=row["rider_rating"],
            status="DELIVERED",
            actual_eta_min=row["actual_delivery_time_min"],
            is_simulated=True,
            source="seed_historical",
            notes=f"Unseen test record from Zomato Dataset.csv (ID: {row['zomato_id']})",
            created_at=now - timedelta(hours=j * 2 + 1),
            delivered_at=now - timedelta(hours=j * 2),
        )
        db.add(order)
        db.flush()
        pred_result, _, _ = run_prediction_for_order(db, order, rest, trigger_workflows=False)
        order.prediction_error_min = round(order.actual_eta_min - pred_result["predicted_eta_min"], 2)

    db.add(WorkflowLog(
        restaurant_id=restaurants[0].id,
        event_type="PLATFORM_INITIALIZED",
        status="SUCCESS",
        summary=f"DeliverIQ seeded with {len(restaurants)} restaurants, active demo orders & {len(hist_sample)} real Zomato test monitoring records.",
        is_simulated=True,
    ))
    db.commit()
