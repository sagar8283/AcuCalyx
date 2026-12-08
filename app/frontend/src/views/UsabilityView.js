/**
 * Usability & Cognitive Workload View Component (IEC 62366-1)
 * Mounts interactive Human Factors Testing suite, NASA-TLX workload telemetry,
 * and comparative formative/summative study sessions.
 */

import { api } from '../services/api.js';
import { escapeHtml } from '../utils/dom.js';

export class UsabilityView {
  constructor() {
    this.container = document.getElementById('view-usability');
  }

  async mount() {
    const target = document.getElementById('usability-content-container');
    if (!target) return;
    try {
      const [overviewRes, sessionsRes] = await Promise.all([
        api.get('/api/usability/overview').catch(() => ({})),
        api.get('/api/usability/sessions').catch(() => [])
      ]);
      const data = overviewRes || {};
      const sessions = Array.isArray(sessionsRes) ? sessionsRes : [];
      const tlxVal = data.nasa_tlx_mean ?? data.nasa_tlx_workload_score ?? null;
      const sessCompleted = data.sessions_completed ?? sessions.length;

      target.innerHTML = `
        <div class="metrics-grid">
          <div class="metric-card">
            <div class="metric-title">IEC 62366-1 Compliance</div>
            <div class="metric-value" style="color: var(--accent-teal);">${escapeHtml(data.status || '--')}</div>
            <div class="metric-sub">${escapeHtml(data.standard || 'Formative & Summative HF Testing')}</div>
          </div>
          <div class="metric-card">
            <div class="metric-title">NASA-TLX Mean Workload</div>
            <div class="metric-value tabular-nums" style="color: var(--accent-cyan);">${tlxVal != null ? `${Number(tlxVal).toFixed(1)} <span style="font-size: 13px; font-weight: 400; color: #94a3b8;">/ 100</span>` : '--'}</div>
            <div class="metric-sub">Target < 40.0 (Low Cognitive Strain)</div>
          </div>
          <div class="metric-card">
            <div class="metric-title">Formative HF Testing</div>
            <div class="metric-value tabular-nums" style="color: var(--accent-green);">${sessCompleted != null ? `${sessCompleted} <span style="font-size: 13px; font-weight: 400; color: #94a3b8;">Sessions</span>` : '--'}</div>
            <div class="metric-sub">${data.zero_unmitigated_critical_errors === false ? 'Critical use errors present' : 'Recorded study telemetry'}</div>
          </div>
        </div>

        <div class="view-panel" style="margin-top: 18px; padding: 18px; background: var(--bg-surface); border: 1px solid var(--border-color); border-radius: 8px;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px;">
            <div>
              <h3 style="margin: 0; font-size: 14px; font-weight: 700; color: var(--text-primary);">IEC 62366-1 Study Protocol & Comparative Telemetry</h3>
              <p style="margin: 3px 0 0; font-size: 11px; color: var(--text-secondary);">Validated human factors test batteries measuring clinical workload, verbal time-outs, and C-Arm fluoroscopy alignment times.</p>
            </div>
            <button class="btn btn-sm btn-primary" onclick="window.openUsabilityStudyModal && window.openUsabilityStudyModal();" style="display: flex; align-items: center; gap: 6px;">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polygon points="5 3 19 12 5 21 5 3"/></svg>
              <span>Launch Live HF Study Session</span>
            </button>
          </div>

          <div style="overflow-x: auto;">
            <table class="tabular-nums" style="width: 100%; border-collapse: collapse; font-size: 11.5px; text-align: left;">
              <thead>
                <tr style="border-bottom: 1px solid var(--border-color); color: var(--text-secondary);">
                  <th style="padding: 8px;">Session ID</th>
                  <th style="padding: 8px;">Physician</th>
                  <th style="padding: 8px;">Mode</th>
                  <th style="padding: 8px;">Scenario</th>
                  <th style="padding: 8px;">Duration</th>
                  <th style="padding: 8px;">NASA-TLX</th>
                  <th style="padding: 8px;">SUS Score</th>
                  <th style="padding: 8px;">Use Errors</th>
                  <th style="padding: 8px;">Status</th>
                </tr>
              </thead>
              <tbody>
                ${sessions.length > 0 ? sessions.map(s => `
                  <tr style="border-bottom: 1px solid rgba(255,255,255,0.05);">
                    <td style="padding: 8px; font-family: monospace; color: #00d2ff;">${escapeHtml(s.session_id || s.id || '--')}</td>
                    <td style="padding: 8px;">${escapeHtml(s.clinician_id || s.investigator_id || '--')}</td>
                    <td style="padding: 8px;"><span class="version-pill" style="font-size: 9px;">${escapeHtml(s.workflow_mode || '--')}</span></td>
                    <td style="padding: 8px;">${escapeHtml(s.scenario_id || '--')}</td>
                    <td style="padding: 8px;">${s.total_elapsed_seconds != null ? `${Math.round(s.total_elapsed_seconds)}s` : '--'}</td>
                    <td style="padding: 8px; font-weight: 700; color: #38bdf8;">${s.nasa_tlx_score != null ? Number(s.nasa_tlx_score).toFixed(1) : '--'}</td>
                    <td style="padding: 8px; font-weight: 700; color: #00e5a3;">${s.system_usability_scale != null ? Number(s.system_usability_scale).toFixed(1) : '--'}</td>
                    <td style="padding: 8px; color: ${s.critical_use_errors ? '#ef4444' : '#00e5a3'};">${escapeHtml(s.critical_use_errors ?? 0)}</td>
                    <td style="padding: 8px;"><span class="state-badge state-ready" style="font-size: 9px;">${escapeHtml(s.status || (s.trial_count > 0 ? 'RECORDED' : 'INITIALIZED'))}</span></td>
                  </tr>
                `).join('') : `
                  <tr>
                    <td colspan="9" style="padding: 24px; text-align: center; color: var(--text-secondary);">
                      No formative usability sessions recorded yet. Click "Launch Live HF Study Session" to record a trial.
                    </td>
                  </tr>
                `}
              </tbody>
            </table>
          </div>
        </div>
      `;
    } catch (err) {
      target.innerHTML = `<div style="color: var(--status-error); padding: 20px;">Failed to load usability telemetry: ${escapeHtml(err.message)}</div>`;
    }
  }
}
