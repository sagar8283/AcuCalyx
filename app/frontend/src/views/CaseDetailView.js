/**
 * Case Detail View Component (#/cases/:id)
 * Comprehensive single-case clinical dossier: demographics, edit/delete, DICOM quality gate,
 * stone burden & nephrolithometry, U1/U2 safety interlocks, audit timeline, and SHA-256 provenance.
 */

import { caseService } from '../services/caseService.js';
import { authService } from '../services/auth.js';
import { escapeHtml } from '../utils/dom.js';
import { showToast } from '../components/Toast.js';

export class CaseDetailView {
  constructor() {
    this.container = document.getElementById('view-case-detail');
    this.currentCaseId = null;
    this.lastProvenance = null;
    this._caseUpdateListenerBound = false;
  }

  async mount(params = {}) {
    if (!this.container) return;
    if (!this._caseUpdateListenerBound) {
      this._caseUpdateListenerBound = true;
      window.addEventListener('acucalyx:case-updated', (evt) => {
        const updatedId = evt?.detail?.caseId;
        if (
          this.container.classList.contains('active')
          && this.currentCaseId
          && (!updatedId || updatedId === this.currentCaseId)
        ) {
          this.mount({ caseId: this.currentCaseId });
        }
      });
    }
    const caseId = params?.caseId || caseService.currentCaseId;
    if (!caseId) {
      this.renderEmpty();
      return;
    }

    this.currentCaseId = caseId;
    this.renderLoading(caseId);

    const doctor = authService.getCurrentDoctor();
    const isPrivileged = doctor?.role === 'CHIEF_SURGEON' || doctor?.role === 'ADMIN';

    const [
      statusRes,
      listRes,
      qualityRes,
      stonesRes,
      nephroRes,
      provRes,
      auditRes
    ] = await Promise.allSettled([
      caseService.getCaseStatus(caseId),
      caseService.listCases(isPrivileged).catch(() => []),
      caseService.getQuality(caseId),
      caseService.getStones(caseId),
      caseService.getNephrolithometry(caseId),
      caseService.getCaseProvenance(caseId),
      caseService.getAuditTrail(caseId)
    ]);

    if (statusRes.status === 'rejected') {
      this.renderError(caseId, statusRes.reason?.message || 'Unable to load case details.');
      return;
    }

    const statusMeta = statusRes.value || {};
    const listedMeta = (listRes.status === 'fulfilled' && Array.isArray(listRes.value))
      ? listRes.value.find(c => c.case_id === caseId)
      : null;
    const meta = { ...(listedMeta || {}), ...statusMeta };
    if (listedMeta) {
      if (!statusMeta.patient_id || statusMeta.patient_id === 'PT-7821') meta.patient_id = listedMeta.patient_id;
      if (listedMeta.clinical_indication) meta.clinical_indication = listedMeta.clinical_indication;
      if (listedMeta.owner_doctor_name) meta.owner_doctor_name = listedMeta.owner_doctor_name;
      if (listedMeta.scheduled_procedure_date) meta.scheduled_procedure_date = listedMeta.scheduled_procedure_date;
      if (listedMeta.patient_age != null) meta.patient_age = listedMeta.patient_age;
      if (listedMeta.patient_sex) meta.patient_sex = listedMeta.patient_sex;
    }

    const quality = qualityRes.status === 'fulfilled' ? qualityRes.value : null;
    const stones = stonesRes.status === 'fulfilled' && Array.isArray(stonesRes.value) ? stonesRes.value : [];
    const nephro = nephroRes.status === 'fulfilled' ? nephroRes.value : null;
    const provenance = provRes.status === 'fulfilled' ? provRes.value : null;
    const auditData = auditRes.status === 'fulfilled' ? auditRes.value : null;
    this.lastProvenance = provenance;

    this.render(meta, { quality, stones, nephro, provenance, auditData });
    this.wireActions(meta);
  }

