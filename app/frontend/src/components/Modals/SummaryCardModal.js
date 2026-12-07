/**
 * 1-Page Preoperative Planning Summary Card Modal Component
 * Displays printable summary for OR timeout and surgeon verification.
 */

import { api } from '../../services/api.js';
import { caseService } from '../../services/caseService.js';
import { escapeHtml } from '../../utils/dom.js';
import { Modal } from './Modal.js';

export class SummaryCardModal {
  constructor() {
    this.modalId = 'modal-summary-card';
    this.innerId = 'summary-card-inner';
    this.init();
  }

  init() {
    this.boundOpen = () => this.open();
    // Expose global window methods for backward compatibility and test compliance
    window.openSummaryCard = this.boundOpen;
    window.printSummaryCard = () => this.print();
  }

  async open() {
    const caseId = caseService.currentCaseId || window.currentCaseId;

    if (!caseId) {
      if (typeof window.showToast === 'function') {
        window.showToast('Please load or select a patient case first.', 'warning');
      }
      return;
    }

    Modal.open(this.modalId);

    // Populate the rich structured clinical time-out document using real case metrics
    const meta = caseService.currentMeta || window.currentCaseMeta || {};
    const targetSide = (meta.target_side || window.currentVerifiedLaterality || 'left').toUpperCase();
    const candidates = caseService.currentCandidates || window.currentCandidates || meta.plan?.candidates || [];
    const activeCandId = meta.active_candidate_id || window.selectedCandidateId || candidates[0]?.candidate_id || null;
    const activeCand = (activeCandId ? candidates.find(c => (c.candidate_id || c.id) === activeCandId) : null) || candidates[0] || {};

    const elCase = document.getElementById('card-case-id');
    if (elCase) elCase.textContent = caseId;
    const elSide = document.getElementById('card-side');
    if (elSide) elSide.textContent = targetSide;
    const elModality = document.getElementById('card-modality');
    if (elModality) elModality.textContent = meta.modality || 'NCCT (Preop CT)';
    const elDate = document.getElementById('card-date');
    if (elDate) elDate.textContent = new Date().toISOString().replace('T', ' ').substring(0, 19) + ' UTC';

    const elCandId = document.getElementById('card-cand-id');
    if (elCandId) elCandId.textContent = activeCand.candidate_id || activeCandId || 'Not computed';
    const elRib = document.getElementById('card-rib-badge');
    if (elRib) elRib.textContent = activeCand.rib_relation || activeCand.access_rib_classification || 'Not computed';
    const elCalyx = document.getElementById('card-target-calyx');
    if (elCalyx) elCalyx.textContent = activeCand.target_calyx_name || activeCand.target_calyx || 'Not computed';
    const elDepth = document.getElementById('card-depth');
    if (elDepth) {
      const depthVal = activeCand.tract_length_mm?.value ?? (typeof activeCand.tract_length_mm === 'number' ? activeCand.tract_length_mm.toFixed(1) : null);
      elDepth.textContent = depthVal != null ? `${depthVal} mm` : 'Not computed';
    }
    const elCoronal = document.getElementById('card-coronal-angle');
    if (elCoronal) {
      const ang = activeCand.puncture_angle_coronal_deg?.value ?? activeCand.puncture_angle_coronal_deg ?? activeCand.carm_primary_angle_deg;
      elCoronal.textContent = typeof ang === 'number' ? `${ang.toFixed(1)}°` : 'Not computed';
    }
    const elSagittal = document.getElementById('card-sagittal-angle');
    if (elSagittal) {
      const ang = activeCand.puncture_angle_sagittal_deg?.value ?? activeCand.puncture_angle_sagittal_deg ?? activeCand.carm_secondary_angle_deg;
      elSagittal.textContent = typeof ang === 'number' ? `${ang.toFixed(1)}°` : 'Not computed';
    }

    // Populate stone burden profile and C-Arm projections from structured API data
    const stoneVol = document.getElementById('card-stone-volume');
    const stoneFeret = document.getElementById('card-stone-feret');
    const stoneHu = document.getElementById('card-stone-hu');
    const guysGrade = document.getElementById('card-guys-grade');

    // Initial DOM fallback if populated, otherwise Not computed (never fabricate clinical grades)
    const domVol = document.getElementById('info-stone-vol')?.textContent;
    const domFeret = document.getElementById('info-stone-feret')?.textContent;
    const domHu = document.getElementById('info-stone-hu')?.textContent;
    const domGrade = document.getElementById('info-guys-grade')?.textContent;

    if (stoneVol) stoneVol.textContent = (domVol && domVol !== '-- mm³') ? domVol : 'Not computed';
    if (stoneFeret) stoneFeret.textContent = (domFeret && domFeret !== '-- mm') ? domFeret : 'Not computed';
    if (stoneHu) stoneHu.textContent = (domHu && domHu !== '-- HU') ? domHu : 'Not computed';
    if (guysGrade) guysGrade.textContent = (domGrade && domGrade !== '--') ? domGrade : 'Not computed';

    // Fetch structured stone metrics via api.js
    api.get(`/api/cases/${caseId}/stones`)
      .then(stones => {
        if (stones && stones.length > 0) {
          const primary = stones[0];
          if (stoneVol && primary.volume_mm3 != null) stoneVol.textContent = `${primary.volume_mm3.toFixed(1)} mm³`;
          if (stoneFeret && primary.max_feret_diameter_mm != null) stoneFeret.textContent = `${primary.max_feret_diameter_mm.toFixed(1)} mm`;
          if (stoneHu && primary.mean_hu != null) stoneHu.textContent = `${Math.round(primary.mean_hu)} HU`;
        }
      })
      .catch(() => {});

    // Fetch real nephrolithometry (Guy's Stone Score) via api.js
    api.get(`/api/cases/${caseId}/nephrolithometry`)
      .then(neph => {
        if (guysGrade && neph?.guys_stone_score?.grade) {
          guysGrade.textContent = `GRADE ${neph.guys_stone_score.grade}`;
        }
      })
      .catch(() => {});

    // C-Arm projections fetched from fluoroscopy endpoint (never fabricate angles)
    const carmBe = document.getElementById('card-carm-be');
    const carmDv = document.getElementById('card-carm-dv');
    const domBe = document.getElementById('vp-be-angles')?.textContent;
    const domDv = document.getElementById('vp-dv-angles')?.textContent;
    if (carmBe) carmBe.textContent = activeCand.carm_bullseye_display || (domBe && domBe !== '--' ? domBe : 'Not computed');
    if (carmDv) carmDv.textContent = activeCand.carm_dv_display || (domDv && domDv !== '--' ? domDv : 'Not computed');

    if (activeCandId) {
      api.get(`/api/cases/${caseId}/fluoroscopy/${encodeURIComponent(activeCandId)}`)
        .then(fluoro => {
          const views = fluoro?.views;
          if (!views) return;
          if (carmBe && views.BULLS_EYE) {
            const axis = (views.BULLS_EYE.optical_axis_unit || []).map(v => Number(v).toFixed(2)).join(', ');
            carmBe.textContent = `Align ${Number(views.BULLS_EYE.alignment_angle_deg).toFixed(1)}° | Axis [${axis}]`;
          }
          if (carmDv && views.PROGRESSION) {
            carmDv.textContent = `2D Len ${Number(views.PROGRESSION.projected_needle_length_2d_mm).toFixed(1)} mm (90° Ortho)`;
          }
        })
        .catch(() => {});
    }

    // Populate Keyframe Previews using authenticated api.getBlob
    const axialImg = document.getElementById('card-axial-img');
    const coronalImg = document.getElementById('card-coronal-img');
    const t = Date.now();
    if (axialImg) {
      api.getBlob(`/api/cases/${caseId}/keyframes/axial_keyframe.png?t=${t}`)
        .then(blob => {
          if (this._axialObjectUrl) URL.revokeObjectURL(this._axialObjectUrl);
          this._axialObjectUrl = URL.createObjectURL(blob);
          axialImg.src = this._axialObjectUrl;
        })
        .catch(() => {});
    }
    if (coronalImg) {
      api.getBlob(`/api/cases/${caseId}/keyframes/coronal_keyframe.png?t=${t}`)
        .then(blob => {
          if (this._coronalObjectUrl) URL.revokeObjectURL(this._coronalObjectUrl);
          this._coronalObjectUrl = URL.createObjectURL(blob);
          coronalImg.src = this._coronalObjectUrl;
        })
        .catch(() => {});
    }

    // Populate comparison table inside summary card
    const tbody = document.getElementById('card-comparison-tbody');
    if (tbody) {
      tbody.innerHTML = '';
      try {
        const matrix = await caseService.getComparisonMatrix(caseId);
        const cardHash = document.getElementById('card-hash');
        if (cardHash) cardHash.textContent = matrix.provenance_hash || '--';

        (matrix.candidates || []).forEach(c => {
          const tr = document.createElement('tr');
          const isActive = (c.candidate_id === (matrix.active_candidate_id || activeCandId));
          if (isActive) tr.style.background = '#f0fdf4';
          tr.innerHTML = `
            <td style="padding: 4px 6px; border: 1px solid #cbd5e1; font-weight: ${isActive ? '800' : '500'};">${escapeHtml(c.candidate_id)} ${isActive ? '⭐' : ''}</td>
            <td style="padding: 4px 6px; border: 1px solid #cbd5e1;">${escapeHtml(c.target_calyx_name || c.target_calyx_id || '--')}</td>
            <td style="padding: 4px 6px; border: 1px solid #cbd5e1;">${c.tract_length_mm?.value ?? (typeof c.tract_length_mm === 'number' ? c.tract_length_mm.toFixed(1) : '--')} mm</td>
            <td style="padding: 4px 6px; border: 1px solid #cbd5e1; color: ${(c.colon_clearance?.value < 15) ? '#b45309' : '#0f172a'};">${c.colon_clearance?.value ?? '--'} mm</td>
            <td style="padding: 4px 6px; border: 1px solid #cbd5e1; color: ${(c.pleural_clearance?.value < 10) ? '#e11d48' : '#0f172a'};">${c.pleural_clearance?.value ?? '--'} mm</td>
            <td style="padding: 4px 6px; border: 1px solid #cbd5e1; font-weight: 600;">${c.rigid_accessible_stone_percent?.value ?? '--'}%</td>
            <td style="padding: 4px 6px; border: 1px solid #cbd5e1; font-size: 9.5px; color: #475569;">${escapeHtml(c.clinical_tradeoff_summary || '')}</td>
          `;
          tbody.appendChild(tr);
        });
      } catch (e) {
        tbody.innerHTML = `
          <tr>
            <td colspan="7" style="padding: 10px; text-align: center; color: #64748b; font-style: italic;">
              Candidate comparisons pending planning pipeline execution.
            </td>
          </tr>
        `;
      }
    }
  }

  print() {
    window.print();
  }
}
