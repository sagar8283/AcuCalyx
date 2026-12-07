/**
 * Clinical Validation Gate View Component (Milestone M15-V)
 * Mounts multi-reader CT Urography cohort benchmark results, VMTK centerline MAE,
 * calyx sensitivity, and Hausdorff 95th percentile metrics.
 */

export class ValidationView {
  constructor() {
    this.container = document.getElementById('view-validation');
    window.reEvaluateValidationGate = () => this.reEvaluateValidationGate();
  }

  async reEvaluateValidationGate() {
    const btn = document.getElementById('btn-re-evaluate-validation-gate');
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Running M15-V Benchmark...';
    }
    try {
      const res = await fetch('/api/validation/ctu/benchmark/run', { method: 'POST' });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `HTTP ${res.status}`);
      }
      if (typeof window.showToast === 'function') {
        window.showToast('M15-V CTU validation benchmark re-evaluated.', 'success');
      }
      await this.mount();
    } catch (err) {
      if (typeof window.showToast === 'function') {
        window.showToast(`Validation benchmark failed: ${err.message}`, 'error');
      }
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async mount() {
    const target = document.getElementById('validation-content-container');
    if (!target) return;
    try {
      const res = await fetch('/api/validation/m15-ctu-validation-gate');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      const cases = data.cases || data.report?.case_evaluations || [];
      const maeVal = data.summary_metrics?.centerline_mae_mean_mm ?? data.mean_surface_distance_mm ?? null;
      const sensVal = data.summary_metrics?.calyx_sensitivity_mean != null
        ? (data.summary_metrics.calyx_sensitivity_mean * 100)
        : (data.calyx_sensitivity_pct ?? null);

      target.innerHTML = `
        <div class="metrics-grid">
          <div class="metric-card">
            <div class="metric-title">M15-V Gate Decision</div>
            <div class="metric-value" style="color: var(--accent-teal);">${data.status || '--'}</div>
            <div class="metric-sub">${data.executive_decision || 'Awaiting multi-reader cohort evaluation'}</div>
          </div>
          <div class="metric-card">
            <div class="metric-title">Centerline MAE (Mean Error)</div>
            <div class="metric-value tabular-nums" style="color: var(--accent-cyan);">${maeVal != null ? `${Number(maeVal).toFixed(2)} <span style="font-size: 13px; font-weight: 400; color: #94a3b8;">mm</span>` : '--'}</div>
            <div class="metric-sub">Specification threshold < 1.00 mm</div>
          </div>
          <div class="metric-card">
            <div class="metric-title">Calyx Branch Sensitivity</div>
            <div class="metric-value tabular-nums" style="color: var(--accent-green);">${sensVal != null ? `${Number(sensVal).toFixed(1)}%` : '--'}</div>
            <div class="metric-sub">Specification threshold ≥ 90.0%</div>
          </div>
        </div>

        <div class="view-panel" style="margin-top: 18px; padding: 18px; background: rgba(10, 15, 26, 0.6); border: 1px solid var(--border-color); border-radius: 8px;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px;">
            <div>
              <h3 style="margin: 0; font-size: 14px; font-weight: 700; color: #f1f5f9;">Multi-Reader Clinical CT Urography Cohort Evaluation</h3>
              <p style="margin: 3px 0 0; font-size: 11px; color: var(--text-secondary);">Rigorous automated comparison against manual expert urologist and radiologist annotations.</p>
            </div>
            <button id="btn-re-evaluate-validation-gate" class="btn btn-sm btn-outline" style="display: flex; align-items: center; gap: 6px;">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>
              <span>Re-Evaluate Validation Gate</span>
            </button>
          </div>

          <div style="overflow-x: auto;">
            <table class="tabular-nums" style="width: 100%; border-collapse: collapse; font-size: 11.5px; text-align: left;">
              <thead>
                <tr style="border-bottom: 1px solid var(--border-color); color: var(--text-secondary);">
                  <th style="padding: 8px;">Case ID</th>
                  <th style="padding: 8px;">Pathology</th>
                  <th style="padding: 8px;">Centerline MAE</th>
                  <th style="padding: 8px;">Hausdorff H95</th>
                  <th style="padding: 8px;">Calyx Sens.</th>
                  <th style="padding: 8px;">Dice Coeff.</th>
                  <th style="padding: 8px;">Decision</th>
                </tr>
              </thead>
              <tbody>
                ${cases.length > 0 ? cases.map(c => `
                  <tr style="border-bottom: 1px solid rgba(255,255,255,0.05);">
                    <td style="padding: 8px; font-family: monospace; color: #00d2ff;">${c.case_id}</td>
                    <td style="padding: 8px;">${c.pathology || '--'}</td>
                    <td style="padding: 8px; font-weight: 700; color: #38bdf8;">${c.centerline_mae_mm != null ? `${c.centerline_mae_mm.toFixed(2)} mm` : '--'}</td>
                    <td style="padding: 8px;">${c.hausdorff_distance_h95_mm != null ? `${c.hausdorff_distance_h95_mm.toFixed(2)} mm` : '--'}</td>
                    <td style="padding: 8px; font-weight: 700; color: #00e5a3;">${c.calyx_sensitivity != null ? `${(c.calyx_sensitivity * 100).toFixed(1)}%` : '--'}</td>
                    <td style="padding: 8px;">${c.dice_similarity_coefficient != null ? c.dice_similarity_coefficient.toFixed(3) : '--'}</td>
                    <td style="padding: 8px;"><span class="state-badge ${c.decision === 'FAIL' ? 'state-rejected' : 'state-ready'}" style="font-size: 9px;">${c.decision || '--'}</span></td>
                  </tr>
                `).join('') : `
                  <tr>
                    <td colspan="7" style="padding: 24px; text-align: center; color: var(--text-secondary);">
                      No CT Urography cohort evaluation cases recorded yet. Click "Re-Evaluate Validation Gate" to run the benchmark.
                    </td>
                  </tr>
                `}
              </tbody>
            </table>
          </div>
        </div>
      `;

      document.getElementById('btn-re-evaluate-validation-gate')?.addEventListener('click', () => {
        this.reEvaluateValidationGate();
      });
    } catch (err) {
      target.innerHTML = `<div style="color: var(--status-error); padding: 20px;">Failed to load validation gate metrics: ${err.message}</div>`;
    }
  }
}
