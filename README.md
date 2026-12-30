# DeliverIQ — AI-Powered Food Delivery Intelligence & Operations Platform

DeliverIQ is a production-style **Machine Learning + Forward Deployed Engineering (FDE) + Full-Stack** platform that predicts food delivery ETAs, identifies delay risks, recommends optimal riders, automates idempotent operational alerts, and integrates with external restaurant POS systems through REST APIs and webhooks.

---

## Architecture

```mermaid
flowchart LR
    A[Restaurant Order / POS Webhook] --> B[FastAPI Backend]
    B --> C[(PostgreSQL / SQLite)]
    B --> D[Shared Feature Engineering]
    D --> E[ML ETA Pipeline<br/>XGBoost / RF / DT / LR]
    E --> F[Delay Risk Engine]
    F -->|Risk HIGH/MEDIUM| G[Idempotent Alert Creator]
    F -->|Risk LOW| H[Normal Monitoring]
    G --> I[Automation Rules &<br/>Background Worker]
    I --> J[Rider Recommendation Engine]
    G --> K[Operations Dashboard]
    J --> K
    C --> L[Analytics & Model Monitoring]
```

---

## Quick Start (Windows / PowerShell)

### Option 1: One-click launcher
Double-click `start.bat` (or run `.\start.bat` in PowerShell). It trains the ML models (if not yet trained), opens your browser, and starts the server.

### Option 2: Manual commands
```powershell
# 1. Inspect dataset (optional EDA)
python3.11 scripts/eda.py

# 2. Train & compare all 4 ML models on Zomato Dataset.csv
python3.11 ml/train.py

# 3. Run the platform
python3.11 -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### Real Model Comparison (Chronological 80/20 Split — Zero Leakage)

Trained on **36,467** rows (`2022-02-11` → `2022-03-29`), evaluated on **9,117** unseen future rows (`2022-03-29` → `2022-04-06`):

| Model | MAE (min) | RMSE (min) | R² | MAPE | Fit Time |
|-------|----------:|-----------:|---:|-----:|---------:|
| Linear Regression (Baseline) | 4.788 | 6.052 | 0.5922 | 21.3% | 0.23s |
| Decision Tree Regressor | 3.357 | 4.240 | 0.7998 | 14.5% | 0.86s |
| Random Forest Regressor | 3.211 | 4.009 | 0.8210 | 13.9% | 9.72s |
| **XGBoost Regressor (Active)** | **3.166** | **3.951** | **0.8262** | **13.7%** | 2.46s |

Open:
- **Operations Dashboard:** `http://localhost:8000`
- **Swagger / OpenAPI Docs:** `http://localhost:8000/docs`
- **ReDoc:** `http://localhost:8000/redoc`
- **Health Check:** `http://localhost:8000/api/health`

### Run Automated Tests
```powershell
pytest -v
```

---

## Demo Accounts (RBAC & Multi-Restaurant Isolation)

| Role | Email | Password | Scope |
|------|-------|----------|-------|
| Platform Admin | `admin@deliveriq.ai` | `admin123` | All restaurants |
| Manager | `manager@pizzahub.in` | `manager123` | Pizza Hub Mumbai only |
| Manager | `manager@spiceroute.in` | `manager123` | Spice Route Bengaluru only |

*(You can also explore the dashboard immediately before signing in, then use the **Sign In** button to test tenant isolation.)*

---

## Core Modules Built

1. **ML Engine (`ml/features.py`, `ml/train.py`, `app/ml_service.py`)**
   - Cleans `Zomato Dataset.csv` (handles Excel decimal times like `0.458333333`, `Metropolitian` typo, coordinate deltas, missing values).
   - Shared feature engineering eliminates training/serving skew: Haversine GPS distance, cyclical hour encoding, peak hour, weekend, festival flag, traffic/weather severity & interaction terms, and train-only smoothed historical city/traffic baselines.
   - **Zero data leakage**: Chronological 80/20 split by `Order_Date` & `Time_Orderd`; target `Time_taken (min)` is never used as an input feature.
   - Compares **Linear Regression**, **Decision Tree**, **Random Forest**, and **XGBoost** on identical unseen test rows.
   - Returns **80% residual-based prediction intervals** and **per-prediction TreeSHAP local explanations**.
   - Live model registry switcher from the dashboard.

2. **Smart Order Management (`app/routers/orders.py`)**
   - Lifecycle: `PLACED → PREPARING → READY → PICKED_UP → DELIVERED`.
   - Real-time ML ETA preview while creating orders.
   - Recording actual delivery time logs `prediction_error_min` for model monitoring and updates rider stats.

3. **Delay Risk Engine & Idempotent Alerts (`app/services/operations.py`, `app/routers/alerts.py`)**
   - Configurable per-restaurant `medium_delay_threshold` and `high_delay_threshold`.
   - Enforces DB unique constraint on `idempotency_key = order:{id}:risk:{risk_level}` so repeated predictions never create duplicate alerts.
   - One-click operator actions: Assign recommended rider, Update promised ETA to suggested value, Acknowledge, Dismiss.

4. **Intelligent Rider Assignment (`app/routers/riders.py`)**
   - Scores distance to restaurant, active workload, rating, vehicle condition, availability, and traffic fit.
   - Tracks recommended dispatches vs manual manager overrides.

5. **Enterprise API Integrations (`app/routers/integrations.py`)**
   - `POST /api/integrations/webhook/order` authenticated via per-restaurant `X-API-Key`.
   - Sliding-window rate limiting, idempotent `external_order_id` replay handling, inbound/outbound webhook event logs, latency tracking, and retry worker.

6. **Automation Worker (`app/services/worker.py`, `app/routers/rules.py`)**
   - Periodic background loop checking active delayed orders for missing alerts (idempotent) and auto-retrying failed webhook deliveries.
   - Configurable per-restaurant automation rules with human approval workflow logs.

7. **Delivery Operations Simulator (`app/services/simulator.py`, `app/routers/simulator.py`)**
   - Replays real unseen rows from the Zomato test set across 4 scenarios (*Normal*, *Monsoon Storm + Heavy Traffic*, *Festival Peak Surge*, *Rider Capacity Crunch*).
   - All replayed orders are clearly labeled `SIM`.

8. **Multi-Restaurant Tenants & PostgreSQL Support (`app/database.py`, `app/models.py`)**
   - Local zero-config SQLite fallback out of the box.
   - Switch to **PostgreSQL / Supabase** simply by setting `DATABASE_URL` in `.env`.

---

## Known Dataset Limitations

`Zomato Dataset.csv` contains historical order timestamps, coordinates, weather, traffic, rider demographics, and actual delivery times. It does **not** include:
- Live rider GPS positions or real-time availability
- Restaurant-specific customer SLA promises
- Live customer SMS/WhatsApp delivery events

DeliverIQ handles these honestly through configurable tenant settings, external webhook endpoints, and clearly labeled `SIM` workflows.

---

## Deploy with Docker / Render + Supabase

### Docker Compose (FastAPI + PostgreSQL 16)
```powershell
docker compose up --build
```

### Render + Supabase
1. Create a managed PostgreSQL database on **Supabase** and copy its connection string.
2. Push this repo to GitHub and create a new **Web Service** on **Render** (uses `render.yaml`).
3. Set `DATABASE_URL` to your Supabase Postgres URI.
4. Render builds dependencies, trains models, starts `uvicorn`, and monitors `/api/health`.