  renderEmpty() {
    this.container.innerHTML = `
      <div class="section-container" style="text-align: center; padding: 48px 24px;">
        <h2 style="font-size: 18px; margin-bottom: 8px; color: var(--text-primary);">No Case Selected</h2>
        <p style="color: var(--text-secondary); margin-bottom: 18px;">
          Select a patient scan from your Private Patient Directory to inspect demographics, quality gates, stones, and provenance.
        </p>
        <button type="button" class="btn btn-primary" onclick="window.portalNavigateTo('cases')">Browse Patient Directory</button>
      </div>
    `;
  }

  renderLoading(caseId) {
    this.container.innerHTML = `
      <div class="section-container" style="padding: 36px; text-align: center;">
        <div class="auth-spinner" style="margin: 0 auto 12px auto;"></div>
        <div style="color: var(--text-secondary); font-size: 13px;">Loading clinical dossier for <strong>${escapeHtml(caseId)}</strong>...</div>
      </div>
    `;
  }

  renderError(caseId, message) {
    this.container.innerHTML = `
      <div class="section-container" style="padding: 32px;">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;">
          <h2 style="font-size: 18px; color: var(--accent-red);">Unable to Load Case Dossier</h2>
          <button type="button" class="btn btn-sm" onclick="window.portalNavigateTo('cases')">← Back to Directory</button>
        </div>
        <p style="color: var(--text-secondary); margin-bottom: 12px;">
          Case <code style="color: var(--accent-cyan);">${escapeHtml(caseId)}</code> could not be retrieved: ${escapeHtml(message)}
        </p>
      </div>
    `;
  }

