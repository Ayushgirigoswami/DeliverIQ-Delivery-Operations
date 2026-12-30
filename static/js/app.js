/**
 * DeliverIQ SPA Controller
 */
const State = {
  view: 'overview',
  restaurants: [],
  selectedRestaurantId: '',
  selectedScenario: 'rainy_heavy_traffic',
  mlSummary: null,
  activeOrderId: null,
  previewTimer: null,
};

const VIEW_TITLES = {
  overview: 'Operations Overview',
  orders: 'Smart Order Management',
  alerts: 'Delay Alerts & Automation',
  riders: 'Riders & Smart Assignment',
  ml: 'ML Intelligence & Monitoring',
  analytics: 'Delivery Analytics (Zomato Dataset)',
  simulator: 'Delivery Operations Simulator',
  integrations: 'Enterprise Integrations & Tenants',
};

const STATUS_FLOW = ['PLACED', 'PREPARING', 'READY', 'PICKED_UP', 'DELIVERED'];

// ---------- Utilities ----------
function esc(str) {
  return String(str ?? '').replace(/[&<>"']/g, (m) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]));
}

function fmtTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  return d.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

function riskBadge(level) {
  const l = (level || 'LOW').toUpperCase();
  const cls = l === 'HIGH' ? 'badge-high' : l === 'MEDIUM' ? 'badge-medium' : 'badge-low';
  return `<span class="badge ${cls}">${esc(l)}</span>`;
}

function statusBadge(status) {
  const s = (status || '').toUpperCase();
  let cls = 'badge-neutral';
  if (['DELIVERED', 'SUCCESS', 'ACTIONED', 'AVAILABLE', 'APPROVED', 'RETRIED'].includes(s)) cls = 'badge-low';
  else if (['HIGH', 'FAILED', 'OPEN', 'RATE_LIMITED'].includes(s)) cls = 'badge-high';
  else if (['PREPARING', 'PENDING_APPROVAL', 'BUSY', 'ACKNOWLEDGED'].includes(s)) cls = 'badge-medium';
  else if (['PLACED', 'READY', 'PICKED_UP'].includes(s)) cls = 'badge-info';
  return `<span class="badge ${cls}">${esc(s.replace(/_/g, ' '))}</span>`;
}

function toast(msg, type = 'info') {
  const box = document.getElementById('toastContainer');
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => el.remove(), 3600);
}

function qRest(prefix = '?') {
  return State.selectedRestaurantId ? `${prefix}restaurant_id=${State.selectedRestaurantId}` : '';
}

function activeRestaurant() {
  if (State.selectedRestaurantId) {
    return State.restaurants.find((r) => String(r.id) === String(State.selectedRestaurantId)) || State.restaurants[0];
  }
  return State.restaurants[0];
}

// ---------- Navigation ----------
function switchView(view) {
  State.view = view;
  document.querySelectorAll('.nav-item').forEach((b) => b.classList.toggle('active', b.dataset.view === view));
  document.querySelectorAll('.view').forEach((s) => s.classList.toggle('active', s.id === `view-${view}`));
  document.getElementById('pageTitle').textContent = VIEW_TITLES[view] || 'DeliverIQ';
  loadCurrentView();
}

async function loadCurrentView() {
  try {
    if (State.view === 'overview') await loadOverview();
    else if (State.view === 'orders') await loadOrders();
    else if (State.view === 'alerts') await loadAlertsAndRules();
    else if (State.view === 'riders') await loadRiders();
    else if (State.view === 'ml') await loadMlView();
    else if (State.view === 'analytics') await loadAnalytics();
    else if (State.view === 'simulator') await loadSimulator();
    else if (State.view === 'integrations') await loadIntegrations();
  } catch (err) {
    toast(err.message, 'error');
  }
}

// ---------- Bootstrap ----------
async function initApp() {
  bindEvents();
  updateAuthUI();
  await refreshHealth();
  await loadRestaurants();
  await switchView('overview');
  setInterval(refreshHealth, 25000);
}

async function refreshHealth() {
  try {
    const h = await API.get('/api/health');
    document.getElementById('headerModelChip').textContent = h.active_model
      ? `Active Model: ${h.active_model}`
      : 'Model: not trained';
    document.getElementById('workerStatusText').textContent = h.worker_running
      ? `Live · ${h.worker_cycles} cycle(s)`
      : 'Paused';
  } catch {
    document.getElementById('workerStatusText').textContent = 'Offline';
  }
}

async function loadRestaurants() {
  State.restaurants = await API.get('/api/restaurants');
  const sel = document.getElementById('globalRestaurantSelect');
  const coSel = document.getElementById('coRestaurant');
  const user = API.user;

  if (user && user.role !== 'admin' && user.restaurant_id) {
    State.selectedRestaurantId = String(user.restaurant_id);
    sel.innerHTML = State.restaurants.map((r) => `<option value="${r.id}">${esc(r.name)}</option>`).join('');
  } else {
    const prev = State.selectedRestaurantId;
    sel.innerHTML = `<option value="">All Restaurants</option>` +
      State.restaurants.map((r) => `<option value="${r.id}">${esc(r.name)} (${esc(r.city_code)})</option>`).join('');
    sel.value = prev || '';
  }

  coSel.innerHTML = State.restaurants.map((r) => `<option value="${r.id}">${esc(r.name)} (${esc(r.city_code)})</option>`).join('');
  if (State.selectedRestaurantId) coSel.value = State.selectedRestaurantId;
}

function updateAuthUI() {
  const user = API.user;
  const btn = document.getElementById('btnAuthModal');
  const logout = document.getElementById('btnLogout');
  if (user) {
    btn.textContent = `${user.full_name.split(' ')[0]} (${user.role})`;
    logout.style.display = 'inline-flex';
  } else {
    btn.textContent = 'Sign In';
    logout.style.display = 'none';
  }
}

// ---------- 1. Overview ----------
async function loadOverview() {
  const [ov, orders, alerts] = await Promise.all([
    API.get(`/api/analytics/overview${qRest()}`),
    API.get(`/api/orders?status=ACTIVE&limit=12${State.selectedRestaurantId ? '&restaurant_id=' + State.selectedRestaurantId : ''}`),
    API.get(`/api/alerts?status=OPEN&limit=8${State.selectedRestaurantId ? '&restaurant_id=' + State.selectedRestaurantId : ''}`),
  ]);

  const k = ov.kpis;
  document.getElementById('navActiveOrdersBadge').textContent = k.active_orders;
  document.getElementById('navOpenAlertsBadge').textContent = k.open_alerts;

  document.getElementById('overviewKpis').innerHTML = `
    <div class="kpi-card primary"><div class="kpi-label">Active Orders</div><div class="kpi-value">${k.active_orders}</div><div class="kpi-foot">${k.total_orders} total tracked</div></div>
    <div class="kpi-card danger"><div class="kpi-label">High Delay Risk</div><div class="kpi-value">${k.high_risk_orders}</div><div class="kpi-foot">${k.open_alerts} open alert(s)</div></div>
    <div class="kpi-card success"><div class="kpi-label">On-Time Rate</div><div class="kpi-value">${k.on_time_delivery_pct}%</div><div class="kpi-foot">${k.completed_orders} delivered</div></div>
    <div class="kpi-card"><div class="kpi-label">Avg Delivery Time</div><div class="kpi-value">${k.avg_delivery_time_min ?? '—'}<span style="font-size:14px">m</span></div><div class="kpi-foot">Active & completed</div></div>
    <div class="kpi-card warning"><div class="kpi-label">Avg Pred Error</div><div class="kpi-value">${k.avg_prediction_error_min ?? '—'}<span style="font-size:14px">m</span></div><div class="kpi-foot">Model test MAE: ${ov.active_model.mae ?? '—'}m</div></div>
    <div class="kpi-card"><div class="kpi-label">Rider Utilization</div><div class="kpi-value">${k.rider_utilization_pct}%</div><div class="kpi-foot">${k.online_riders}/${k.total_riders} online</div></div>
  `;

  renderAlertFeed('overviewAlertsList', alerts, true);

  const tbody = document.querySelector('#overviewOrdersTable tbody');
  tbody.innerHTML = orders.length ? orders.map((o) => `
    <tr class="clickable" data-order-id="${o.id}">
      <td><strong>${esc(o.external_order_id)}</strong> ${o.is_simulated ? '<span class="badge badge-sim">SIM</span>' : ''}<div class="row-sub">${esc(o.customer_name)} · ${o.distance_km} km</div></td>
      <td>${esc(o.restaurant_name || '—')}</td>
      <td>${esc(o.weather)} · ${esc(o.traffic)}</td>
      <td><strong>${o.predicted_eta_min ?? '—'}m</strong> / ${o.promised_eta_min}m<div class="row-sub">${o.expected_delay_min > 0 ? '+' + o.expected_delay_min + 'm delay' : 'on track'}</div></td>
      <td>${riskBadge(o.risk_level)}</td>
      <td>${statusBadge(o.status)}</td>
    </tr>
  `).join('') : `<tr><td colspan="6" class="empty-state">No active orders right now. Click <strong>+ New Order</strong> or run the Simulator!</td></tr>`;

  // Restaurant comparison chart
  const rp = ov.restaurant_comparison || [];
  Charts.render('chartRestComparison', {
    type: 'bar',
    data: {
      labels: rp.map((r) => r.name.replace(/ Mumbai| Bengaluru| Pune/g, '')),
      datasets: [
        { label: 'Avg Delivery (min)', data: rp.map((r) => r.avg_delivery_min), backgroundColor: '#047857', borderRadius: 4 },
        { label: 'High-Risk Orders', data: rp.map((r) => r.high_risk_orders), backgroundColor: '#94A3B8', borderRadius: 4 },
      ],
    },
    options: Charts.baseOpts({ scales: { y: { beginAtZero: true } } }),
  });

  // Live Pred vs Actual chart
  const lp = ov.live_pred_vs_actual || [];
  Charts.render('chartLivePredActual', {
    type: 'line',
    data: {
      labels: lp.map((x) => x.external_order_id.slice(-6)),
      datasets: [
        { label: 'Predicted (min)', data: lp.map((x) => x.predicted), borderColor: '#047857', backgroundColor: 'rgba(4,120,87,0.06)', tension: 0.25, borderWidth: 2, pointRadius: 2 },
        { label: 'Actual (min)', data: lp.map((x) => x.actual), borderColor: '#64748B', backgroundColor: 'rgba(100,116,139,0.06)', tension: 0.25, borderWidth: 1.5, borderDash: [4, 3], pointRadius: 2 },
      ],
    },
    options: Charts.baseOpts({ scales: { y: { beginAtZero: false } } }),
  });
}

function renderAlertFeed(containerId, alerts, compact = false) {
  const el = document.getElementById(containerId);
  if (!alerts.length) {
    el.innerHTML = `<div class="empty-state">All clear! No matching delay alerts.</div>`;
    return;
  }
  el.innerHTML = alerts.map((a) => `
    <div class="alert-item ${esc(a.risk_level)} ${esc(a.status)}">
      <div class="alert-top">
        <div class="alert-title">${esc(a.title)} ${a.is_simulated ? '<span class="badge badge-sim">SIM</span>' : ''}</div>
        <div>${riskBadge(a.risk_level)} ${statusBadge(a.status)}</div>
      </div>
      <div class="alert-msg">${esc(a.message)}</div>
      ${a.reason_summary ? `<div class="row-sub">Reason: ${esc(a.reason_summary)}</div>` : ''}
      ${a.action_taken ? `<div class="row-sub" style="color:#059669"><strong>Action:</strong> ${esc(a.action_taken)} (${esc(a.actioned_by || 'staff')})</div>` : ''}
      <div class="alert-actions">
        ${a.status === 'OPEN' ? `
          ${a.recommended_rider_id ? `<button class="btn btn-sm btn-success" data-alert-action="${a.id}|ACTIONED|true|false">Assign ${esc(a.recommended_rider_name || 'Rider')}</button>` : ''}
          ${a.suggested_eta_min ? `<button class="btn btn-sm btn-outline" data-alert-action="${a.id}|ACTIONED|false|true">Update ETA → ${a.suggested_eta_min}m</button>` : ''}
          <button class="btn btn-sm btn-outline" data-alert-action="${a.id}|ACKNOWLEDGED|false|false">Acknowledge</button>
          <button class="btn btn-sm btn-ghost" data-alert-action="${a.id}|DISMISSED|false|false">Dismiss</button>
        ` : ''}
        <button class="btn btn-sm btn-ghost" data-order-id="${a.order_id}">Inspect Order →</button>
      </div>
    </div>
  `).join('');
}

// ---------- 2. Orders ----------
async function loadOrders() {
  const params = new URLSearchParams();
  if (State.selectedRestaurantId) params.set('restaurant_id', State.selectedRestaurantId);
  const st = document.getElementById('ordersStatusFilter').value;
  const rk = document.getElementById('ordersRiskFilter').value;
  const sim = document.getElementById('ordersShowSimulated').checked;
  if (st) params.set('status', st);
  if (rk) params.set('risk_level', rk);
  params.set('include_simulated', String(sim));

  const orders = await API.get(`/api/orders?${params.toString()}`);
  const tbody = document.querySelector('#ordersTable tbody');
  tbody.innerHTML = orders.length ? orders.map((o) => `
    <tr class="clickable" data-order-id="${o.id}">
      <td><strong>${esc(o.external_order_id)}</strong><div class="row-sub">${o.is_simulated ? '<span class="badge badge-sim">SIM</span> ' : ''}${esc(o.source)}</div></td>
      <td>${esc(o.customer_name)}<div class="row-sub">${esc(o.restaurant_name || '')}</div></td>
      <td>${o.distance_km} km</td>
      <td>${esc(o.weather)} · ${esc(o.traffic)}${o.festival ? ' · Festival' : ''}</td>
      <td><strong>${o.predicted_eta_min ?? '—'}m</strong><div class="row-sub">[${o.confidence_low_min ?? '?'}–${o.confidence_high_min ?? '?'}]</div></td>
      <td>${o.promised_eta_min}m</td>
      <td>${o.actual_eta_min !== null ? `<strong>${o.actual_eta_min}m</strong><div class="row-sub">err ${o.prediction_error_min > 0 ? '+' : ''}${o.prediction_error_min}m</div>` : '—'}</td>
      <td>${riskBadge(o.risk_level)}</td>
      <td>${esc(o.assigned_rider_name || 'Unassigned')}</td>
      <td>${statusBadge(o.status)}</td>
    </tr>
  `).join('') : `<tr><td colspan="10" class="empty-state">No orders match current filters.</td></tr>`;
}

// ---------- Order Detail Drawer ----------
async function openOrderDrawer(orderId) {
  State.activeOrderId = orderId;
  const data = await API.get(`/api/orders/${orderId}`);
  const o = data.order;
  const pred = data.latest_prediction;
  const recs = data.recommended_riders || [];
  const logs = data.workflow_logs || [];

  document.getElementById('drawerOrderTitle').innerHTML = `${esc(o.external_order_id)} ${o.is_simulated ? '<span class="badge badge-sim">SIM</span>' : ''} ${riskBadge(o.risk_level)}`;
  document.getElementById('drawerOrderSub').textContent = `${o.restaurant_name || ''} · ${o.customer_name} · ${o.distance_km} km · ${o.weather} / ${o.traffic}`;

  const curIdx = STATUS_FLOW.indexOf(o.status);
  const stepperHtml = STATUS_FLOW.map((s, i) => `
    <button class="step-btn ${i < curIdx ? 'done' : i === curIdx ? 'active' : ''}" data-step-status="${s}">${s.replace('_', ' ')}</button>
  `).join('');

  const maxImp = pred && pred.top_factors?.length ? Math.max(...pred.top_factors.map((f) => Math.abs(f.impact_min)), 1) : 1;
  const factorsHtml = pred && pred.top_factors?.length ? pred.top_factors.map((f) => {
    const pct = Math.min(100, (Math.abs(f.impact_min) / maxImp) * 100);
    const cls = f.impact_min >= 0 ? 'pos' : 'neg';
    return `
      <div class="factor-bar-row">
        <div><strong>${esc(f.label)}</strong><div class="row-sub">${esc(f.value)}</div></div>
        <div class="factor-track"><div class="factor-fill ${cls}" style="width:${pct}%"></div></div>
        <div style="text-align:right;font-weight:700;color:${f.impact_min >= 0 ? '#dc2626' : '#059669'}">${f.impact_min >= 0 ? '+' : ''}${f.impact_min}m</div>
      </div>
    `;
  }).join('') : '<div class="row-sub">No local explanation factors stored.</div>';

  const recsHtml = recs.length ? recs.map((r) => `
    <div class="rec-card ${r.is_best ? 'best' : ''}">
      <div class="rule-top">
        <div><strong>${esc(r.name)}</strong> (${esc(r.code)}) ${r.is_best ? '<span class="badge badge-low">RECOMMENDED</span>' : ''}</div>
        <span class="score-pill">${r.score}</span>
      </div>
      <div class="row-sub">${esc(r.reason)} · ${esc(r.vehicle_type)}</div>
      <div style="margin-top:4px">
        <button class="btn btn-sm ${r.rider_id === o.assigned_rider_id ? 'btn-outline' : 'btn-primary'}" data-assign-rider="${o.id}|${r.rider_id}">
          ${r.rider_id === o.assigned_rider_id ? '✓ Assigned' : 'Assign Rider'}
        </button>
      </div>
    </div>
  `).join('') : '<div class="row-sub">No available riders for this restaurant.</div>';

  document.getElementById('drawerOrderBody').innerHTML = `
    <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:10px;background:#f8fafc;padding:12px;border-radius:9px;border:1px solid #e2e8f0">
      <div><div class="kpi-label">Predicted ETA</div><div style="font-size:22px;font-weight:800">${o.predicted_eta_min ?? '—'}m</div><div class="row-sub">80%: ${o.confidence_low_min}–${o.confidence_high_min}m</div></div>
      <div><div class="kpi-label">Promised SLA</div><div style="font-size:22px;font-weight:800">${o.promised_eta_min}m</div><div class="row-sub">Delay: ${o.expected_delay_min > 0 ? '+' + o.expected_delay_min : o.expected_delay_min}m</div></div>
      <div><div class="kpi-label">Actual ETA</div><div style="font-size:22px;font-weight:800">${o.actual_eta_min !== null ? o.actual_eta_min + 'm' : '—'}</div><div class="row-sub">${o.prediction_error_min !== null ? 'Error: ' + o.prediction_error_min + 'm' : 'Pending delivery'}</div></div>
    </div>

    ${o.delay_reason ? `<div class="info-banner" style="margin-top:12px">${esc(o.delay_reason)}</div>` : ''}

    <div class="section-sub">Order Lifecycle</div>
    <div class="stepper">${stepperHtml}</div>

    <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px">
      <button class="btn btn-sm btn-outline" id="btnDrawerRepredict">↻ Re-run ML Prediction (Idempotent)</button>
      ${o.status !== 'DELIVERED' ? `
        <form id="recordActualForm" style="display:flex;gap:6px;align-items:center">
          <input type="number" step="0.5" min="5" max="120" id="actualEtaInput" value="${Math.round(o.predicted_eta_min || 30)}" style="width:82px" />
          <button type="submit" class="btn btn-sm btn-success">Mark Delivered (Actual min)</button>
        </form>
      ` : ''}
    </div>

    <div class="section-sub">Why This Prediction? (Local Feature Impact)</div>
    <div>${factorsHtml}</div>

    <div class="section-sub">Smart Rider Recommendations</div>
    <div class="rec-list">${recsHtml}</div>

    <div class="section-sub">Workflow Audit Timeline</div>
    <div class="rules-list">
      ${logs.length ? logs.map((l) => `
        <div class="rule-card">
          <div class="rule-top"><strong>${esc(l.event_type)}</strong> ${statusBadge(l.status)}</div>
          <div class="row-sub">${esc(l.summary)} · ${fmtTime(l.created_at)}</div>
        </div>
      `).join('') : '<div class="row-sub">No workflow events logged yet.</div>'}
    </div>
  `;

  document.getElementById('orderDrawerOverlay').classList.add('open');

  document.querySelectorAll('[data-step-status]').forEach((btn) => {
    btn.onclick = async () => {
      await API.patch(`/api/orders/${o.id}`, { status: btn.dataset.stepStatus });
      toast(`Order ${o.external_order_id} moved to ${btn.dataset.stepStatus}`, 'success');
      await openOrderDrawer(o.id);
      loadCurrentView();
    };
  });

  document.getElementById('btnDrawerRepredict').onclick = async () => {
    await API.post(`/api/orders/${o.id}/predict`);
    toast('Re-ran ML prediction safely (idempotent alert check passed)', 'success');
    await openOrderDrawer(o.id);
    loadCurrentView();
  };

  const actForm = document.getElementById('recordActualForm');
  if (actForm) {
    actForm.onsubmit = async (e) => {
      e.preventDefault();
      const val = parseFloat(document.getElementById('actualEtaInput').value);
      await API.patch(`/api/orders/${o.id}`, { status: 'DELIVERED', actual_eta_min: val });
      toast(`Recorded actual delivery (${val} min) & updated model monitoring!`, 'success');
      await openOrderDrawer(o.id);
      loadCurrentView();
    };
  }
}

// ---------- 3. Alerts & Automation ----------
async function loadAlertsAndRules() {
  const st = document.getElementById('alertStatusFilter').value;
  const params = new URLSearchParams();
  if (State.selectedRestaurantId) params.set('restaurant_id', State.selectedRestaurantId);
  if (st) params.set('status', st);

  const [alerts, rules, logs] = await Promise.all([
    API.get(`/api/alerts?${params.toString()}`),
    API.get(`/api/automation/rules${qRest()}`),
    API.get(`/api/automation/logs${qRest()}`),
  ]);

  renderAlertFeed('alertsInboxList', alerts, false);
  const openCount = alerts.filter((a) => a.status === 'OPEN').length;
  if (!st) document.getElementById('navOpenAlertsBadge').textContent = openCount;

  document.getElementById('rulesList').innerHTML = rules.length ? rules.map((r) => `
    <div class="rule-card">
      <div class="rule-top">
        <strong>${esc(r.name)}</strong>
        <label class="toggle-inline"><input type="checkbox" ${r.is_active ? 'checked' : ''} data-toggle-rule="${r.id}" /><span>${r.is_active ? 'Active' : 'Off'}</span></label>
      </div>
      <div class="row-sub">Trigger: delay ≥ <strong>${r.trigger_delay_min}m</strong> · Risk: <strong>${esc(r.risk_level)}</strong>${r.traffic_filter ? ` · Traffic=${esc(r.traffic_filter)}` : ''} · Approval: ${r.require_approval ? 'Required' : 'Auto'}</div>
      <div class="row-sub">Actions: ${(r.actions_json || []).map((a) => `<code>${esc(a)}</code>`).join(' ')} · Triggered <strong>${r.executions_count}×</strong></div>
    </div>
  `).join('') : '<div class="empty-state">No automation rules configured.</div>';

  document.querySelector('#workflowLogsTable tbody').innerHTML = logs.length ? logs.map((l) => `
    <tr>
      <td>${fmtTime(l.created_at)}</td>
      <td><code>${esc(l.event_type)}</code></td>
      <td>${esc(l.summary)} ${l.is_simulated ? '<span class="badge badge-sim">SIM</span>' : ''}</td>
      <td>${statusBadge(l.status)}</td>
      <td>${l.retry_count}</td>
      <td>${l.status === 'FAILED' ? `<button class="btn btn-sm btn-outline" data-retry-log="${l.id}">Retry</button>` : '—'}</td>
    </tr>
  `).join('') : `<tr><td colspan="6" class="empty-state">No workflow logs yet.</td></tr>`;
}

// ---------- 4. Riders ----------
async function loadRiders() {
  const rest = activeRestaurant();
  const traffic = document.getElementById('recTrafficSelect').value;
  const [riders, recs, history] = await Promise.all([
    API.get(`/api/riders${qRest()}`),
    rest ? API.get(`/api/riders/recommendations?restaurant_id=${rest.id}&traffic=${traffic}`) : Promise.resolve([]),
    API.get(`/api/riders/assignments/history${qRest()}`),
  ]);

  document.querySelector('#ridersTable tbody').innerHTML = riders.map((r) => `
    <tr>
      <td><strong>${esc(r.name)}</strong><div class="row-sub">${esc(r.code)} · ${esc(r.phone || '')}</div></td>
      <td>${esc(r.vehicle_type)}<div class="row-sub">Cond ${r.vehicle_condition}/2</div></td>
      <td>${r.rating.toFixed(1)}</td>
      <td><strong>${r.active_orders_count}</strong> active</td>
      <td>${r.total_completed}</td>
      <td>${r.avg_delivery_min}m · ${r.on_time_rate}%</td>
      <td>
        <select data-rider-status="${r.id}">
          ${['AVAILABLE', 'BUSY', 'OFFLINE'].map((s) => `<option ${r.status === s ? 'selected' : ''}>${s}</option>`).join('')}
        </select>
      </td>
    </tr>
  `).join('');

  document.getElementById('riderRecList').innerHTML = recs.length ? recs.map((r) => `
    <div class="rec-card ${r.is_best ? 'best' : ''}">
      <div class="rule-top">
        <div><strong>${esc(r.name)}</strong> (${esc(r.code)}) ${r.is_best ? '<span class="badge badge-low">TOP PICK</span>' : ''}</div>
        <span class="score-pill">${r.score}</span>
      </div>
      <div class="row-sub">${esc(r.reason)}</div>
    </div>
  `).join('') : '<div class="empty-state">No online riders available.</div>';

  document.querySelector('#assignmentHistoryTable tbody').innerHTML = history.length ? history.map((h) => `
    <tr>
      <td>${fmtTime(h.assigned_at)}</td>
      <td><strong>${esc(h.external_order_id || '#' + h.order_id)}</strong></td>
      <td>${esc(h.rider_name)} (${esc(h.rider_code)})</td>
      <td>${h.distance_to_restaurant_km} km</td>
      <td><strong>${h.score}</strong></td>
      <td>${h.is_override ? '<span class="badge badge-medium">OVERRIDE</span>' : '<span class="badge badge-low">RECOMMENDED</span>'}</td>
      <td>${esc(h.assigned_by)}<div class="row-sub">${esc(h.reason || '')}</div></td>
    </tr>
  `).join('') : `<tr><td colspan="7" class="empty-state">No rider assignments logged yet.</td></tr>`;
}

// ---------- 5. ML Engine ----------
async function loadMlView() {
  const data = await API.get('/api/models');
  State.mlSummary = data;

  document.getElementById('mlLeakageBanner').innerHTML = `
    <strong>${esc(data.split_strategy)}</strong> — Dataset: <code>${esc(data.dataset_file)}</code>
    (${data.clean_rows.toLocaleString()} clean rows from ${data.raw_rows.toLocaleString()} raw).
    ${esc(data.leakage_note)}
  `;

  document.querySelector('#modelComparisonTable tbody').innerHTML = data.models.map((m) => `
    <tr>
      <td><strong>${esc(m.model_name)}</strong><div class="row-sub"><code>${esc(m.model_version)}</code></div></td>
      <td><strong>${m.mae}</strong></td>
      <td><strong>${m.rmse}</strong></td>
      <td><strong>${m.r2}</strong></td>
      <td>${m.mape}%</td>
      <td>${m.train_rows.toLocaleString()} / ${m.test_rows.toLocaleString()}</td>
      <td>${m.training_time_sec}s</td>
      <td>${m.is_active ? '<span class="badge badge-low">ACTIVE</span>' : `<button class="btn btn-sm btn-outline" data-activate-model="${esc(m.model_version)}">Activate</button>`}</td>
    </tr>
  `).join('');

  const active = data.models.find((m) => m.is_active) || data.models[0];
  if (!active) return;

  // Scatter plot: Predicted vs Actual
  const pts = (active.pred_vs_actual_sample || []).map((p) => ({ x: p.actual, y: p.predicted }));
  Charts.render('chartMlScatter', {
    type: 'scatter',
    data: {
      datasets: [
        { label: 'Predictions', data: pts, backgroundColor: 'rgba(4,120,87,0.45)', pointRadius: 3 },
        { label: 'Ideal (y=x)', type: 'line', data: [{ x: 10, y: 10 }, { x: 55, y: 55 }], borderColor: '#64748B', borderDash: [4, 4], borderWidth: 1.5, pointRadius: 0 },
      ],
    },
    options: Charts.baseOpts({
      scales: {
        x: { title: { display: true, text: 'Actual Time (min)' } },
        y: { title: { display: true, text: 'Predicted Time (min)' } },
      },
    }),
  });

  // Error Histogram
  const eh = active.error_histogram || [];
  Charts.render('chartMlErrorHist', {
    type: 'bar',
    data: {
      labels: eh.map((b) => b.bucket),
      datasets: [{ label: 'Test Orders', data: eh.map((b) => b.count), backgroundColor: '#64748B', borderRadius: 3 }],
    },
    options: Charts.baseOpts({ plugins: { legend: { display: false } } }),
  });

  // Feature Importance
  const fi = (active.feature_importance || []).slice(0, 10);
  Charts.render('chartMlImportance', {
    type: 'bar',
    data: {
      labels: fi.map((f) => f.label),
      datasets: [{ label: 'Relative Importance', data: fi.map((f) => +(f.importance * 100).toFixed(1)), backgroundColor: '#047857', borderRadius: 3 }],
    },
    options: Charts.baseOpts({ indexAxis: 'y', plugins: { legend: { display: false } } }),
  });

  // Slice tables
  const slices = active.slice_metrics || {};
  document.getElementById('mlSlicesContainer').innerHTML = Object.entries(slices).map(([k, rows]) => `
    <div class="slice-table-card">
      <h3>By ${esc(k.replace('_', ' '))}</h3>
      <table class="data-table">
        <thead><tr><th>Segment</th><th>N</th><th>MAE</th><th>RMSE</th></tr></thead>
        <tbody>${rows.map((r) => `<tr><td>${esc(r.segment)}</td><td>${r.count}</td><td>${r.mae}m</td><td>${r.rmse}m</td></tr>`).join('')}</tbody>
      </table>
    </div>
  `).join('');
}

async function runWhatIfPrediction(e) {
  e.preventDefault();
  const rest = activeRestaurant() || { latitude: 19.12, longitude: 72.86, city_code: 'MUM', city_type: 'Metropolitan' };
  const distKm = parseFloat(document.getElementById('wiDistance').value);
  const deltaDeg = distKm / 145.0;
  const payload = {
    restaurant_id: rest.id,
    restaurant_lat: rest.latitude,
    restaurant_lon: rest.longitude,
    customer_lat: +(rest.latitude + deltaDeg).toFixed(5),
    customer_lon: +(rest.longitude + deltaDeg).toFixed(5),
    weather: document.getElementById('wiWeather').value,
    traffic: document.getElementById('wiTraffic').value,
    promised_eta_min: parseInt(document.getElementById('wiPromised').value, 10),
    prep_time_min: parseInt(document.getElementById('wiPrep').value, 10),
    multiple_deliveries: parseInt(document.getElementById('wiMulti').value, 10),
    rider_rating: parseFloat(document.getElementById('wiRating').value),
    vehicle_type: document.getElementById('wiVehicle').value,
    order_hour: parseInt(document.getElementById('wiHour').value, 10),
    festival: document.getElementById('wiFestival').value === 'true',
  };
  const res = await API.post('/api/models/predict', payload);
  const maxImp = Math.max(...(res.top_factors || []).map((f) => Math.abs(f.impact_min)), 1);

  document.getElementById('whatIfResult').innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px">
      <div>
        <div class="kpi-label">Predicted Delivery Time (${esc(res.model_name)})</div>
        <div class="big-eta">${res.predicted_eta_min}<span style="font-size:18px;font-weight:600;color:#64748b"> min</span></div>
        <div class="row-sub">80% Confidence Interval: <strong>${res.confidence_low_min} – ${res.confidence_high_min} min</strong> · Dist: ${res.distance_km} km</div>
      </div>
      <div style="text-align:right">
        ${riskBadge(res.risk_level)}
        <div style="margin-top:6px;font-weight:700;font-size:14px;color:${res.expected_delay_min > 0 ? '#dc2626' : '#059669'}">
          ${res.expected_delay_min > 0 ? '+' + res.expected_delay_min : res.expected_delay_min} min vs ${res.promised_eta_min}m SLA
        </div>
      </div>
    </div>
    <div class="info-banner" style="margin:12px 0">${esc(res.delay_reason)}</div>
    <div class="section-sub" style="margin-top:8px">Top Feature Contributions (TreeSHAP / Local)</div>
    ${(res.top_factors || []).map((f) => {
      const pct = Math.min(100, (Math.abs(f.impact_min) / maxImp) * 100);
      return `
        <div class="factor-bar-row">
          <div><strong>${esc(f.label)}</strong><div class="row-sub">${esc(f.value)}</div></div>
          <div class="factor-track"><div class="factor-fill ${f.impact_min >= 0 ? 'pos' : 'neg'}" style="width:${pct}%"></div></div>
          <div style="text-align:right;font-weight:700;color:${f.impact_min >= 0 ? '#dc2626' : '#059669'}">${f.impact_min >= 0 ? '+' : ''}${f.impact_min}m</div>
        </div>
      `;
    }).join('')}
  `;
}

// ---------- 6. Analytics ----------
async function loadAnalytics() {
  const ds = await API.get('/api/analytics/dataset');
  if (!ds.total_clean_rows) return;

  document.getElementById('datasetKpis').innerHTML = `
    <div class="kpi-card primary"><div class="kpi-label">Cleaned Historical Orders</div><div class="kpi-value">${ds.total_clean_rows.toLocaleString()}</div><div class="kpi-foot">${esc(ds.date_min)} → ${esc(ds.date_max)}</div></div>
    <div class="kpi-card"><div class="kpi-label">Avg Delivery Time</div><div class="kpi-value">${ds.avg_delivery_time_min}m</div><div class="kpi-foot">Median ${ds.median_delivery_time_min}m · P90 ${ds.p90_delivery_time_min}m</div></div>
    <div class="kpi-card"><div class="kpi-label">Avg Distance</div><div class="kpi-value">${ds.avg_distance_km} km</div><div class="kpi-foot">Haversine GPS distance</div></div>
    <div class="kpi-card"><div class="kpi-label">Cities Covered</div><div class="kpi-value">${ds.unique_cities}</div><div class="kpi-foot">${ds.unique_riders.toLocaleString()} unique riders</div></div>
  `;

  Charts.render('chartDailyVolume', {
    type: 'bar',
    data: {
      labels: ds.daily_volume.map((d) => d.date.slice(5)),
      datasets: [
        { label: 'Orders', data: ds.daily_volume.map((d) => d.orders), backgroundColor: '#CBD5E1', yAxisID: 'y', borderRadius: 2 },
        { label: 'Avg Time (m)', type: 'line', data: ds.daily_volume.map((d) => d.avg_time_min), borderColor: '#047857', borderWidth: 2, tension: 0.25, yAxisID: 'y1', pointRadius: 1.5 },
      ],
    },
    options: Charts.baseOpts({ scales: { y: { position: 'left' }, y1: { position: 'right', grid: { drawOnChartArea: false } } } }),
  });

  Charts.render('chartByCity', {
    type: 'bar',
    data: {
      labels: ds.by_city.map((c) => c.city),
      datasets: [{ label: 'Avg Delivery (min)', data: ds.by_city.map((c) => c.avg_time_min), backgroundColor: '#64748B', borderRadius: 3 }],
    },
    options: Charts.baseOpts({ plugins: { legend: { display: false } } }),
  });

  Charts.render('chartByTraffic', {
    type: 'bar',
    data: {
      labels: ds.by_traffic.map((t) => t.traffic),
      datasets: [
        { label: 'Avg Time (min)', data: ds.by_traffic.map((t) => t.avg_time_min), backgroundColor: '#94A3B8', borderRadius: 3 },
        { label: 'Late >35m (%)', data: ds.by_traffic.map((t) => t.late_rate_pct), backgroundColor: '#B91C1C', borderRadius: 3 },
      ],
    },
    options: Charts.baseOpts(),
  });

  Charts.render('chartByWeather', {
    type: 'bar',
    data: {
      labels: ds.by_weather.map((w) => w.weather),
      datasets: [{ label: 'Avg Delivery (min)', data: ds.by_weather.map((w) => w.avg_time_min), backgroundColor: '#475569', borderRadius: 3 }],
    },
    options: Charts.baseOpts({ indexAxis: 'y', plugins: { legend: { display: false } } }),
  });

  Charts.render('chartByHour', {
    type: 'line',
    data: {
      labels: ds.by_hour.map((h) => `${String(h.hour).padStart(2, '0')}:00`),
      datasets: [
        { label: 'Orders', data: ds.by_hour.map((h) => h.orders), borderColor: '#94A3B8', borderWidth: 1.8, yAxisID: 'y', tension: 0.25, pointRadius: 1.5 },
        { label: 'Avg Time (m)', data: ds.by_hour.map((h) => h.avg_time_min), borderColor: '#047857', borderWidth: 2, yAxisID: 'y1', tension: 0.25, pointRadius: 1.5 },
      ],
    },
    options: Charts.baseOpts({ scales: { y: { position: 'left' }, y1: { position: 'right', grid: { drawOnChartArea: false } } } }),
  });

  const vehLabels = [...ds.by_vehicle.map((v) => v.vehicle), ...ds.by_festival.map((f) => `Festival: ${f.festival}`)];
  const vehVals = [...ds.by_vehicle.map((v) => v.avg_time_min), ...ds.by_festival.map((f) => f.avg_time_min)];
  Charts.render('chartByVehicle', {
    type: 'bar',
    data: {
      labels: vehLabels,
      datasets: [{ label: 'Avg Time (min)', data: vehVals, backgroundColor: vehLabels.map((l) => l === 'Festival: Yes' ? '#B91C1C' : '#047857'), borderRadius: 3 }],
    },
    options: Charts.baseOpts({ plugins: { legend: { display: false } } }),
  });
}

// ---------- 7. Simulator ----------
async function loadSimulator() {
  const scenarios = await API.get('/api/simulator/scenarios');
  document.getElementById('scenarioCards').innerHTML = scenarios.map((s) => `
    <div class="scenario-card ${s.key === State.selectedScenario ? 'active' : ''}" data-scenario="${esc(s.key)}">
      <h3>${esc(s.label)}</h3>
      <p>${esc(s.description)}</p>
      <div class="row-sub" style="margin-top:6px">SLA: ${s.promised_eta_default}m</div>
    </div>
  `).join('');
  document.querySelectorAll('.scenario-card').forEach((card) => {
    card.onclick = () => {
      State.selectedScenario = card.dataset.scenario;
      document.querySelectorAll('.scenario-card').forEach((c) => c.classList.toggle('active', c === card));
    };
  });
}

async function runSimulation() {
  const rest = activeRestaurant();
  if (!rest) return;
  const count = parseInt(document.getElementById('simOrderCount').value, 10) || 6;
  const autoApprove = document.getElementById('simAutoApprove').checked;
  const btn = document.getElementById('btnRunSimulation');
  btn.disabled = true;
  btn.textContent = 'Running replay…';
  try {
    const res = await API.post('/api/simulator/run', {
      restaurant_id: rest.id,
      scenario: State.selectedScenario,
      order_count: count,
      auto_approve_recommendations: autoApprove,
    });
    document.getElementById('simResultsContainer').style.display = 'flex';
    document.getElementById('simResultsContainer').style.flexDirection = 'column';
    document.getElementById('simResultsContainer').style.gap = '16px';
    document.getElementById('simDisclaimer').textContent = res.disclaimer;

    const s = res.summary;
    document.getElementById('simSummaryKpis').innerHTML = `
      <div class="kpi-card primary"><div class="kpi-label">Replayed Orders</div><div class="kpi-value">${s.total_orders}</div><div class="kpi-foot">${esc(res.scenario_label)}</div></div>
      <div class="kpi-card danger"><div class="kpi-label">High-Risk Detected</div><div class="kpi-value">${s.high_risk}</div><div class="kpi-foot">${s.medium_risk} medium · ${s.low_risk} low</div></div>
      <div class="kpi-card warning"><div class="kpi-label">Alerts Triggered</div><div class="kpi-value">${s.alerts_triggered}</div><div class="kpi-foot">Idempotent workflows</div></div>
      <div class="kpi-card"><div class="kpi-label">Avg Predicted ETA</div><div class="kpi-value">${s.avg_predicted_eta_min}m</div><div class="kpi-foot">${s.baseline_mae_min ? 'Replay MAE: ' + s.baseline_mae_min + 'm' : 'Stress-test scenario'}</div></div>
    `;

    document.querySelector('#simEventsTable tbody').innerHTML = res.events.map((e) => `
      <tr class="clickable" data-order-id="${e.order_id}">
        <td>${e.step}</td>
        <td><strong>${esc(e.external_order_id)}</strong> <span class="badge badge-sim">SIM</span><div class="row-sub">Zomato #${esc(e.zomato_source_id)} · ${e.distance_km}km</div></td>
        <td>${esc(e.weather)} · ${esc(e.traffic)}${e.festival ? ' · Fest' : ''}<div class="row-sub">+${e.multiple_deliveries} batch</div></td>
        <td><strong>${e.predicted_eta_min}m</strong><div class="row-sub">[${e.confidence_low_min}–${e.confidence_high_min}]</div></td>
        <td>${e.promised_eta_min}m</td>
        <td>${e.historical_actual_min}m</td>
        <td>${riskBadge(e.risk_level)}</td>
        <td>${e.recommended_rider ? `${esc(e.recommended_rider.name)} (${e.recommended_rider.distance_to_restaurant_km}km)` : '—'}</td>
        <td>${statusBadge(e.action_status)}</td>
      </tr>
    `).join('');
    toast(`Simulated ${s.total_orders} real test orders (${s.alerts_triggered} alerts triggered)!`, 'success');
  } finally {
    btn.disabled = false;
    btn.textContent = 'Run Replay Simulation';
  }
}

// ---------- 8. Integrations & Multi-Restaurant ----------
async function loadIntegrations() {
  const rest = activeRestaurant();
  const [intgs, events] = await Promise.all([
    API.get(`/api/integrations${qRest()}`),
    API.get(`/api/integrations/events${qRest()}`),
  ]);

  if (rest) {
    document.getElementById('selectedApiKeyBox').innerHTML = `
      <span>X-API-Key (${esc(rest.name)}): <strong>${esc(rest.api_key)}</strong></span>
      <button class="btn btn-sm btn-outline" id="btnRotateKey">Rotate</button>
    `;
    document.getElementById('btnRotateKey').onclick = async () => {
      await API.post(`/api/restaurants/${rest.id}/rotate-key`);
      toast('API key rotated!', 'success');
      await loadRestaurants();
      await loadIntegrations();
    };
    const samplePayload = {
      customer_name: 'External POS Guest',
      customer_address: 'Bandra West, Mumbai',
      customer_lat: +(rest.latitude + 0.055).toFixed(4),
      customer_lon: +(rest.longitude + 0.048).toFixed(4),
      order_type: 'Meal',
      weather: 'Stormy',
      traffic: 'Jam',
      festival: false,
      multiple_deliveries: 1,
      promised_eta_min: rest.promised_eta_default,
      auto_assign_rider: false,
    };
    document.getElementById('webhookPayloadInput').value = JSON.stringify(samplePayload, null, 2);
  }

  document.getElementById('restaurantsManageList').innerHTML = State.restaurants.map((r) => `
    <div class="rule-card">
      <div class="rule-top">
        <strong>${esc(r.name)} (${esc(r.city_code)})</strong>
        <span class="badge badge-info">${esc(r.cuisine)}</span>
      </div>
      <div class="row-sub">Default SLA: <strong>${r.promised_eta_default}m</strong> · Medium ≥ +${r.medium_delay_threshold}m · High ≥ +${r.high_delay_threshold}m · Prep: ${r.default_prep_time_min}m</div>
      <div class="row-sub">API Key: <code>${esc(r.api_key.slice(0, 14))}••••</code></div>
    </div>
  `).join('');

  document.querySelector('#integrationsTable tbody').innerHTML = intgs.map((i) => `
    <tr>
      <td><strong>${esc(i.name)}</strong></td>
      <td><span class="badge badge-info">${esc(i.integration_type)}</span></td>
      <td><code>${esc(i.endpoint_url || '—')}</code></td>
      <td>${i.total_calls} / ${i.failed_calls}</td>
      <td>${statusBadge(i.last_status || 'READY')}</td>
      <td><button class="btn btn-sm btn-outline" data-test-intg="${i.id}">Ping</button></td>
    </tr>
  `).join('');

  document.querySelector('#webhookEventsTable tbody').innerHTML = events.length ? events.map((e) => `
    <tr>
      <td><span class="badge ${e.direction === 'INBOUND' ? 'badge-info' : 'badge-neutral'}">${esc(e.direction)}</span></td>
      <td><code>${esc(e.event_type)}</code></td>
      <td>${e.response_code ?? '—'}</td>
      <td>${e.latency_ms ?? '—'}ms</td>
      <td>${statusBadge(e.status)}</td>
    </tr>
  `).join('') : `<tr><td colspan="5" class="empty-state">Send a test webhook above to see live events.</td></tr>`;
}

// ---------- Create Order Live Preview ----------
async function refreshCreateOrderPreview() {
  const restId = parseInt(document.getElementById('coRestaurant').value, 10);
  const rest = State.restaurants.find((r) => r.id === restId);
  if (!rest) return;
  const offset = parseFloat(document.getElementById('coDistancePreset').value);
  try {
    const res = await API.post('/api/models/predict', {
      restaurant_id: rest.id,
      customer_lat: +(rest.latitude + offset).toFixed(5),
      customer_lon: +(rest.longitude + offset).toFixed(5),
      order_type: document.getElementById('coOrderType').value,
      weather: document.getElementById('coWeather').value,
      traffic: document.getElementById('coTraffic').value,
      promised_eta_min: parseInt(document.getElementById('coPromised').value, 10) || 32,
      prep_time_min: parseInt(document.getElementById('coPrep').value, 10) || 10,
      multiple_deliveries: parseInt(document.getElementById('coMulti').value, 10) || 0,
      festival: document.getElementById('coFestival').checked,
    });
    document.getElementById('coEtaPreview').innerHTML = `
      <div>
        <div class="kpi-label">Live ML ETA Preview (${res.distance_km} km)</div>
        <div><strong style="font-size:20px">${res.predicted_eta_min} min</strong> <span class="row-sub">[${res.confidence_low_min}–${res.confidence_high_min}m] · ${esc(res.delay_reason)}</span></div>
      </div>
      <div>${riskBadge(res.risk_level)}</div>
    `;
  } catch {}
}

// ---------- Generic Modal Helpers ----------
function openGenericModal(title, fieldsHtml, onSubmit) {
  document.getElementById('genericModalTitle').textContent = title;
  const form = document.getElementById('genericModalForm');
  form.innerHTML = fieldsHtml + `<div class="modal-footer"><button type="button" class="btn btn-outline" data-close="genericModal">Cancel</button><button type="submit" class="btn btn-primary">Save</button></div>`;
  document.getElementById('genericModal').classList.add('open');
  form.onsubmit = async (e) => {
    e.preventDefault();
    try {
      await onSubmit(new FormData(form));
      document.getElementById('genericModal').classList.remove('open');
    } catch (err) {
      toast(err.message, 'error');
    }
  };
}

// ---------- Event Bindings ----------
function bindEvents() {
  document.querySelectorAll('.nav-item').forEach((btn) => {
    btn.onclick = () => switchView(btn.dataset.view);
  });

  document.body.addEventListener('click', async (e) => {
    const jump = e.target.closest('[data-jump]');
    if (jump) { switchView(jump.dataset.jump); return; }

    const closeBtn = e.target.closest('[data-close]');
    if (closeBtn) { document.getElementById(closeBtn.dataset.close).classList.remove('open'); return; }

    const alertBtn = e.target.closest('[data-alert-action]');
    if (alertBtn) {
      const [id, status, assign, updateEta] = alertBtn.dataset.alertAction.split('|');
      await API.post(`/api/alerts/${id}/action`, {
        status,
        assign_recommended_rider: assign === 'true',
        update_promised_eta_to_suggested: updateEta === 'true',
      });
      toast(`Alert updated → ${status}`, 'success');
      loadCurrentView();
      return;
    }

    const assignBtn = e.target.closest('[data-assign-rider]');
    if (assignBtn) {
      const [oid, rid] = assignBtn.dataset.assignRider.split('|');
      await API.post(`/api/orders/${oid}/assign-rider`, { rider_id: parseInt(rid, 10) });
      toast('Rider assigned & prediction refreshed!', 'success');
      await openOrderDrawer(parseInt(oid, 10));
      loadCurrentView();
      return;
    }

    const activateBtn = e.target.closest('[data-activate-model]');
    if (activateBtn) {
      const v = activateBtn.dataset.activateModel;
      await API.post(`/api/models/activate/${v}`);
      toast(`Switched active ML model to ${v}`, 'success');
      await refreshHealth();
      await loadMlView();
      return;
    }

    const retryBtn = e.target.closest('[data-retry-log]');
    if (retryBtn) {
      await API.post(`/api/automation/logs/${retryBtn.dataset.retryLog}/retry`);
      toast('Workflow retried!', 'success');
      await loadAlertsAndRules();
      return;
    }

    const pingBtn = e.target.closest('[data-test-intg]');
    if (pingBtn) {
      const res = await API.post(`/api/integrations/${pingBtn.dataset.testIntg}/test`);
      toast(`Ping ${res.status} (HTTP ${res.response_code}, ${res.latency_ms}ms)`, 'success');
      await loadIntegrations();
      return;
    }

    const demoLoginBtn = e.target.closest('[data-demo-login]');
    if (demoLoginBtn) {
      const [email, password] = demoLoginBtn.dataset.demoLogin.split('|');
      const res = await API.post('/api/auth/login', { email, password });
      API.setToken(res.access_token);
      API.setUser(res.user);
      updateAuthUI();
      document.getElementById('authModal').classList.remove('open');
      await loadRestaurants();
      await loadCurrentView();
      toast(`Signed in as ${res.user.full_name}`, 'success');
      return;
    }

    const orderTrigger = e.target.closest('[data-order-id]');
    if (orderTrigger && !e.target.closest('button[data-alert-action]')) {
      await openOrderDrawer(parseInt(orderTrigger.dataset.orderId, 10));
    }
  });

  document.body.addEventListener('change', async (e) => {
    if (e.target.matches('[data-toggle-rule]')) {
      const id = e.target.dataset.toggleRule;
      await API.patch(`/api/automation/rules/${id}`, { is_active: e.target.checked });
      toast('Automation rule updated', 'success');
      loadAlertsAndRules();
    } else if (e.target.matches('[data-rider-status]')) {
      await API.patch(`/api/riders/${e.target.dataset.riderStatus}`, { status: e.target.value });
      toast('Rider status updated', 'success');
      loadRiders();
    }
  });

  document.getElementById('globalRestaurantSelect').onchange = (e) => {
    State.selectedRestaurantId = e.target.value;
    if (e.target.value) document.getElementById('coRestaurant').value = e.target.value;
    loadCurrentView();
  };

  ['ordersStatusFilter', 'ordersRiskFilter', 'ordersShowSimulated'].forEach((id) => {
    document.getElementById(id).onchange = () => loadOrders();
  });
  document.getElementById('alertStatusFilter').onchange = () => loadAlertsAndRules();
  document.getElementById('recTrafficSelect').onchange = () => loadRiders();

  // Create order modal
  const openCreate = () => {
    if (State.selectedRestaurantId) document.getElementById('coRestaurant').value = State.selectedRestaurantId;
    document.getElementById('createOrderModal').classList.add('open');
    refreshCreateOrderPreview();
  };
  document.getElementById('btnOpenCreateOrder').onclick = openCreate;
  document.getElementById('btnCreateOrderInline').onclick = openCreate;

  ['coRestaurant', 'coDistancePreset', 'coOrderType', 'coWeather', 'coTraffic', 'coPromised', 'coPrep', 'coMulti', 'coFestival'].forEach((id) => {
    document.getElementById(id).addEventListener('input', () => {
      clearTimeout(State.previewTimer);
      State.previewTimer = setTimeout(refreshCreateOrderPreview, 180);
    });
  });

  document.getElementById('createOrderForm').onsubmit = async (e) => {
    e.preventDefault();
    const restId = parseInt(document.getElementById('coRestaurant').value, 10);
    const rest = State.restaurants.find((r) => r.id === restId);
    const offset = parseFloat(document.getElementById('coDistancePreset').value);
    const res = await API.post('/api/orders', {
      restaurant_id: restId,
      customer_name: document.getElementById('coCustomer').value,
      customer_lat: +(rest.latitude + offset).toFixed(5),
      customer_lon: +(rest.longitude + offset).toFixed(5),
      order_type: document.getElementById('coOrderType').value,
      weather: document.getElementById('coWeather').value,
      traffic: document.getElementById('coTraffic').value,
      promised_eta_min: parseInt(document.getElementById('coPromised').value, 10),
      prep_time_min: parseInt(document.getElementById('coPrep').value, 10),
      multiple_deliveries: parseInt(document.getElementById('coMulti').value, 10),
      festival: document.getElementById('coFestival').checked,
      auto_assign_rider: document.getElementById('coAutoAssign').checked,
    });
    document.getElementById('createOrderModal').classList.remove('open');
    toast(`Created ${res.order.external_order_id} · Predicted ${res.prediction.predicted_eta_min}m [${res.prediction.risk_level}]`, res.prediction.risk_level === 'HIGH' ? 'error' : 'success');
    loadCurrentView();
    openOrderDrawer(res.order.id);
  };

  document.getElementById('btnCloseDrawer').onclick = () => document.getElementById('orderDrawerOverlay').classList.remove('open');
  document.getElementById('orderDrawerOverlay').onclick = (e) => {
    if (e.target.id === 'orderDrawerOverlay') e.target.classList.remove('open');
  };

  document.getElementById('whatIfForm').onsubmit = runWhatIfPrediction;
  document.getElementById('btnRunSimulation').onclick = runSimulation;
  document.getElementById('btnClearSimulated').onclick = async () => {
    const res = await API.del(`/api/simulator/clear${qRest()}`);
    toast(`Cleared ${res.cleared_orders} replayed simulator orders`, 'info');
    document.getElementById('simResultsContainer').style.display = 'none';
  };

  document.getElementById('btnRunWorkerNow').onclick = async () => {
    const res = await API.post('/api/automation/worker/run-now');
    toast(`Worker checked ${res.result.orders_checked} active orders, ${res.result.alerts_created} new alerts`, 'success');
    await refreshHealth();
    await loadAlertsAndRules();
  };

  document.getElementById('btnSendWebhookTest').onclick = async () => {
    const rest = activeRestaurant();
    if (!rest) return;
    const out = document.getElementById('webhookTestOutput');
    try {
      const payload = JSON.parse(document.getElementById('webhookPayloadInput').value);
      const res = await API.post('/api/integrations/webhook/order', payload, { 'X-API-Key': rest.api_key });
      out.textContent = JSON.stringify(res, null, 2);
      toast(`POS Webhook 201 · ETA ${res.prediction.predicted_eta_min}m [${res.prediction.risk_level}]`, 'success');
      await loadIntegrations();
    } catch (err) {
      out.textContent = `ERROR: ${err.message}`;
      toast(err.message, 'error');
    }
  };

  // Add Rider modal
  document.getElementById('btnAddRider').onclick = () => {
    const rest = activeRestaurant();
    openGenericModal('Add Delivery Rider', `
      <div class="form-grid" style="grid-template-columns:1fr">
        <label>Name <input name="name" required placeholder="e.g. Rohan Mehta" /></label>
        <label>Vehicle Type <select name="vehicle_type"><option>electric_scooter</option><option>scooter</option><option>motorcycle</option></select></label>
        <label>Rating <input name="rating" type="number" step="0.1" min="3.0" max="5.0" value="4.7" /></label>
        <label>Vehicle Condition (0-2) <input name="vehicle_condition" type="number" min="0" max="2" value="2" /></label>
      </div>
    `, async (fd) => {
      await API.post('/api/riders', {
        restaurant_id: rest.id,
        name: fd.get('name'),
        vehicle_type: fd.get('vehicle_type'),
        rating: parseFloat(fd.get('rating')),
        vehicle_condition: parseInt(fd.get('vehicle_condition'), 10),
      });
      toast('Rider added!', 'success');
      loadRiders();
    });
  };

  // Add Automation Rule modal
  document.getElementById('btnAddRule').onclick = () => {
    const rest = activeRestaurant();
    openGenericModal('Create Automation Rule', `
      <div class="form-grid" style="grid-template-columns:1fr">
        <label>Rule Name <input name="name" required placeholder="Storm Delay Auto-Alert" /></label>
        <label>Min Delay (min) <input name="trigger_delay_min" type="number" value="8" /></label>
        <label>Risk Level <select name="risk_level"><option>HIGH</option><option>MEDIUM</option><option>ANY</option></select></label>
        <label>Traffic Filter (optional) <select name="traffic_filter"><option value="">Any</option><option>Jam</option><option>High</option></select></label>
        <label class="toggle-inline"><input name="require_approval" type="checkbox" checked /><span>Require manager approval</span></label>
      </div>
    `, async (fd) => {
      await API.post('/api/automation/rules', {
        restaurant_id: rest.id,
        name: fd.get('name'),
        trigger_delay_min: parseFloat(fd.get('trigger_delay_min')),
        risk_level: fd.get('risk_level'),
        traffic_filter: fd.get('traffic_filter') || null,
        actions_json: ['create_alert', 'recommend_rider', 'notify_manager'],
        require_approval: fd.get('require_approval') === 'on',
      });
      toast('Automation rule created!', 'success');
      loadAlertsAndRules();
    });
  };

  // Add Restaurant modal
  document.getElementById('btnAddRestaurant').onclick = () => {
    openGenericModal('Register New Restaurant Tenant', `
      <div class="form-grid" style="grid-template-columns:1fr">
        <label>Restaurant Name <input name="name" required placeholder="Biryani Express Hyderabad" /></label>
        <label>City Code <input name="city_code" required value="HYD" maxlength="6" /></label>
        <label>Cuisine <input name="cuisine" value="Biryani & Kebabs" /></label>
        <label>Default Promised ETA (min) <input name="promised_eta_default" type="number" value="32" /></label>
        <label>High Delay Threshold (+min) <input name="high_delay_threshold" type="number" value="9" /></label>
      </div>
    `, async (fd) => {
      await API.post('/api/restaurants', {
        name: fd.get('name'),
        city_code: fd.get('city_code').toUpperCase(),
        cuisine: fd.get('cuisine'),
        promised_eta_default: parseInt(fd.get('promised_eta_default'), 10),
        high_delay_threshold: parseInt(fd.get('high_delay_threshold'), 10),
      });
      toast('New restaurant tenant created!', 'success');
      await loadRestaurants();
      await loadIntegrations();
    });
  };

  // Auth modal
  document.getElementById('btnAuthModal').onclick = () => document.getElementById('authModal').classList.add('open');
  document.getElementById('loginForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      const res = await API.post('/api/auth/login', {
        email: document.getElementById('loginEmail').value,
        password: document.getElementById('loginPassword').value,
      });
      API.setToken(res.access_token);
      API.setUser(res.user);
      updateAuthUI();
      document.getElementById('authModal').classList.remove('open');
      await loadRestaurants();
      await loadCurrentView();
      toast(`Welcome, ${res.user.full_name}`, 'success');
    } catch (err) {
      toast(err.message, 'error');
    }
  };
  document.getElementById('btnLogout').onclick = async () => {
    API.setToken(null);
    API.setUser(null);
    State.selectedRestaurantId = '';
    updateAuthUI();
    document.getElementById('authModal').classList.remove('open');
    await loadRestaurants();
    await loadCurrentView();
    toast('Signed out to demo view', 'info');
  };
}

document.addEventListener('DOMContentLoaded', initApp);
