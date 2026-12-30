# DeliverIQ — AI-Powered Food Delivery Intelligence & Operations Platform

> An intelligent delivery operations platform that predicts order arrival times, detects delay risks before they breach SLAs, recommends optimal delivery riders, and automates operational workflows for multi-restaurant teams using Machine Learning and Forward Deployed Engineering (FDE).

[![Python 3.11](https://img.shields.io/badge/Python-3.11-047857?style=flat-square)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.116-0F172A?style=flat-square)](https://fastapi.tiangolo.com/)
[![XGBoost](https://img.shields.io/badge/XGBoost-R%C2%B2%200.8262-047857?style=flat-square)](https://xgboost.readthedocs.io/)
[![Tests](https://img.shields.io/badge/Pytest-7%2F7%20passing-047857?style=flat-square)](#run-automated-tests)

---

## 1. Problem Statement

Food delivery companies and restaurants lose customer trust and operational efficiency due to disconnected systems and reactive monitoring:

- **Inaccurate delivery estimates:** Static promised ETAs ignore live traffic density, weather severity, batching load, rider profile, and order hour.
- **Unexpected delays:** Restaurant managers cannot spot which orders are likely to arrive late until customers complain.
- **Manual monitoring:** Staff must track orders, rider load, and SLA drift manually across tabs or spreadsheets.
- **Suboptimal rider allocation:** Dispatch assignments often ignore rider distance to the restaurant, active order load, rating, and vehicle condition.
- **Limited operational visibility:** No centralized console to analyze city, traffic, weather, and prediction-vs-actual performance.
- **Disconnected systems:** POS/order intake, ML predictions, alerts, and notifications operate independently without reliable API integration.

### Real-World Example *(Illustrative Scenario)*

Suppose **Pizza Hub Mumbai** receives a new order during a rainy evening rush:

| Field | Value |
|-------|-------|
| Order ID | `ORD-1025` |
| Distance | `7.2 km` |
| Weather / Traffic | `Stormy` / `Jam` |
| Batched Deliveries | `2 extra drops` |
| Promised SLA | `28 min` |

Without intelligence, the kitchen treats `ORD-1025` like a normal `28 min` order until it is already late.

With **DeliverIQ**:
1. **ML Prediction:** Estimates delivery time (e.g., `39.2 min`, 80% interval, `+11.2 min` expected delay → **`HIGH` Risk**).
2. **Local Explanation (TreeSHAP):** Highlights exact drivers (e.g., batched deliveries, vehicle condition, rider rating, traffic/weather).
3. **Automated Workflow:** Creates a **single idempotent delay alert**, evaluates per-restaurant rules, and logs an audit trail.
4. **Rider Recommendation:** Scores available riders by proximity, workload, rating, and vehicle fit, recommending the best match.
5. **Operator Action:** Manager approves rider assignment and/or updates the customer ETA to the suggested value in one click.
6. **Feedback Loop:** Once delivered, actual delivery time is recorded alongside the predicted ETA to track real-world prediction error.

---

## 2. Solution

**DeliverIQ** turns historical delivery records into automated operational decisions rather than stopping at standalone ML metrics. It unifies:

- **Leak-free ML ETA Prediction:** Shared training/serving feature pipeline comparing 4 regression models on a chronological split, complete with 80% prediction intervals and TreeSHAP local explanations.
- **Configurable Delay Risk Engine:** Per-restaurant SLA thresholds (`medium_delay_threshold`, `high_delay_threshold`) classify every order as `LOW`, `MEDIUM`, or `HIGH` risk.
- **Idempotent Automated Alerts & Background Worker:** Database-enforced unique constraint on `(order_id, risk_level)` guarantees repeated predictions never spam duplicate alerts; an async worker continuously monitors active orders and retries failed webhooks.
- **Smart Rider Assignment:** Multi-factor scoring ranks riders by distance, active jobs, rating, availability, and vehicle fit, while tracking recommended dispatches vs manual overrides.
- **Enterprise POS Integration Layer (FDE):** API-key authenticated inbound order webhooks (`POST /api/integrations/webhook/order`) with sliding-window rate limiting, idempotent `external_order_id` replay handling, event logs, and latency tracking.
- **Multi-Restaurant Tenant Isolation (RBAC):** JWT authentication separating platform admins from single-restaurant managers.
- **Operations Replay Simulator:** Replays unseen held-out rows from `Zomato Dataset.csv` across 4 stress-test scenarios (clearly tagged `SIM`).

---

## 3. Tech Stack

| Layer | Technology |
|-------|------------|
| **Backend API** | Python 3.11, FastAPI, Uvicorn, Pydantic v2 |
| **Database & ORM** | SQLAlchemy 2.0 (PostgreSQL / Supabase ready + zero-config SQLite fallback) |
| **Machine Learning** | Pandas, NumPy, Scikit-learn, XGBoost, Joblib |
| **Explainability** | XGBoost TreeSHAP (`pred_contribs=True`) + ablation fallback |
| **Frontend Dashboard** | HTML5, CSS3, Vanilla JavaScript (SPA), Chart.js, inline monochrome SVGs |
| **Auth & Security** | JWT (`PyJWT`), `bcrypt` password hashing, per-tenant `X-API-Key` |
| **Automation** | Python `asyncio` background operations worker |
| **API Docs** | OpenAPI / Swagger UI (`/docs`), ReDoc (`/redoc`) |
| **Testing** | Pytest, FastAPI `TestClient` (`httpx`) |
| **Deployment** | Docker, Docker Compose (PostgreSQL 16), Render (`render.yaml`) |

---

## 4. Architecture & Workflow Pipeline

### System Architecture

```mermaid
flowchart LR
    A["Restaurant POS / External Order"] -->|X-API-Key Webhook| B["FastAPI Backend"]
    U["Operations Manager"] -->|JWT / Dashboard| B
    B --> C[("PostgreSQL / SQLite (12 Tables)")]
    B --> D["Shared Feature Pipeline (ml/features.py)"]
    D --> E["Active ML Model (XGBoost / RF / DT / LR)"]
    E --> F["Delay Risk Engine (Tenant Thresholds)"]
    F -->|HIGH / MEDIUM| G["Idempotent Alert Engine (Unique Key)"]
    F -->|LOW| H["Normal Order Monitoring"]
    G --> I["Automation Rules & Worker"]
    I --> J["Smart Rider Scorer"]
    G --> K["Operations Dashboard"]
    J --> K
    I -->|Outbound Webhook & Retry| A
    C --> L["Analytics & Monitoring"]
```

### ML Training-to-Serving Pipeline

```mermaid
flowchart TD
    R["Raw Zomato Dataset.csv (45,584 rows, 20 cols)"] --> C["Data Cleaning: Excel times, GPS deltas, typos, nulls"]
    C --> S["Chronological 80/20 Split (Train 36,467 / Test 9,117)"]
    S --> F["Feature Engineering: Haversine km, cyclical hour, interactions, train-only baselines"]
    F --> M["Train & Compare: LR, Decision Tree, Random Forest, XGBoost"]
    M --> E["Evaluate on 9,117 Unseen Rows: MAE, RMSE, R2, MAPE, Slices"]
    E --> B["Select Best Model: XGBoost (RMSE 3.951 min)"]
    B --> P["Save Artifacts: models/*.joblib, metadata, analytics, simulator pool"]
    P --> API["FastAPI Inference: ETA, 80% Interval, TreeSHAP Factors"]
```

### Order Operations Workflow

```mermaid
flowchart LR
    O["Order PLACED"] --> P["ML Predict ETA & Delay Risk"]
    P -->|Delay Above Threshold| AL["Create Idempotent Alert & Run Rules"]
    AL --> RD["Recommend Rider & Suggested ETA"]
    RD --> AP["Manager Approves, Assigns, or Overrides"]
    AP --> ST["PREPARING -> READY -> PICKED_UP -> DELIVERED"]
    P -->|On Track| ST
    ST --> FB["Record Actual Time & Prediction Error"]
```

---

## 5. Impact & Results

### Real Model Evaluation (Chronological 80/20 Split — Zero Leakage)

All models were trained on **36,467** earlier orders (`2022-02-11` → `2022-03-29`) and evaluated on **9,117** unseen future orders (`2022-03-29` → `2022-04-06`). Target `Time_taken (min)` and future data are strictly excluded from input features; historical city/traffic baselines are fit **only on the training split**.

| Model | MAE (min) | RMSE (min) | R² Score | MAPE | Fit Time |
|-------|----------:|-----------:|---------:|-----:|---------:|
| Linear Regression *(baseline)* | 4.788 | 6.052 | 0.5922 | 21.3% | 0.23s |
| Decision Tree Regressor | 3.357 | 4.240 | 0.7998 | 14.5% | 0.86s |
| Random Forest Regressor | 3.211 | 4.009 | 0.8210 | 13.9% | 9.72s |
| **XGBoost Regressor *(active)*** | **3.166** | **3.951** | **0.8262** | **13.7%** | 2.46s |

### Quantified Improvement Over Baseline

- **MAE reduced by 33.9%** (`4.788` → `3.166 min`, saving **1.62 min** average error per order) compared to Linear Regression.
- **RMSE reduced by 34.7%** (`6.052` → `3.951 min`), cutting large estimation misses during peak/storm surges.
- **R² improved by +0.2340** (`0.5922` → `0.8262`), explaining **82.6%** of delivery-time variance on unseen future days.
- **Zero rows lost during cleaning:** Handled all **45,584** records across **22 cities** and **1,320 unique riders**, including `4,068` Excel decimal `Time_Orderd` entries, `4,127` decimal `Time_Order_picked` entries, `34,087` `Metropolitian` typos, and `3,640` zero-origin / negative-flipped GPS rows.

### Operational & Engineering Impact

- **Proactive Delay Triage:** Converts raw ETA predictions into risk tiers, human-readable root causes, and one-click recovery actions.
- **Alert Reliability:** Unique database constraint prevents duplicate alerts even under repeated webhook retries or manual re-predictions.
- **End-to-End Integration:** External POS systems receive ETA, delay risk, alert status, and recommended rider in a single authenticated API call with rate limiting and latency logging.
- **Model Governance:** Live model switching, segment-level slice monitoring (traffic, weather, city tier), and continuous predicted-vs-actual error tracking.
- **Verified Quality:** `7/7` automated `pytest` tests covering feature parsing, leakage checks, TreeSHAP explanations, idempotent alerts, POS webhook auth/replay, RBAC tenant isolation, and simulator replays.

### Known Dataset Limitations

`Zomato Dataset.csv` contains historical order timestamps, coordinates, weather, traffic, rider demographics, and actual delivery times. It does **not** include:
- Live rider GPS positions or real-time availability
- Restaurant-specific customer SLA promises
- Live customer SMS/WhatsApp delivery events

DeliverIQ addresses these honestly via configurable tenant settings, external webhook endpoints, and clearly labeled `SIM` workflows.

---

## 6. Core Modules & File Map

| Module | Key Files | Purpose |
|--------|-----------|---------|
| **ML Pipeline** | `ml/features.py`, `ml/train.py`, `app/ml_service.py` | Shared cleaning, feature engineering, training, model registry & TreeSHAP inference |
| **API & DB Schema** | `app/main.py`, `app/models.py`, `app/database.py`, `app/auth.py` | 12 SQLAlchemy tables, JWT RBAC, API keys, Swagger/OpenAPI |
| **Operations Engine** | `app/services/operations.py`, `app/routers/orders.py`, `alerts.py`, `riders.py` | Risk engine, idempotent alerts, rider scoring & order lifecycle |
| **Automation Worker** | `app/services/worker.py`, `app/routers/rules.py` | Periodic SLA drift checks, rule logs & webhook retry handling |
| **Integrations (FDE)** | `app/routers/integrations.py` | Inbound POS webhook, sliding-window rate limit & event logs |
| **Simulator** | `app/services/simulator.py`, `app/routers/simulator.py` | Real unseen Zomato test-set replay across 4 operational scenarios |
| **Dashboard SPA** | `static/index.html`, `static/css/styles.css`, `static/js/app.js` | 8-view slate/emerald operations console with Chart.js visualizations |
| **Tests** | `tests/test_deliveriq.py` | End-to-end automated verification suite |

---

## 7. Quick Start (Windows / PowerShell)

### Option 1 — One-click launcher
Double-click `start.bat` (or run `.\start.bat` in PowerShell).

### Option 2 — Manual commands
```powershell
# 1. Inspect dataset (optional EDA)
python3.11 scripts/eda.py

# 2. Train & compare all 4 ML models on Zomato Dataset.csv
python3.11 ml/train.py

# 3. Start the server
python3.11 -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open:
- **Operations Dashboard:** `http://localhost:8000`
- **Swagger API Docs:** `http://localhost:8000/docs`
- **Health Check:** `http://localhost:8000/api/health`

### Run Automated Tests
```powershell
python3.11 -m pytest -v
```

### Demo Accounts (RBAC & Multi-Restaurant Isolation)

| Role | Email | Password | Scope |
|------|-------|----------|-------|
| Platform Admin | `admin@deliveriq.ai` | `admin123` | All restaurants |
| Manager | `manager@pizzahub.in` | `manager123` | Pizza Hub Mumbai only |
| Manager | `manager@spiceroute.in` | `manager123` | Spice Route Bengaluru only |

*(You can browse the dashboard immediately before signing in, then click **Sign In** in the top bar to test tenant isolation.)*

---

## 8. Deploy for Free (Render + Optional Supabase/Neon)

### Docker Compose (Local FastAPI + PostgreSQL 16)
```powershell
docker compose up --build
```

### Render Free Web Service
1. Push this repo to GitHub and create a **New Web Service** on **[Render](https://render.com)**.
2. Set:
   - **Build Command:** `pip install -r requirements.txt && python ml/train.py`
   - **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - **Health Check Path:** `/api/health`
3. Add env vars: `PYTHON_VERSION=3.11.9`, `APP_ENV=production`, `WORKER_ENABLED=true`, `SECRET_KEY` (generated), and optional `DATABASE_URL` from **Supabase** or **Neon** PostgreSQL (leave unset to use SQLite).
