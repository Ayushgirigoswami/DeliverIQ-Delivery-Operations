"""Delivery Operations Simulator: replays real unseen Zomato test-set orders with full workflow automation."""
import random
from typing import Any, Optional
from sqlalchemy.orm import Session

from app.ml_service import ml_service
from app.models import Order, Restaurant, WorkflowLog
from app.services.operations import (
    assign_rider_to_order,
    generate_order_code,
    run_prediction_for_order,
    serialize_alert,
)

SCENARIOS = {
    "normal": {
        "label": "Normal Evening Service",
        "description": "Balanced demand, mostly medium traffic, clear weather — baseline historical replay.",
        "weather_override": None,
        "traffic_override": None,
        "festival": False,
        "promised_eta_default": 32,
        "extra_batch": 0,
    },
    "rainy_heavy_traffic": {
        "label": "Monsoon Storm + Heavy Traffic",
        "description": "Severe evening rainstorms with gridlocked Jam traffic to stress-test delay detection & alerts.",
        "weather_override": "Stormy",
        "traffic_override": "Jam",
        "festival": False,
        "promised_eta_default": 30,
        "extra_batch": 1,
    },
    "festival_surge": {
        "label": "Festival Peak Surge",
        "description": "High-volume festival dinner rush with batched orders and extended preparation demand.",
        "weather_override": "Cloudy",
        "traffic_override": "High",
        "festival": True,
        "promised_eta_default": 28,
        "extra_batch": 2,
    },
    "rider_shortage": {
        "label": "Rider Capacity Crunch",
        "description": "Multi-drop batching (2-3 orders per rider) with tight promised SLAs.",
        "weather_override": "Fog",
        "traffic_override": "Jam",
        "festival": False,
        "promised_eta_default": 26,
        "extra_batch": 2,
    },
}

CUSTOMER_NAMES = [
    "Aarav Sharma", "Priya Nair", "Rohan Kulkarni", "Ananya Iyer", "Kabir Mehta",
    "Sneha Reddy", "Vikram Joshi", "Divya Menon", "Arjun Verma", "Meera Kapoor",
    "Siddharth Rao", "Neha Deshmukh", "Karan Malhotra", "Pooja Bhat", "Nikhil Gupta",
]


