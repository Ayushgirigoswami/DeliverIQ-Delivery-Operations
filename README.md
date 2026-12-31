# DeliverIQ — AI-Powered Food Delivery Intelligence & Operations Platform

> **One-line summary:** DeliverIQ predicts food delivery times using machine learning, detects delay risks before SLAs are missed, explains *why* an order will be late, recommends the best rider, and automates duplicate-free alerts for multi-restaurant operations.

[![Python 3.11](https://img.shields.io/badge/Python-3.11-047857?style=flat-square)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-0F172A?style=flat-square)](https://fastapi.tiangolo.com/)
[![XGBoost](https://img.shields.io/badge/XGBoost-R%C2%B2%200.8262-047857?style=flat-square)](https://xgboost.readthedocs.io/)
[![Tests](https://img.shields.io/badge/Pytest-7%2F7%20passing-047857?style=flat-square)](#run-automated-tests)

---

## Table of Contents

1. [Problem Statement](#1-problem-statement)
2. [Real-World Example](#2-real-world-example-how-deliveriq-helps)
3. [Solution](#3-solution)
4. [Tech Stack](#4-tech-stack)
5. [Architecture Diagram](#5-architecture-diagram)
6. [How It Works (End-to-End Flow)](#6-how-it-works-end-to-end-flow)
7. [Workflow & ML Pipeline Diagrams](#7-workflow--ml-pipeline-diagrams)
8. [Impact & Real Results](#8-impact--real-results)
9. [Dashboard Modules](#9-dashboard-modules)
10. [Quick Start & API Docs](#10-quick-start--api-docs)
11. [Free Cloud Deployment (Render + Postgres)](#11-free-cloud-deployment-render--postgres)
12. [Known Dataset Limitations](#12-known-dataset-limitations)

---

## 1. Problem Statement

Restaurants and food delivery platforms lose customer trust and revenue because they react to delays **after** orders are already late:

| Operational Problem | Why It Hurts |
|---------------------|--------------|
| **Inaccurate ETAs** | Static promises (like "30 min for everyone") ignore traffic, rain, distance, batching, and rider condition. |
| **Surprise late deliveries** | Managers only discover an order is delayed when a customer complains. |
| **Manual tracking** | Staff manually watch order queues and rider load across disconnected tools. |
| **Poor rider assignment** | Dispatch often ignores rider proximity, active order workload, rating, and vehicle fit. |
| **No visibility into performance** | Teams lack one place to track on-time rate, city/weather delays, and prediction accuracy. |
| **Disconnected systems** | External POS orders, ML models, alerts, and notifications do not talk to each other reliably. |

---

## 2. Real-World Example *(How DeliverIQ Helps)*

> *Illustrative walkthrough using real XGBoost model behavior on the Zomato dataset.*

Imagine **Pizza Hub Mumbai** receives order **`ORD-1025`** during a stormy evening rush:

- **Distance:** `9.3 km`
- **Weather / Traffic:** `Stormy` / `Jam`
- **Batched Deliveries:** `2 extra drops`
- **Assigned Rider Profile:** `4.0★` rating, vehicle condition `0/2`, age `34`
- **Promised SLA:** `28 minutes`

### Without DeliverIQ
The order sits in the queue with a static `28 min` promise. Staff only realize it is late after 30+ minutes have passed.

### With DeliverIQ
1. **ML ETA Prediction:** Predicts **`39.2 min`** (80% interval shown, **`+11.2 min` expected delay**).
2. **Root-Cause Explanation (TreeSHAP):** Shows *exactly* what drove the delay (`batched deliveries: +3.8m`, `vehicle condition 0/2: +2.87m`, `rider rating 4.0★: +2.32m`).
3. **Risk Classification:** Flags the order as **`HIGH` risk** based on Pizza Hub's delay threshold.
4. **Idempotent Alert & Rules:** Creates **one** alert (even if retried multiple times) and triggers configured escalation rules.
5. **Smart Rider Recommendation:** Scores available riders and suggests the closest, lowest-workload, highest-rated rider.
6. **Manager Action:** With one click, the manager assigns the recommended rider and/or updates the customer ETA to the suggested value.
7. **Continuous Learning Signal:** When delivered, actual time is saved alongside predicted time to track real prediction error.

---

## 3. Solution

DeliverIQ transforms historical delivery data into **automated daily operations** — not just a standalone ML notebook:

- **Real ML ETA Engine:** Compares 4 regression models on a leak-free chronological split, exposes 80% uncertainty ranges, and explains every single prediction with **TreeSHAP**.
- **Configurable Delay Risk Engine:** Each restaurant sets its own `medium_delay_threshold` and `high_delay_threshold`.
- **Idempotent Alerting & Automation Worker:** Database unique constraint guarantees zero duplicate alerts; an async background worker checks active orders and retries failed webhooks.
- **Smart Rider Scoring:** Transparent 0–100 score combining distance, active orders, availability, rating, and vehicle condition (with manual override tracking).
- **Enterprise POS Integration (FDE):** API-key authenticated webhook (`POST /api/integrations/webhook/order`) with rate limiting, idempotent replay handling, latency tracking, and event logs.
- **Multi-Restaurant Isolation (RBAC):** JWT login separates platform admins from single-restaurant managers.
- **Operations Replay Simulator:** Replays unseen rows from the Zomato test set across 4 scenarios (clearly tagged `SIM`) for live demos.

---

## 4. Tech Stack

| Layer | Technology | Role in DeliverIQ |
|-------|------------|-------------------|
| **Backend API** | Python 3.11, FastAPI, Uvicorn, Pydantic v2 | REST APIs, validation, async worker, Swagger `/docs` |
| **Database & ORM** | SQLAlchemy 2.0, PostgreSQL / SQLite | 12 relational tables (PostgreSQL/Supabase ready, SQLite fallback) |
| **Machine Learning** | Pandas, NumPy, Scikit-learn, XGBoost, Joblib | Cleaning, shared feature engineering, training & model persistence |
| **Explainability** | XGBoost TreeSHAP (`pred_contribs=True`) | Per-order minute-level factor contributions |
| **Frontend Dashboard** | HTML5, CSS3, Vanilla JS (SPA), Chart.js | 8-view operations console with clean slate/emerald UI |
| **Security & Auth** | `PyJWT`, `bcrypt`, `X-API-Key` | RBAC login, tenant isolation & POS webhook authentication |
| **Testing** | Pytest, FastAPI `TestClient` (`httpx`) | Automated integration, leakage & idempotency tests |
| **Deployment** | Render, Docker, Docker Compose | Native Python cloud deploy + local PostgreSQL container setup |

---

## 5. Architecture Diagram

```mermaid
flowchart LR
    POS["External POS / Order System"] -->|"POST + X-API-Key"| API["FastAPI Backend"]
    MGR["Restaurant Manager"] -->|"JWT / Web Dashboard"| API

    API --> DB[("PostgreSQL / SQLite (12 Tables)")]
    API --> FE["Shared Feature Pipeline (ml/features.py)"]
    FE --> ML["Active ML Model (XGBoost / RF / DT / LR)"]

    ML --> RISK["Delay Risk Engine (Tenant SLA Rules)"]
    RISK -->|"LOW Risk"| MON["Normal Order Monitoring"]
    RISK -->|"MEDIUM / HIGH"| ALERT["Idempotent Alert Engine (Unique Key)"]

    ALERT --> WORKER["Automation Rules & Async Worker"]
    WORKER --> RIDER["Smart Rider Scorer (0-100 Score)"]
    ALERT --> UI["Operations Dashboard"]
    RIDER --> UI
    WORKER -->|"Outbound Webhook & Auto-Retry"| POS
    DB --> ANALYTICS["Analytics & Pred-vs-Actual Monitoring"]
```

---

## 6. How It Works (End-to-End Flow)

1. **Order Arrives:** A user creates an order on the dashboard or an external POS posts JSON to `/api/integrations/webhook/order` using its restaurant `X-API-Key`.
2. **Validation & Distance:** Pydantic validates fields and Haversine math computes `distance_km` from GPS coordinates.
3. **Shared Feature Engineering:** `ml/features.py` builds the exact same 26 features used during training (eliminating training/serving skew).
4. **Live ML Inference:** `MLService` (loaded once on startup) runs XGBoost to return `predicted_eta_min`, an **80% confidence interval**, and **TreeSHAP** top delay drivers.
5. **Risk & Idempotent Alerting:** Predicted delay (`predicted - promised`) is checked against that restaurant's thresholds. For `MEDIUM` or `HIGH` risk, one unique alert is created (`idempotency_key = order:{id}:risk:{risk}`).
6. **Automation & Rider Ranking:** Active rules run, failed webhooks are queued for background retry, and available riders are scored and attached to the alert.
7. **Operator Action & Order Lifecycle:** Manager moves the order through `PLACED → PREPARING → READY → PICKED_UP → DELIVERED`, assigns a rider (or overrides), or updates the customer ETA.
8. **Monitoring Feedback Loop:** When marked `DELIVERED`, the actual delivery duration is saved and `prediction_error_min` updates rider stats and live accuracy charts.

### API Request / Response Sequence

```mermaid
sequenceDiagram
    participant C as POS / Dashboard
    participant A as FastAPI Backend
    participant M as MLService (XGBoost)
    participant O as Risk & Rider Engine
    participant D as PostgreSQL / SQLite

    C->>A: POST /api/orders (or /webhook/order)
    A->>A: Validate Pydantic + X-API-Key + Rate Limit
    A->>D: Save Order (status = PLACED)
    A->>M: Run feature pipeline & predict ETA
    M-->>A: ETA + 80% interval + TreeSHAP factors
    A->>O: Check SLA thresholds & score riders
    O->>D: Save idempotent DelayAlert + WorkflowLog
    A-->>C: JSON (order, prediction, alert, recommended_rider)
```

---

## 7. Workflow & ML Pipeline Diagrams

### ML Training-to-Serving Pipeline (Zero Leakage)

```mermaid
flowchart TD
    RAW["Raw Zomato Dataset.csv (45,584 rows, 20 cols)"] --> CLN["Data Cleaning: Excel decimal times, GPS abs/deltas, city typo fix, null handling"]
    CLN --> SPL["Chronological 80/20 Split (Train: 36,467 / Test: 9,117)"]
    SPL --> ENG["Feature Engineering: Haversine km, cyclical hour, interactions, train-only smoothed baselines"]
    ENG --> TRN["Train 4 Models: Linear Regression, Decision Tree, Random Forest, XGBoost"]
    TRN --> EVL["Evaluate on 9,117 Unseen Future Rows: MAE, RMSE, R2, MAPE, Slices"]
    EVL --> SEL["Select Best Model: XGBoost (RMSE = 3.951 min)"]
    SEL --> SAV["Save Artifacts: models/*.joblib, metadata, analytics, simulator pool"]
    SAV --> SRV["FastAPI Startup Load + 1-Row Self-Check (Auto-Retrain on Drift)"]
```

### Order Lifecycle & Escalation Flow

```mermaid
flowchart LR
    P1["Order PLACED"] --> PR["ML ETA Prediction"]
    PR -->|"Delay Below Threshold"| OK["Normal Queue"]
    PR -->|"Delay Above Threshold"| AL["Idempotent Delay Alert"]
    AL --> RR["Best Rider + Suggested ETA"]
    RR --> MG["Manager Approves / Assigns / Overrides"]
    OK --> LF["PREPARING -> READY -> PICKED_UP -> DELIVERED"]
    MG --> LF
    LF --> OB["Record Actual Time & Prediction Error"]
```

---

## 8. Impact & Real Results

### Real Model Comparison (Chronological 80/20 Split — Unseen Future Days)

- **Training set:** `36,467` orders (`2022-02-11` → `2022-03-29`)
- **Test set:** `9,117` unseen future orders (`2022-03-29` → `2022-04-06`)
- **Zero leakage:** Target `Time_taken (min)` is never used as input; medians and historical city/traffic baselines are fit **only on the training split**.

| Model | MAE (min) | RMSE (min) | R² Score | MAPE | Fit Time | Size on Disk |
|-------|----------:|-----------:|---------:|-----:|---------:|-------------:|
| Linear Regression *(baseline)* | 4.788 | 6.052 | 0.5922 | 21.3% | 0.23s | 0.01 MB |
| Decision Tree Regressor | 3.357 | 4.240 | 0.7998 | 14.5% | 0.86s | 0.04 MB |
| Random Forest Regressor | 3.211 | 4.009 | 0.8210 | 13.9% | 9.72s | 10.56 MB |
| **XGBoost Regressor *(active)*** | **3.166** | **3.951** | **0.8262** | **13.7%** | **2.46s** | **1.05 MB** |

### Key Measured Improvements

- **MAE reduced by 33.9%** (`4.788` → `3.166 min`, saving **1.62 minutes** average error per order vs baseline).
- **RMSE reduced by 34.7%** (`6.052` → `3.951 min`), cutting large estimation misses during peak/storm hours.
- **R² improved by +0.2340** (`0.5922` → `0.8262`), explaining **82.6%** of delivery-time variance on future unseen dates.
- **100% dataset retention:** Cleaned all **45,584 rows** across **22 cities** and **1,320 riders** — fixing `4,068` Excel decimal `Time_Orderd` entries, `4,127` decimal `Time_Order_picked` entries, `34,087` `Metropolitian` typos, and `431`/`162` flipped negative GPS coordinates.
- **Automated Verification:** **7/7 `pytest` tests passing** (feature parsing, leakage check, TreeSHAP factors, idempotent alerts, POS webhook auth/replay, RBAC tenant isolation, simulator tagging).

---

## 9. Dashboard Modules

| View | What You Can Do |
|------|-----------------|
| **Overview** | Live KPIs, active delay alert actions, active order queue, restaurant comparison & pred-vs-actual charts |
| **Orders** | Filter orders, create order with **live ML ETA preview**, step through lifecycle, record actual delivery time |
| **Alerts & Rules** | Action idempotent alerts, configure per-restaurant automation rules, inspect workflow logs & run worker manually |
| **Riders** | Toggle availability, inspect active load & on-time rate, test smart rider scoring, audit overrides |
| **ML Engine** | Real 4-model comparison table, **live model switcher**, scatter/error/importance charts, slice accuracy & **What-If ETA Predictor** |
| **Analytics** | Full 45,584-row Zomato insights (daily volume, city, traffic, weather, hour, vehicle & festival impact) |
| **Simulator (`SIM`)** | Replay real unseen Zomato test rows under 4 stress scenarios (*Normal*, *Storm + Jam*, *Festival Surge*, *Rider Crunch*) |
| **Integrations & API** | Test live `X-API-Key` POS webhook, rotate keys, manage restaurant tenants & inspect webhook latency logs |

---

## 10. Quick Start & API Docs

### Local Setup (Windows / PowerShell)
```powershell
# 1. Optional EDA across all 45,584 rows
python3.11 scripts/eda.py

# 2. Train & evaluate all 4 models
python3.11 ml/train.py

# 3. Start DeliverIQ (or double-click start.bat)
python3.11 -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open:
- **Dashboard:** `http://localhost:8000`
- **Swagger UI:** `http://localhost:8000/docs`
- **ReDoc:** `http://localhost:8000/redoc`
- **Health Check:** `http://localhost:8000/api/health`

### Run Automated Tests
```powershell
python3.11 -m pytest -v
```

### Demo Accounts (RBAC & Multi-Restaurant Isolation)

| Role | Email | Password | Access |
|------|-------|----------|--------|
| Platform Admin | `admin@deliveriq.ai` | `admin123` | All restaurants |
| Manager | `manager@pizzahub.in` | `manager123` | Pizza Hub Mumbai only |
| Manager | `manager@spiceroute.in` | `manager123` | Spice Route Bengaluru only |

### Key Project Structure
```text
deliveriq/
├── app/
│   ├── main.py                # FastAPI entrypoint, lifespan & SPA mount
│   ├── config.py              # Env configuration (SQLite default / Postgres ready)
│   ├── database.py            # SQLAlchemy 2.0 engine & session
│   ├── models.py              # 12 ORM tables (unique idempotency constraint)
│   ├── schemas.py             # Pydantic v2 validation schemas
│   ├── auth.py                # JWT, bcrypt, RBAC & X-API-Key checks
│   ├── ml_service.py          # Inference, 80% interval, TreeSHAP & self-check
│   ├── routers/               # REST API route modules
│   └── services/              # Risk engine, rider scorer, worker, simulator, seed
├── ml/
│   ├── features.py            # Shared cleaning & feature engineering
│   └── train.py               # Chronological split & 4-model benchmark
├── models/                    # Saved pipelines, metadata, analytics & sim pool
├── static/                    # Slate/emerald HTML/CSS/JS + Chart.js dashboard
├── scripts/eda.py             # Dataset exploration script
├── tests/test_deliveriq.py    # 7 integration tests
├── Dockerfile                 # Optional container build
├── docker-compose.yml         # Local FastAPI + PostgreSQL 16 stack
├── render.yaml                # Render Blueprint config
└── start.bat                  # One-click Windows launcher
```

---

## 11. Free Cloud Deployment (Render + Postgres)

### Render (Native Python 3 — Free Tier)
1. Sign in at **[render.com](https://render.com)** and connect this GitHub repo.
2. Create a **New Web Service** from branch `main`:
   - **Runtime:** `Python 3`
   - **Build Command:** `pip install -r requirements.txt && python ml/train.py`
   - **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - **Health Check Path:** `/api/health`
3. Add environment variables: `PYTHON_VERSION=3.11.9`, `APP_ENV=production`, `WORKER_ENABLED=true`, `SECRET_KEY`, and optional `DATABASE_URL` from **Supabase** or **Neon** PostgreSQL (leave empty to use SQLite).

### Docker Compose (Local FastAPI + PostgreSQL 16)
```powershell
docker compose up --build
```

*(Note: Render uses native Python 3 by default; `Dockerfile` is included for optional container hosting on Render Docker, Railway, Fly.io, or AWS.)*

---

## 12. Known Dataset Limitations

`Zomato Dataset.csv` contains historical timestamps, coordinates, weather, traffic, rider attributes, and actual delivery times, but does **not** include:
- Live rider GPS positions or real-time queue acceptance
- Real restaurant-specific customer SLA promises
- Real customer SMS / WhatsApp delivery events

DeliverIQ handles these transparently using configurable tenant SLAs, real webhook interfaces for external POS tools, and clearly labeled `SIM` workflows.
