/**
 * DeliverIQ Frontend API Client
 */
const API = {
  get token() {
    return localStorage.getItem('deliveriq_token');
  },
  setToken(token) {
    if (token) localStorage.setItem('deliveriq_token', token);
    else localStorage.removeItem('deliveriq_token');
  },
  get user() {
    try { return JSON.parse(localStorage.getItem('deliveriq_user') || 'null'); } catch { return null; }
  },
  setUser(user) {
    if (user) localStorage.setItem('deliveriq_user', JSON.stringify(user));
    else localStorage.removeItem('deliveriq_user');
  },
  async request(path, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (options.body && !headers['Content-Type']) headers['Content-Type'] = 'application/json';
    if (this.token && !headers['Authorization']) headers['Authorization'] = `Bearer ${this.token}`;

    const resp = await fetch(path, { ...options, headers });
    const text = await resp.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch { data = text; }
    if (!resp.ok) {
      const msg = (data && data.detail) ? data.detail : `HTTP ${resp.status}`;
      throw new Error(msg);
    }
    return data;
  },
  get(path) { return this.request(path); },
  post(path, body, extraHeaders = {}) {
    return this.request(path, { method: 'POST', body: body !== undefined ? JSON.stringify(body) : undefined, headers: extraHeaders });
  },
  patch(path, body) {
    return this.request(path, { method: 'PATCH', body: JSON.stringify(body) });
  },
  del(path) {
    return this.request(path, { method: 'DELETE' });
  },
};
