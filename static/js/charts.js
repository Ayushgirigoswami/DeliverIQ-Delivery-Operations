/**
 * Chart.js helper registry for DeliverIQ
 */
const Charts = {
  instances: {},

  destroy(id) {
    if (this.instances[id]) {
      this.instances[id].destroy();
      delete this.instances[id];
    }
  },

  render(id, config) {
    this.destroy(id);
    const canvas = document.getElementById(id);
    if (!canvas || typeof Chart === 'undefined') return null;
    const ctx = canvas.getContext('2d');
    this.instances[id] = new Chart(ctx, config);
    return this.instances[id];
  },

  baseOpts(extra = {}) {
    return {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { labels: { font: { family: 'Inter', size: 11 }, boxWidth: 12 } },
        ...(extra.plugins || {}),
      },
      ...extra,
    };
  },
};