  render(meta, { quality, stones, nephro, provenance, auditData }) {
    const caseId = meta.case_id;
    const safeCaseId = escapeHtml(caseId);
    const safePtId = escapeHtml(meta.patient_id || caseId);
    const side = (meta.target_side || 'left').toUpperCase();
    const safeSide = escapeHtml(side);
    const safeSideLower = escapeHtml(side.toLowerCase());
    const stateLabel = meta.is_stale ? 'STALE PLAN' : (meta.state || 'UPLOADED');
    const stateClass = meta.is_stale ? 'state-stale' : `state-${(meta.state || 'uploaded').toLowerCase()}`;

    const u1Verified = Boolean(meta.laterality_confirmation?.is_verified);
    const u2Confirmed = Boolean(meta.surgical_position_confirmation?.is_confirmed);
    const qualityPassed = quality ? Boolean(quality.passed ?? quality.is_acceptable) : false;

    const totalStoneVolMm3 = stones.reduce((acc, s) => acc + (Number(s.volume_mm3) || 0), 0);
    const maxFeretMm = stones.reduce((max, s) => Math.max(max, Number(s.max_feret_diameter_mm) || 0), 0);

    const auditEvents = this.resolveAuditEvents(meta, auditData, provenance);

    this.container.innerHTML = `
      <div class="section-container">
        <div style="display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 14px;">
          <div>
            <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 6px;">
              <button type="button" class="btn btn-sm" id="btn-case-back">← Back to Directory</button>
              <span class="meta-tag">${safeCaseId}</span>
              <span class="meta-tag laterality-${safeSideLower}">${safeSide} KIDNEY</span>
              <span class="state-badge ${escapeHtml(stateClass)}">${escapeHtml(stateLabel)}</span>
            </div>
            <h2 style="font-size: 20px; font-weight: 700; color: var(--text-primary); margin-bottom: 4px;">
              Patient Dossier — ${safePtId}
            </h2>
            <p style="font-size: 12.5px; color: var(--text-secondary);">
              Attending: <strong>${escapeHtml(meta.owner_doctor_name || 'Assigned Clinician')}</strong>
              · Privacy Vault: <strong>${escapeHtml(meta.privacy_status || 'RESTRICTED_ATTENDING_ONLY')}</strong>
            </p>
          </div>
          <div style="display: flex; gap: 10px; flex-wrap: wrap;">
            <button type="button" class="btn btn-primary" id="btn-case-open-cockpit">
              Open in 3D Rehearsal Cockpit →
            </button>
            <button type="button" class="btn" id="btn-case-open-workbench">
              Planning Workbench
            </button>
          </div>
        </div>
      </div>

      <div class="case-detail-grid">
        <!-- Demographics & Edit Form -->
        <div class="section-container" style="margin-bottom: 0;">
          <div class="section-header" style="margin-bottom: 12px;">
            <div class="section-title">Demographics &amp; Clinical Indication</div>
            <button type="button" class="btn btn-xs btn-danger-outline" id="btn-delete-case-trigger">Delete Case</button>
          </div>

          <div id="case-delete-confirm-box" class="inline-confirm-box" style="display: none;">
            <div style="font-size: 12px; color: var(--text-primary); margin-bottom: 8px;">
              Confirm permanent removal of case <strong>${safeCaseId}</strong> from this clinical vault?
            </div>
            <div style="display: flex; gap: 8px;">
              <button type="button" class="btn btn-xs btn-danger" id="btn-confirm-delete-case">Confirm Delete</button>
              <button type="button" class="btn btn-xs" id="btn-cancel-delete-case">Cancel</button>
            </div>
          </div>

          <form id="case-edit-form" class="case-edit-form">
            <div class="case-form-row">
              <label for="case-edit-patient-id">Patient MRN</label>
              <input type="text" id="case-edit-patient-id" value="${escapeHtml(meta.patient_id || '')}" placeholder="PT-XXXX">
            </div>
            <div class="case-form-row two-col">
              <div>
                <label for="case-edit-age">Age (Years)</label>
                <input type="number" id="case-edit-age" min="0" max="120" value="${meta.patient_age != null ? escapeHtml(String(meta.patient_age)) : ''}">
              </div>
              <div>
                <label for="case-edit-sex">Sex</label>
                <select id="case-edit-sex">
                  <option value="M" ${meta.patient_sex === 'M' ? 'selected' : ''}>M</option>
                  <option value="F" ${meta.patient_sex === 'F' ? 'selected' : ''}>F</option>
                  <option value="O" ${meta.patient_sex === 'O' ? 'selected' : ''}>Other / Unspecified</option>
                </select>
              </div>
            </div>
            <div class="case-form-row two-col">
              <div>
                <label for="case-edit-side">Target Laterality</label>
                <select id="case-edit-side">
                  <option value="left" ${side === 'LEFT' ? 'selected' : ''}>Left Kidney</option>
                  <option value="right" ${side === 'RIGHT' ? 'selected' : ''}>Right Kidney</option>
                </select>
              </div>
              <div>
                <label for="case-edit-date">Scheduled Procedure Date</label>
                <input type="date" id="case-edit-date" value="${escapeHtml((meta.scheduled_procedure_date || '').slice(0, 10))}">
              </div>
            </div>
            <div class="case-form-row">
              <label for="case-edit-indication">Clinical Indication</label>
              <textarea id="case-edit-indication" rows="2">${escapeHtml(meta.clinical_indication || '')}</textarea>
            </div>
            <div id="case-edit-feedback" class="auth-inline-error" style="display: none;"></div>
            <div style="display: flex; justify-content: flex-end; gap: 8px; margin-top: 8px;">
              <button type="submit" class="btn btn-sm btn-primary" id="btn-save-case-meta">Save Case Updates</button>
            </div>
          </form>
        </div>

        <!-- U1/U2 Safety Interlocks + DICOM Quality Gate -->
        <div style="display: flex; flex-direction: column; gap: 16px;">
          <div class="section-container" style="margin-bottom: 0;">
            <div class="section-title" style="margin-bottom: 12px;">Safety Interlock Status (U1 / U2)</div>
            <div style="display: flex; flex-direction: column; gap: 10px;">
              <div class="interlock-status-row">
                <div>
                  <div style="font-weight: 700; font-size: 12.5px; color: var(--text-primary);">U1 • Laterality Verification</div>
                  <div style="font-size: 11.5px; color: var(--text-secondary);">
                    ${u1Verified
                      ? `Confirmed ${escapeHtml((meta.laterality_confirmation?.confirmed_side || side).toUpperCase())} side`
                      : 'Pending dual-landmark laterality check before planning'}
                  </div>
                </div>
                <div style="display: flex; align-items: center; gap: 8px;">
                  <span class="state-badge ${u1Verified ? 'state-ready' : 'state-uploaded'}">${u1Verified ? 'VERIFIED' : 'PENDING'}</span>
                  <button type="button" class="btn btn-xs" id="btn-case-verify-u1">Verify U1</button>
                </div>
              </div>

              <div class="interlock-status-row">
                <div>
                  <div style="font-weight: 700; font-size: 12.5px; color: var(--text-primary);">U2 • Operative Position Registration</div>
                  <div style="font-size: 11.5px; color: var(--text-secondary);">
                    ${u2Confirmed
                      ? `Confirmed ${escapeHtml(meta.surgical_position_confirmation?.operative_position || 'PRONE_STANDARD')}`
                      : 'Confirm CT supine vs. operative prone/supine SE(3) pose'}
                  </div>
                </div>
                <div style="display: flex; align-items: center; gap: 8px;">
                  <span class="state-badge ${u2Confirmed ? 'state-ready' : 'state-uploaded'}">${u2Confirmed ? 'CONFIRMED' : 'PENDING'}</span>
                  <button type="button" class="btn btn-xs" id="btn-case-verify-u2">Confirm U2</button>
                </div>
              </div>
            </div>
          </div>

          <div class="section-container" style="margin-bottom: 0;">
            <div class="section-header" style="margin-bottom: 10px;">
              <div class="section-title">DICOM Quality Gate Summary</div>
              <span class="state-badge ${qualityPassed ? 'state-ready' : (quality ? 'state-rejected' : 'state-uploaded')}">
                ${quality ? (qualityPassed ? 'PASS' : 'HOLD') : 'NOT RUN'}
              </span>
            </div>
            ${this.renderQualityHtml(quality)}
          </div>
        </div>
      </div>

      <!-- Stone Burden & Nephrolithometry -->
      <div class="section-container">
        <div class="section-header" style="margin-bottom: 12px;">
          <div class="section-title">Stone Burden &amp; Nephrolithometry Scoring</div>
          <span class="meta-tag">${stones.length} Calculus / Calculi · Total ${totalStoneVolMm3.toFixed(1)} mm³ · Max ${maxFeretMm.toFixed(1)} mm</span>
        </div>
        ${this.renderNephrolithometryHtml(nephro)}
        ${this.renderStonesTableHtml(stones)}
      </div>

      <div class="case-detail-grid">
        <!-- Audit Trail Timeline -->
        <div class="section-container" style="margin-bottom: 0;">
          <div class="section-title" style="margin-bottom: 12px;">Clinical Audit Trail Timeline</div>
          <div class="timeline-list">
            ${auditEvents.map(ev => `
              <div class="timeline-item">
                <div class="timeline-dot"></div>
                <div class="timeline-body">
                  <div class="timeline-header">
                    <strong>${escapeHtml(ev.event || ev.action || 'EVENT')}</strong>
                    <span>${escapeHtml(this.formatTimestamp(ev.timestamp || ev.created_at))}</span>
                  </div>
                  <div class="timeline-meta">${escapeHtml(ev.detail || ev.actor || '')}</div>
                </div>
              </div>
            `).join('')}
          </div>
        </div>

        <!-- Cryptographic Provenance Manifest -->
        <div class="section-container" style="margin-bottom: 0;">
          <div class="section-header" style="margin-bottom: 12px;">
            <div class="section-title">Cryptographic SHA-256 Provenance</div>
            <button type="button" class="btn btn-xs" id="btn-copy-provenance" ${provenance ? '' : 'disabled'}>Copy Manifest</button>
          </div>
          <div id="case-detail-provenance">
            ${this.renderProvenanceHtml(provenance)}
          </div>
        </div>
      </div>
    `;
  }

