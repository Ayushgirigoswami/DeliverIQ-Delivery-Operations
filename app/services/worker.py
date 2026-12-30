"""Async background operations worker for periodic SLA monitoring and retry handling."""
import asyncio
import logging
from datetime import datetime, timezone

from app.config import settings
from app.database import SessionLocal
from app.ml_service import ml_service
from app.models import Order, Restaurant, WebhookEvent, WorkflowLog
from app.services.operations import create_idempotent_delay_alert, score_rider_recommendations

logger = logging.getLogger("deliveriq.worker")

worker_state = {
    "running": False,
    "cycles_completed": 0,
    "last_run_at": None,
    "last_alerts_checked": 0,
    "last_retries_processed": 0,
}


def run_worker_cycle() -> dict:
    """Execute one synchronous background scan cycle (safe to call from tests or async loop)."""
    if not ml_service.loaded:
        return {"skipped": True, "reason": "ml_not_loaded"}

    db = SessionLocal()
    alerts_created = 0
    retries_processed = 0
    orders_checked = 0
    try:
        # 1. Scan active non-delivered high/medium-risk orders missing alerts (idempotent!)
        active_orders = (
            db.query(Order)
            .filter(Order.status.in_(["PLACED", "PREPARING", "READY", "PICKED_UP"]))
            .all()
        )
        for order in active_orders:
            orders_checked += 1
            if order.risk_level not in {"HIGH", "MEDIUM"} or order.predicted_eta_min is None:
                continue
            rest = db.query(Restaurant).filter(Restaurant.id == order.restaurant_id).first()
            if not rest:
                continue
            recs = score_rider_recommendations(db, rest, traffic=order.traffic)
            best_rider = recs[0] if recs else None
            pred_stub = {
                "risk_level": order.risk_level,
                "predicted_eta_min": order.predicted_eta_min,
                "expected_delay_min": order.expected_delay_min or 0.0,
                "delay_reason": order.delay_reason or "Elevated delivery delay risk detected by worker.",
            }
            _, created = create_idempotent_delay_alert(db, order, rest, pred_stub, best_rider)
            if created:
                alerts_created += 1

        # 2. Retry failed webhook events up to max 3 retries (demo-safe simulation)
        failed_webhooks = (
            db.query(WebhookEvent)
            .filter(WebhookEvent.status == "FAILED", WebhookEvent.retry_count < 3)
            .limit(10)
            .all()
        )
        for evt in failed_webhooks:
            evt.retry_count += 1
            evt.status = "RETRIED"
            evt.error_message = None
            retries_processed += 1
            db.add(WorkflowLog(
                restaurant_id=evt.restaurant_id,
                event_type="WEBHOOK_AUTO_RETRY",
                status="RETRIED",
                summary=f"Background worker retried webhook event #{evt.id} (attempt {evt.retry_count})",
                retry_count=evt.retry_count,
            ))

        db.commit()
    except Exception as exc:
        db.rollback()
        logger.warning("Worker cycle error: %s", exc)
    finally:
        db.close()

    worker_state["cycles_completed"] += 1
    worker_state["last_run_at"] = datetime.now(timezone.utc).isoformat()
    worker_state["last_alerts_checked"] = orders_checked
    worker_state["last_retries_processed"] = retries_processed
    return {
        "orders_checked": orders_checked,
        "alerts_created": alerts_created,
        "retries_processed": retries_processed,
    }


async def start_background_worker() -> None:
    if not settings.WORKER_ENABLED:
        return
    worker_state["running"] = True
    logger.info("DeliverIQ background operations worker started (interval=%ss)", settings.WORKER_INTERVAL_SECONDS)
    try:
        while worker_state["running"]:
            await asyncio.to_thread(run_worker_cycle)
            await asyncio.sleep(settings.WORKER_INTERVAL_SECONDS)
    except asyncio.CancelledError:
        worker_state["running"] = False
        logger.info("DeliverIQ background worker stopped.")