def run_simulation_batch(
    db: Session,
    restaurant: Restaurant,
    scenario_key: str = "rainy_heavy_traffic",
    order_count: int = 6,
    promised_eta_min: Optional[int] = None,
    auto_approve_recommendations: bool = False,
) -> dict[str, Any]:
    scenario = SCENARIOS.get(scenario_key, SCENARIOS["rainy_heavy_traffic"])
    pool = ml_service.simulator_pool
    if not pool:
        raise RuntimeError("Simulator pool is empty. Run `python ml/train.py` first.")

    chosen_rows = random.sample(pool, k=min(order_count, len(pool)))
    promised = promised_eta_min or scenario["promised_eta_default"]

    events = []
    high_risk_count = 0
    medium_risk_count = 0
    low_risk_count = 0
    alerts_triggered = 0
    abs_errors = []

    for idx, row in enumerate(chosen_rows):
        weather = scenario["weather_override"] or row["weather"]
        traffic = scenario["traffic_override"] or row["traffic"]
        festival = bool(scenario["festival"] or row["festival"])
        multi = min(3, int(row["multiple_deliveries"]) + scenario["extra_batch"])

        cust_lat = round(restaurant.latitude + max(0.015, min(0.14, row["lat_delta"] or 0.05)), 6)
        cust_lon = round(restaurant.longitude + max(0.015, min(0.14, row["lon_delta"] or 0.05)), 6)
        ext_id = generate_order_code("SIM")

        order = Order(
            external_order_id=ext_id,
            restaurant_id=restaurant.id,
            customer_name=random.choice(CUSTOMER_NAMES),
            customer_address=f"Historical replay #{row['zomato_id']} ({row['city_code']})",
            customer_lat=cust_lat,
            customer_lon=cust_lon,
            distance_km=row["distance_km"],
            order_type=row["order_type"],
            weather=weather,
            traffic=traffic,
            festival=festival,
            city_type=row["city_type"],
            city_code=restaurant.city_code,
            multiple_deliveries=multi,
            prep_time_min=row["prep_time_min"],
            promised_eta_min=promised,
            order_hour=row["order_hour"] if scenario_key == "normal" else random.choice([19, 20, 21]),
            day_of_week=row["day_of_week"],
            vehicle_type=row["vehicle_type"],
            vehicle_condition=row["vehicle_condition"],
            rider_age=row["rider_age"],
            rider_rating=row["rider_rating"],
            status="PLACED",
            is_simulated=True,
            source="simulator",
            notes=f"SIMULATED REPLAY ({scenario['label']}) · Zomato ID {row['zomato_id']} · Historical actual: {row['actual_delivery_time_min']} min",
        )
        db.add(order)
        db.flush()

        pred_result, alert, recs = run_prediction_for_order(db, order, restaurant, trigger_workflows=True)
        best_rider = recs[0] if recs else None

        action_status = "PENDING_APPROVAL" if alert else "NORMAL_MONITORING"
        if alert:
            alerts_triggered += 1
            if auto_approve_recommendations and best_rider:
                assign_rider_to_order(
                    db, order, best_rider["rider_id"], assigned_by="simulator_auto", reason="Auto-approved during simulation"
                )
                alert.status = "ACTIONED"
                alert.action_taken = f"Auto-assigned {best_rider['name']} (simulation)"
                action_status = "AUTO_ASSIGNED"

        if pred_result["risk_level"] == "HIGH":
            high_risk_count += 1
        elif pred_result["risk_level"] == "MEDIUM":
            medium_risk_count += 1
        else:
            low_risk_count += 1

        hist_actual = float(row["actual_delivery_time_min"])
        if scenario_key == "normal":
            abs_errors.append(abs(hist_actual - pred_result["predicted_eta_min"]))

        events.append({
            "step": idx + 1,
            "order_id": order.id,
            "external_order_id": ext_id,
            "zomato_source_id": row["zomato_id"],
            "distance_km": row["distance_km"],
            "weather": weather,
            "traffic": traffic,
            "festival": festival,
            "multiple_deliveries": multi,
            "predicted_eta_min": pred_result["predicted_eta_min"],
            "confidence_low_min": pred_result["confidence_low_min"],
            "confidence_high_min": pred_result["confidence_high_min"],
            "promised_eta_min": promised,
            "expected_delay_min": pred_result["expected_delay_min"],
            "historical_actual_min": hist_actual,
            "risk_level": pred_result["risk_level"],
            "delay_reason": pred_result["delay_reason"],
            "recommended_rider": best_rider,
            "alert": serialize_alert(alert) if alert else None,
            "action_status": action_status,
            "is_simulated": True,
        })

    db.add(WorkflowLog(
        restaurant_id=restaurant.id,
        event_type="SIMULATION_BATCH_COMPLETED",
        status="SUCCESS",
        summary=f"Simulated {len(events)} orders under '{scenario['label']}' ({high_risk_count} high-risk, {alerts_triggered} alerts)",
        details_json={"scenario": scenario_key, "order_count": len(events), "high_risk": high_risk_count, "alerts": alerts_triggered},
        is_simulated=True,
    ))
    db.commit()

    return {
        "scenario": scenario_key,
        "scenario_label": scenario["label"],
        "scenario_description": scenario["description"],
        "is_simulated": True,
        "disclaimer": "All replayed orders above are clearly labeled SIMULATED records drawn from the held-out Zomato test dataset.",
        "summary": {
            "total_orders": len(events),
            "high_risk": high_risk_count,
            "medium_risk": medium_risk_count,
            "low_risk": low_risk_count,
            "alerts_triggered": alerts_triggered,
            "avg_predicted_eta_min": round(sum(e["predicted_eta_min"] for e in events) / len(events), 1),
            "baseline_mae_min": round(sum(abs_errors) / len(abs_errors), 2) if abs_errors else None,
        },
        "events": events,
    }