  renderQualityHtml(quality) {
    if (!quality) {
      return `<p style="font-size: 12px; color: var(--text-secondary);">Quality report not generated yet. Run preoperative planning to evaluate slice spacing, thickness, and gantry tilt.</p>`;
    }
    const warnings = Array.isArray(quality.warnings) ? quality.warnings : [];
    const errors = Array.isArray(quality.critical_errors)
      ? quality.critical_errors
      : (Array.isArray(quality.rejection_reasons) ? quality.rejection_reasons : []);
    const sliceThickness = quality.slice_thickness_mm ?? quality.mean_slice_thickness_mm;
    const sliceSpacing = quality.slice_spacing_mm ?? quality.mean_inter_slice_spacing_mm;
    const pixelSpacing = Array.isArray(quality.pixel_spacing_mm) && quality.pixel_spacing_mm.length >= 2
      ? `${Number(quality.pixel_spacing_mm[0]).toFixed(2)} × ${Number(quality.pixel_spacing_mm[1]).toFixed(2)} mm`
      : null;

    return `
      <div style="display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; font-size: 12px;">
        <div>Quality Tier: <strong>${escapeHtml(String(quality.overall_quality_tier || (quality.is_helical ? 'HELICAL' : 'EVALUATED')))}</strong></div>
        <div>${quality.slice_count != null ? 'Slices:' : 'Resolution Score:'} <strong>${quality.slice_count != null ? escapeHtml(String(quality.slice_count)) : (typeof quality.resolution_score === 'number' ? quality.resolution_score.toFixed(2) : '--')}</strong></div>
        <div>Slice Thickness: <strong>${typeof sliceThickness === 'number' ? sliceThickness.toFixed(2) : '--'} mm</strong></div>
        <div>Inter-Slice Spacing: <strong>${typeof sliceSpacing === 'number' ? sliceSpacing.toFixed(2) : '--'} mm</strong></div>
        ${pixelSpacing ? `<div>Pixel Spacing: <strong>${escapeHtml(pixelSpacing)}</strong></div>` : `<div>Gantry Tilt: <strong>${typeof quality.gantry_tilt_degrees === 'number' ? quality.gantry_tilt_degrees.toFixed(1) : '--'}°</strong></div>`}
        ${quality.geometry_score != null ? `<div>Geometry Score: <strong>${Number(quality.geometry_score).toFixed(2)}</strong></div>` : `<div>Spacing StdDev: <strong>${typeof quality.slice_spacing_std_mm === 'number' ? quality.slice_spacing_std_mm.toFixed(3) : '--'} mm</strong></div>`}
      </div>
      ${warnings.length ? `<div class="case-alert-note warn">${warnings.map(w => escapeHtml(w)).join('<br>')}</div>` : ''}
      ${errors.length ? `<div class="case-alert-note err">${errors.map(e => escapeHtml(e)).join('<br>')}</div>` : ''}
    `;
  }

