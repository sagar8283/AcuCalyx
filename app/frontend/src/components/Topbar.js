/**
 * Clinical Topbar Component
 * Manages breadcrumbs, doctor privacy vault status, case selector, benchmark scenarios, and actions.
 */

import { authService } from '../services/auth.js';
import { caseService } from '../services/caseService.js';
import { escapeHtml } from '../utils/dom.js';
import { showToast } from './Toast.js';

export class Topbar {
  constructor() {
    this.init();
  }

  init() {
    authService.subscribe((doctor) => this.renderDoctorBadge(doctor));

    // Attach topbar action listeners
    if (!this._initialized) {
      this._initialized = true;

      // Handle case dropdown changes
      const caseSelect = document.getElementById('case-select');
      if (caseSelect) {
        caseSelect.addEventListener('change', async (e) => {
          const caseId = e.target.value;
          if (caseId) {
            try {
              if (typeof window.selectCase === 'function') {
                await window.selectCase(caseId);
              } else {
                await caseService.getCaseStatus(caseId);
              }
              showToast(`Loaded active case: ${caseId}`, 'info');
            } catch (err) {
              showToast(`Failed to load case: ${err.message}`, 'error');
            }
          }
        });
      }

      // Handle new demo case button
      const btnDemo = document.getElementById('btn-new-demo');
      if (btnDemo) {
        btnDemo.addEventListener('click', async () => {
          btnDemo.textContent = 'Creating...';
          btnDemo.disabled = true;
          try {
            const res = await caseService.createDemoCase();
            showToast(`Synthetic demo phantom created: ${res.case_id}`, 'success');
            await this.populateCaseList(res.case_id);
          } catch (err) {
            showToast(`Demo creation failed: ${err.message}`, 'error');
          } finally {
            btnDemo.textContent = '+ Demo';
            btnDemo.disabled = false;
          }
        });
      }

      // Handle file upload
      const fileInput = document.getElementById('file-upload');
      if (fileInput) {
        fileInput.addEventListener('change', async (e) => {
          const file = e.target.files?.[0];
          if (!file) return;
          try {
            showToast(`Uploading ${file.name}...`, 'info');
            const res = await caseService.uploadCase(file);
            showToast(`Ingested ${res.input_file_count} file(s). Case ${res.case_id} is READY.`, 'success');
            await this.populateCaseList(res.case_id);
          } catch (err) {
            showToast(`Upload failed: ${err.message}`, 'error');
          }
        });
      }

      // Handle run plan button
      const btnPlan = document.getElementById('btn-run-plan');
      if (btnPlan) {
        btnPlan.addEventListener('click', async () => {
          const caseId = caseService.currentCaseId;
          if (!caseId) {
            showToast('Please select a case first.', 'warning');
            return;
          }

          // If non-demo case, check gates U1 and U2
          const meta = caseService.currentMeta;
          if (meta && !meta.is_demo) {
            if (!meta.laterality_confirmation?.is_verified) {
              const latModal = document.getElementById('modal-laterality');
              if (latModal) {
                latModal.style.display = 'flex';
                showToast('Laterality Verification (Interlock U1) required before planning.', 'warning');
                return;
              }
            }
            if (!meta.surgical_position_confirmation?.is_confirmed) {
              const posModal = document.getElementById('modal-position-confirm');
              if (posModal) {
                posModal.style.display = 'flex';
                showToast('Patient Operative Pose Gate (Interlock U2) required before planning.', 'warning');
                return;
              }
            }
          }

          btnPlan.textContent = 'Planning...';
          btnPlan.disabled = true;
          try {
            const res = await caseService.runPlanning(caseId, meta?.target_side || 'left', 15.0, {
              allow_fallback_segmentation: true
            });
            showToast(`Pareto access plan computed for ${caseId}!`, 'success');
            if (typeof window.selectCase === 'function') {
              await window.selectCase(caseId);
            } else {
              await caseService.getCaseStatus(caseId);
            }
          } catch (err) {
            showToast(`Planning failed: ${err.message}`, 'error');
          } finally {
            btnPlan.innerHTML = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg> <span>Run Plan</span>';
            btnPlan.disabled = false;
          }
        });
      }
    }
  }

  renderDoctorBadge(doctor) {
    const badge = document.getElementById('topbar-doctor-badge');
    const authActions = document.getElementById('topbar-auth-actions');
    if (badge) {
      if (!doctor) {
        badge.innerHTML = `
          <span class="vault-dot" style="background-color: #94a3b8"></span>
          <span class="vault-text"><strong>Session:</strong> Guest</span>
        `;
      } else {
        const color = escapeHtml(doctor.avatar_color || '#00e5a3');
        const shortName = escapeHtml((doctor.full_name || '').split(',')[0]);
        badge.innerHTML = `
          <span class="vault-dot" style="background-color: ${color}"></span>
          <span class="vault-text"><strong>Vault:</strong> ${shortName}</span>
        `;
      }
    }

    if (authActions) {
      if (!doctor) {
        authActions.innerHTML = `
          <button type="button" class="btn btn-sm" id="topbar-btn-signin">Sign In</button>
          <button type="button" class="btn btn-primary btn-sm" id="topbar-btn-signup">Sign Up</button>
        `;
        document.getElementById('topbar-btn-signin')?.addEventListener('click', () => {
          window.openAuthExperience ? window.openAuthExperience('signin') : window.portalOpenLogin?.();
        });
        document.getElementById('topbar-btn-signup')?.addEventListener('click', () => {
          window.openAuthExperience ? window.openAuthExperience('signup') : window.portalOpenLogin?.();
        });
      } else {
        authActions.innerHTML = `
          <button type="button" class="btn btn-sm" id="topbar-btn-switch-doctor" title="Switch Attending Physician">Switch Doctor</button>
        `;
        document.getElementById('topbar-btn-switch-doctor')?.addEventListener('click', () => {
          window.openAuthExperience ? window.openAuthExperience('demo') : window.portalOpenLogin?.();
        });
      }
    }
  }

  setBreadcrumb(label) {
    const breadcrumb = document.getElementById('topbar-breadcrumb');
    if (breadcrumb) breadcrumb.textContent = label;
  }

  async populateCaseList(selectedCaseId = null) {
    const sel = document.getElementById('case-select');
    if (!sel) return;

    try {
      const cases = await caseService.listCases();
      window.__acucalyxApp?.sidebar?.updatePatientCount(cases.length);
      sel.innerHTML = '';

      if (cases.length === 0) {
        sel.innerHTML = '<option value="">No cases (Click +Demo)</option>';
        return;
      }

      cases.forEach((c) => {
        const opt = document.createElement('option');
        opt.value = c.case_id;
        const displayId = c.case_id.length > 18 ? `${c.case_id.substring(0, 14)}…` : c.case_id;
        opt.textContent = `${displayId} [${c.state}]`;
        opt.title = c.case_id;
        sel.appendChild(opt);
      });

      const targetId = selectedCaseId || cases[0].case_id;
      sel.value = targetId;
      await caseService.getCaseStatus(targetId);
    } catch (err) {
      console.warn('Failed to load case list:', err);
    }
  }
}
