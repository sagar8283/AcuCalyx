/**
 * Dashboard View Component
 * Surgical Control Center displaying upcoming procedures, active vault KPIs,
 * safety interlock alerts, quick CT ingestion dropzone, and schedule queue.
 */

import { caseService } from '../services/caseService.js';
import { authService } from '../services/auth.js';
import { learningService } from '../services/learningService.js';
import { escapeHtml } from '../utils/dom.js';
import { showToast } from '../components/Toast.js';

export class DashboardView {
  constructor() {
    this.container = document.getElementById('view-dashboard');
    this.showAllInstitutionalCases = false;
    this._wiredControls = false;
  }

  initControls() {
    if (this._wiredControls) return;
    this._wiredControls = true;

    const allToggle = document.getElementById('dashboard-all-cases-toggle');
    if (allToggle) {
      allToggle.addEventListener('change', async (e) => {
        this.showAllInstitutionalCases = Boolean(e.target.checked);
        await this.mount();
      });
    }

    const dropzone = document.getElementById('dashboard-upload-dropzone');
    const fileInput = document.getElementById('dashboard-file-upload');
    const sideSelect = document.getElementById('dashboard-upload-side');

    const handleUploadFile = async (file) => {
      if (!file) return;
      const targetSide = sideSelect?.value === 'right' ? 'right' : 'left';
      const statusEl = document.getElementById('dashboard-upload-status');
      if (statusEl) statusEl.textContent = `Uploading ${file.name} (${targetSide.toUpperCase()})...`;
      try {
        const res = await caseService.uploadCase(file, targetSide);
        showToast(`Ingested ${res.input_file_count || 1} file(s). Case ${res.case_id} created.`, 'success');
        if (window.__acucalyxApp?.topbar) {
          await window.__acucalyxApp.topbar.populateCaseList(res.case_id);
        }
        await this.mount();
      } catch (err) {
        showToast(`CT upload failed: ${err.message}`, 'error', 4500);
        if (statusEl) statusEl.textContent = `Upload error: ${err.message}`;
      } finally {
        if (fileInput) fileInput.value = '';
      }
    };

    if (dropzone && fileInput) {
      dropzone.addEventListener('click', (e) => {
        if (e.target.closest('select, option')) return;
        fileInput.click();
      });
      dropzone.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          fileInput.click();
        }
      });
      dropzone.addEventListener('dragover', (e) => {
        e.preventDefault();
        dropzone.classList.add('dragover');
      });
      dropzone.addEventListener('dragleave', () => {
        dropzone.classList.remove('dragover');
      });
      dropzone.addEventListener('drop', (e) => {
        e.preventDefault();
        dropzone.classList.remove('dragover');
        const file = e.dataTransfer?.files?.[0];
        if (file) handleUploadFile(file);
      });
      fileInput.addEventListener('change', (e) => {
        const file = e.target.files?.[0];
        if (file) handleUploadFile(file);
      });
    }
  }

  async mount() {
    if (!this.container) return;
    this.initControls();
    const doctor = authService.getCurrentDoctor();
    const isPrivileged = doctor?.role === 'CHIEF_SURGEON' || doctor?.role === 'ADMIN';

    const welcomeEl = document.getElementById('dashboard-doc-welcome');
    if (welcomeEl && doctor) {
      welcomeEl.textContent = `Welcome back, ${doctor.full_name}`;
    }

    const allToggleWrap = document.getElementById('dashboard-all-cases-wrap');
    const allToggle = document.getElementById('dashboard-all-cases-toggle');
    if (allToggleWrap) {
      allToggleWrap.style.display = isPrivileged ? 'inline-flex' : 'none';
    }
    if (!isPrivileged) {
      this.showAllInstitutionalCases = false;
      if (allToggle) allToggle.checked = false;
    }

    try {
      const [cases, flOverview] = await Promise.all([
        caseService.listCases(isPrivileged && this.showAllInstitutionalCases),
        learningService.getOverview().catch(() => null)
      ]);
      window.__acucalyxApp?.sidebar?.updatePatientCount(cases.length);
      this.renderKPIs(cases, flOverview);
      this.renderAlerts(cases);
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

  renderAlerts(cases = []) {
    const banner = document.getElementById('dashboard-alerts-banner');
    if (!banner) return;

    const staleCases = cases.filter(c => Boolean(c.is_stale));
    const pendingInterlockCases = cases.filter((c) => {
      if (c.is_demo) return false;
      const notice = (c.clinical_notice || '').toLowerCase();
      const missingU1 = c.laterality_confirmation ? !c.laterality_confirmation.is_verified : (c.state === 'UPLOADED' || notice.includes('laterality verification required'));
      const missingU2 = c.surgical_position_confirmation ? !c.surgical_position_confirmation.is_confirmed : ['UPLOADED', 'READY', 'ANATOMY_REVIEW'].includes(c.state);
      return missingU1 || missingU2;
    });

    if (staleCases.length === 0 && pendingInterlockCases.length === 0) {
      banner.style.display = 'none';
      banner.innerHTML = '';
      return;
    }

    const items = [];
    staleCases.forEach((c) => {
      const safeId = escapeHtml(c.case_id);
      const safeMrn = escapeHtml(c.patient_id || c.case_id);
      items.push(`
        <div class="dashboard-alert-item alert-stale">
          <div>
            <strong>STALE PLAN WARNING (${safeMrn}):</strong> Clinician override altered anatomy/target after trajectory synthesis. Re-run planning before rehearsal.
          </div>
          <button type="button" class="btn btn-xs" data-case-id="${safeId}" onclick="window.portalNavigateTo('cases/' + encodeURIComponent(this.dataset.caseId))">Inspect Dossier</button>
        </div>
      `);
    });

    pendingInterlockCases.slice(0, 4).forEach((c) => {
      const safeId = escapeHtml(c.case_id);
      const safeMrn = escapeHtml(c.patient_id || c.case_id);
      items.push(`
        <div class="dashboard-alert-item alert-interlock">
          <div>
            <strong>U1 / U2 INTERLOCK PENDING (${safeMrn}):</strong> Laterality (U1) and operative pose registration (U2) must be verified prior to surgical planning.
          </div>
          <button type="button" class="btn btn-xs" data-case-id="${safeId}" onclick="window.portalNavigateTo('cases/' + encodeURIComponent(this.dataset.caseId))">Verify Gates</button>
        </div>
      `);
    });

    banner.style.display = 'flex';
    banner.innerHTML = items.join('');
  }

  renderSchedule(cases = []) {
    const tbody = document.getElementById('dashboard-schedule-tbody');
    if (!tbody) return;

    if (cases.length === 0) {
      tbody.innerHTML = `
        <tr>
          <td colspan="7" style="text-align: center; color: var(--text-muted); padding: 32px;">
            No patient cases in your private vault yet. Click <strong>"+ Add Demo Patient"</strong> or drop a CT archive above.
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
      const stateLabel = c.is_stale ? 'STALE PLAN' : (c.state || '');
      const stateClass = c.is_stale ? 'state-stale' : escapeHtml(`state-${(c.state || '').toLowerCase()}`);
      const safeOwner = escapeHtml(c.owner_doctor_name ? c.owner_doctor_name.split(',')[0] : 'Unassigned');
      const safeDate = escapeHtml(c.scheduled_procedure_date ? String(c.scheduled_procedure_date).slice(0, 10) : 'Unscheduled');
      const safeCaseId = escapeHtml(c.case_id);

      return `
        <tr>
          <td>
            <a href="#/cases/${encodeURIComponent(c.case_id)}" style="color: var(--accent-cyan); font-family: var(--font-mono); font-weight: 700; text-decoration: none;">${safePtId}</a>
          </td>
          <td>${safeIndication}</td>
          <td><span class="meta-tag laterality-${safeSideLower}">${safeSide}</span></td>
          <td>${safeDate}</td>
          <td><span class="state-badge ${stateClass}">${escapeHtml(stateLabel)}</span></td>
          <td>${safeOwner}</td>
          <td style="white-space: nowrap;">
            <button type="button" class="btn btn-xs" data-case-id="${safeCaseId}" onclick="window.portalNavigateTo('cases/' + encodeURIComponent(this.dataset.caseId))">Dossier</button>
            <button type="button" class="btn btn-xs btn-primary" data-case-id="${safeCaseId}" onclick="window.portalSelectCaseAndRehearse(this.dataset.caseId)">
              <span>Rehearse</span>
            </button>
          </td>
        </tr>
      `;
    }).join('');
  }
}