  renderNephrolithometryHtml(nephro) {
    if (!nephro) {
      return `<p style="font-size: 12px; color: var(--text-secondary); margin-bottom: 12px;">Nephrolithometry scores will populate once stone segmentation and candidate tracts are computed.</p>`;
    }
    const guys = nephro.guys_stone_score || {};
    const stone = nephro.stone_nephrolithometry || {};
    return `
      <div style="display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; margin-bottom: 14px;">
        <div class="metric-card" style="padding: 12px;">
          <div class="metric-title">Guy's Stone Score</div>
          <div class="metric-value" style="font-size: 20px; color: var(--accent-cyan);">${escapeHtml(guys.grade || '--')}</div>
          <div class="metric-sub">${escapeHtml(guys.description || guys.clinical_note || 'Descriptive anatomical complexity tier')}</div>
        </div>
        <div class="metric-card" style="padding: 12px;">
          <div class="metric-title">S.T.O.N.E. Score (5–13)</div>
          <div class="metric-value" style="font-size: 20px; color: var(--accent-teal);">${escapeHtml(String(stone.total_score ?? '--'))} <span style="font-size: 12px; color: var(--text-secondary);">(${escapeHtml(stone.complexity_tier || '--')})</span></div>
          <div class="metric-sub">S:${escapeHtml(String(stone.size_points ?? '-'))} · T:${escapeHtml(String(stone.tract_length_points ?? '-'))} · O:${escapeHtml(String(stone.obstruction_points ?? '-'))} · N:${escapeHtml(String(stone.number_calyces_points ?? '-'))} · E:${escapeHtml(String(stone.essence_points ?? '-'))}</div>
        </div>
      </div>
    `;
  }

