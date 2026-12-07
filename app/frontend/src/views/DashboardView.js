/**
 * Dashboard View Component
 * Surgical Control Center displaying upcoming procedures, active vault KPIs, and schedule queue.
 */

import { caseService } from '../services/caseService.js';
import { authService } from '../services/auth.js';
import { learningService } from '../services/learningService.js';
import { escapeHtml } from '../utils/dom.js';

export class DashboardView {
  constructor() {
    this.container = document.getElementById('view-dashboard');
  }

  async mount() {
    if (!this.container) return;
    const doctor = authService.getCurrentDoctor();

    const welcomeEl = document.getElementById('dashboard-doc-welcome');
    if (welcomeEl && doctor) {
      welcomeEl.textContent = `Welcome back, ${doctor.full_name}`;
    }

    try {
      const [cases, flOverview] = await Promise.all([
        caseService.listCases(),
        learningService.getOverview().catch(() => null)
      ]);
      this.renderKPIs(cases, flOverview);
      this.renderSchedule(cases);
    } catch (err) {
      console.warn('Dashboard load error:', err);
    }
  }

  renderKPIs(cases = [], flOverview = null) {
    const totalPatients = cases.length;
    const plannedCount = cases.filter(c => ['PLAN_GENERATED', 'CLINICIAN_REVIEW', 'FINALIZED'].includes(c.state)).length;
    const readyCount = cases.filter(c => c.state === 'READY').length;

    const elTotal = document.getElementById('kpi-total-patients');
    const elPlanned = document.getElementById('kpi-planned-cases');
    const elReady = document.getElementById('kpi-ready-cases');
    const elDpEps = document.getElementById('kpi-dp-epsilon');
    const elDpCap = document.getElementById('kpi-dp-cap');

    if (elTotal) elTotal.textContent = totalPatients;
    if (elPlanned) elPlanned.textContent = plannedCount;
    if (elReady) elReady.textContent = readyCount;

    if (elDpEps) {
      const eps = flOverview?.privacy_guarantee?.current_epsilon_spent;
      elDpEps.textContent = typeof eps === 'number' ? `ε = ${eps.toFixed(2)}` : '--';
    }
    if (elDpCap) {
      const cap = flOverview?.privacy_guarantee?.target_epsilon_cap;
      elDpCap.textContent = typeof cap === 'number' ? `Cap: ${cap.toFixed(1)} (DP-SGD Safe Harbor)` : 'Cap: -- (DP-SGD Safe Harbor)';
    }
  }

  renderSchedule(cases = []) {
    const tbody = document.getElementById('dashboard-schedule-tbody');
    if (!tbody) return;

    if (cases.length === 0) {
      tbody.innerHTML = `
        <tr>
          <td colspan="6" style="text-align: center; color: var(--text-muted); padding: 32px;">
            No patient cases in your private vault yet. Click <strong>"+ Synthetic Demo"</strong> to load an analytical phantom case.
          </td>
        </tr>
      `;
      return;
    }

    tbody.innerHTML = cases.map((c) => {
      const side = (c.target_side || 'left').toUpperCase();
      const safeSide = escapeHtml(side);
      const safeSideLower = escapeHtml(side.toLowerCase());
      const safePtId = escapeHtml(c.patient_id || c.case_id);
      const safeIndication = escapeHtml(c.clinical_indication || 'Lower pole nephrolithiasis (>20mm)');
      const safeState = escapeHtml(c.state || '');
      const stateClass = escapeHtml(`state-${(c.state || '').toLowerCase()}`);
      const safeOwner = escapeHtml(c.owner_doctor_name ? c.owner_doctor_name.split(',')[0] : 'Unassigned');
      const safeCaseId = escapeHtml(c.case_id);

      return `
        <tr>
          <td><strong style="color: var(--accent-cyan); font-family: var(--font-mono);">${safePtId}</strong></td>
          <td>${safeIndication}</td>
          <td><span class="meta-tag laterality-${safeSideLower}">${safeSide}</span></td>
          <td><span class="state-badge ${stateClass}">${safeState}</span></td>
          <td>${safeOwner}</td>
          <td>
            <button class="btn btn-xs btn-primary" data-case-id="${safeCaseId}" onclick="window.portalSelectCaseAndRehearse(this.dataset.caseId)">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="22" y1="12" x2="18" y2="12"/><line x1="6" y1="12" x2="2" y2="12"/><line x1="12" y1="6" x2="12" y2="2"/><line x1="12" y1="22" x2="12" y2="18"/></svg> <span>Rehearse</span>
            </button>
          </td>
        </tr>
      `;
    }).join('');
  }
}