  renderStonesTableHtml(stones) {
    if (!stones.length) {
      return `<p style="font-size: 12px; color: var(--text-secondary);">No segmented calculi metrics recorded yet.</p>`;
    }
    return `
      <table class="comparison-matrix-table" style="width: 100%;">
        <thead>
          <tr>
            <th>Stone ID</th>
            <th>Max Feret (mm)</th>
            <th>Volume (mm³)</th>
            <th>Mean / Peak HU</th>
            <th>Inferred Composition</th>
          </tr>
        </thead>
        <tbody>
          ${stones.map(s => `
            <tr>
              <td><strong>#${escapeHtml(String(s.stone_id))}</strong></td>
              <td>${Number(s.max_feret_diameter_mm || 0).toFixed(1)}</td>
              <td>${Number(s.volume_mm3 || 0).toFixed(1)}</td>
              <td>${Math.round(Number(s.mean_hu || 0))} / ${Math.round(Number(s.peak_hu || 0))} HU</td>
              <td>${escapeHtml(s.composition_inference || 'Unclassified')}</td>
            </tr>
          `).join('')}
        </tbody>
      </table>
    `;
  }

  renderProvenanceHtml(prov) {
    if (!prov) {
      return `<p style="font-size: 12px; color: var(--text-secondary);">Provenance manifest is generated once preoperative planning runs.</p>`;
    }
    const generatedAt = prov.analysis_timestamp || prov.acquisition_timestamp || prov.timestamp_utc || prov.created_at;
    const provHash = prov.provenance_hash_sha256 || prov.output_plan_sha256 || prov.plan_sha256 || 'N/A';
    return `
      <div class="provenance-kv-list">
        <div><span>Software Version:</span> <code>${escapeHtml(prov.software_version || 'AcuCalyx')}</code></div>
        <div><span>Analysis Timestamp:</span> <code>${escapeHtml(this.formatTimestamp(generatedAt))}</code></div>
        ${prov.study_instance_uid ? `<div><span>Study UID:</span> <code class="sha-code">${escapeHtml(prov.study_instance_uid)}</code></div>` : ''}
        ${prov.series_instance_uid ? `<div><span>Series UID:</span> <code class="sha-code">${escapeHtml(prov.series_instance_uid)}</code></div>` : ''}
        ${prov.patient_position_tag ? `<div><span>Patient Position Tag:</span> <code>${escapeHtml(prov.patient_position_tag)}</code></div>` : ''}
        <div><span>Input Data SHA-256:</span> <code class="sha-code">${escapeHtml(prov.input_data_sha256 || 'N/A')}</code></div>
        <div><span>Config SHA-256:</span> <code class="sha-code">${escapeHtml(prov.configuration_sha256 || 'N/A')}</code></div>
        <div><span>Provenance / Plan SHA-256:</span> <code class="sha-code">${escapeHtml(provHash)}</code></div>
      </div>
    `;
  }

  _formatAuditEvent(ev) {
    if (!ev || typeof ev !== 'object') {
      return { event: 'EVENT', timestamp: '', detail: '' };
    }
    const action = ev.event || ev.action || 'EVENT';
    const ts = ev.timestamp || ev.created_at || '';
    const parts = [];
    if (ev.user) parts.push(`By: ${ev.user}`);
    if (ev.detail) parts.push(String(ev.detail));
    if (ev.details && typeof ev.details === 'object') {
      const summaryPairs = Object.entries(ev.details)
        .filter(([, v]) => v !== null && v !== undefined && v !== '')
        .slice(0, 4)
        .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(', ') : (typeof v === 'object' ? JSON.stringify(v) : v)}`);
      if (summaryPairs.length) parts.push(summaryPairs.join(' · '));
    }
    if (ev.entry_hash) parts.push(`Hash: ${String(ev.entry_hash).slice(0, 12)}…`);
    return {
      event: action,
      timestamp: ts,
      detail: parts.join(' | ') || ev.actor || ''
    };
  }

  resolveAuditEvents(meta, auditData, provenance) {
    const rawList = Array.isArray(auditData?.events)
      ? auditData.events
      : (Array.isArray(auditData) ? auditData : []);
    if (rawList.length > 0) {
      return rawList.map((ev) => this._formatAuditEvent(ev));
    }

    const derived = [];
    if (meta.created_at) {
      derived.push({
        event: 'CASE_INGESTED',
        timestamp: meta.created_at,
        detail: `Case initialized for ${meta.owner_doctor_name || 'assigned attending'}`
      });
    }
    if (meta.laterality_confirmation?.verified_at) {
      derived.push({
        event: 'LATERALITY_CONFIRMED (U1)',
        timestamp: meta.laterality_confirmation.verified_at,
        detail: `Confirmed ${meta.laterality_confirmation.confirmed_side || meta.target_side} kidney by ${meta.laterality_confirmation.verified_by_doctor_name || 'clinician'}`
      });
    }
    if (meta.surgical_position_confirmation?.confirmed_at) {
      derived.push({
        event: 'POSITION_CONFIRMED (U2)',
        timestamp: meta.surgical_position_confirmation.confirmed_at,
        detail: `Pose: ${meta.surgical_position_confirmation.operative_position || 'PRONE_STANDARD'}`
      });
    }
    const provTs = provenance?.analysis_timestamp || provenance?.timestamp_utc;
    if (provTs) {
      derived.push({
        event: 'PLAN_PROVENANCE_SEALED',
        timestamp: provTs,
        detail: `SHA-256 ${(provenance.provenance_hash_sha256 || provenance.input_data_sha256 || '').slice(0, 12)}...`
      });
    }
    if (meta.updated_at && meta.updated_at !== meta.created_at) {
      derived.push({
        event: `CASE_STATE_${meta.state || 'UPDATED'}`,
        timestamp: meta.updated_at,
        detail: meta.clinical_notice || 'Case status updated'
      });
    }
    return derived.length ? derived : [{ event: 'CASE_REGISTERED', timestamp: new Date().toISOString(), detail: 'Awaiting downstream audit events' }];
  }

  formatTimestamp(iso) {
    if (!iso) return '--';
    try {
      return new Date(iso).toLocaleString();
    } catch (_) {
      return String(iso);
    }
  }

  wireActions(meta) {
    const caseId = meta.case_id;

    document.getElementById('btn-case-back')?.addEventListener('click', () => {
      window.portalNavigateTo('cases');
    });

    document.getElementById('btn-case-open-cockpit')?.addEventListener('click', async () => {
      await window.portalSelectCaseAndRehearse(caseId);
    });

    document.getElementById('btn-case-open-workbench')?.addEventListener('click', async () => {
      if (typeof window.selectCase === 'function') {
        await window.selectCase(caseId);
      }
      window.portalNavigateTo('workbench');
    });

    document.getElementById('btn-case-verify-u1')?.addEventListener('click', async () => {
      try {
        await caseService.getCaseStatus(caseId);
      } catch (_) {}
      if (typeof window.openLateralityModal === 'function') {
        window.openLateralityModal();
      } else if (typeof window.openModal === 'function') {
        window.openModal('modal-laterality');
      } else {
        const modal = document.getElementById('modal-laterality');
        if (modal) modal.style.display = 'flex';
      }
    });

    document.getElementById('btn-case-verify-u2')?.addEventListener('click', async () => {
      try {
        await caseService.getCaseStatus(caseId);
      } catch (_) {}
      if (typeof window.openPositionConfirmModal === 'function') {
        window.openPositionConfirmModal();
      } else if (typeof window.openModal === 'function') {
        window.openModal('modal-position-confirm');
      } else {
        const modal = document.getElementById('modal-position-confirm');
        if (modal) modal.style.display = 'flex';
      }
    });

    document.getElementById('btn-copy-provenance')?.addEventListener('click', async () => {
      if (!this.lastProvenance) return;
      try {
        await navigator.clipboard.writeText(JSON.stringify(this.lastProvenance, null, 2));
        showToast('SHA-256 provenance manifest copied to clipboard.', 'success');
      } catch (_) {
        showToast('Provenance manifest displayed inline.', 'info');
      }
    });

    // Delete Case inline confirmation
    const deleteConfirmBox = document.getElementById('case-delete-confirm-box');
    document.getElementById('btn-delete-case-trigger')?.addEventListener('click', () => {
      if (deleteConfirmBox) deleteConfirmBox.style.display = 'block';
    });
    document.getElementById('btn-cancel-delete-case')?.addEventListener('click', () => {
      if (deleteConfirmBox) deleteConfirmBox.style.display = 'none';
    });
    document.getElementById('btn-confirm-delete-case')?.addEventListener('click', async () => {
      const btn = document.getElementById('btn-confirm-delete-case');
      if (btn) btn.disabled = true;
      try {
        await caseService.deleteCase(caseId);
        if (window.__acucalyxApp?.topbar) {
          await window.__acucalyxApp.topbar.populateCaseList();
        }
        const remainingSelect = document.getElementById('case-select');
        if (!remainingSelect || !remainingSelect.value) {
          caseService.clearSelection();
          window.__acucalyxApp?.sidebar?.clearActiveCase();
        }
        showToast(`Case ${caseId} deleted.`, 'success');
        window.portalNavigateTo('cases');
      } catch (err) {
        showToast(`Delete unavailable: ${err.message}`, 'warning', 4500);
        if (btn) btn.disabled = false;
      }
    });

    // Edit Form (PATCH /api/cases/{id})
    document.getElementById('case-edit-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const feedback = document.getElementById('case-edit-feedback');
      const saveBtn = document.getElementById('btn-save-case-meta');
      if (feedback) feedback.style.display = 'none';
      if (saveBtn) saveBtn.disabled = true;

      const ageVal = document.getElementById('case-edit-age')?.value;
      const payload = {
        patient_id: document.getElementById('case-edit-patient-id')?.value?.trim() || null,
        patient_age: ageVal !== '' && ageVal != null ? Number(ageVal) : null,
        patient_sex: document.getElementById('case-edit-sex')?.value || null,
        target_side: document.getElementById('case-edit-side')?.value || 'left',
        scheduled_procedure_date: document.getElementById('case-edit-date')?.value || null,
        clinical_indication: document.getElementById('case-edit-indication')?.value?.trim() || ''
      };

      try {
        await caseService.updateCase(caseId, payload);
        showToast(`Case ${caseId} metadata updated.`, 'success');
        await this.mount({ caseId });
      } catch (err) {
        if (feedback) {
          feedback.textContent = `Could not persist metadata update (${err.message}).`;
          feedback.style.display = 'block';
        }
        showToast(`Update unavailable: ${err.message}`, 'warning', 4000);
      } finally {
        if (saveBtn) saveBtn.disabled = false;
      }
    });
  }
}
