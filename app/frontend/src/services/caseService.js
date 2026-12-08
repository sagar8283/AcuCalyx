/**
 * Clinical Case & Patient Management Service
 * Provides case fetching, creation, planning invocation, and candidate selection.
 */

import { api } from './api.js';

class CaseService {
  constructor() {
    this.currentCaseId = null;
    this.currentMeta = null;
    this.currentCandidates = [];
    this.currentSelectedCandidateId = null;
    this.listeners = new Set();
  }

  resetSession() {
    this.currentCaseId = null;
    this.currentMeta = null;
    this.currentCandidates = [];
    this.currentSelectedCandidateId = null;
    if (typeof window !== 'undefined') {
      window.currentCaseId = null;
      window.currentCaseMeta = null;
      window.currentCandidates = [];
      window.selectedCandidateId = null;
      window.activeTrajectoryId = null;
    }
    this.notify('case_cleared', null);
  }

  clearSelection() {
    this.resetSession();
  }

  subscribe(callback) {
    this.listeners.add(callback);
    return () => this.listeners.delete(callback);
  }

  notify(event, payload) {
    this.listeners.forEach(cb => cb(event, payload));
  }

  async listCases(allCases = false) {
    const query = allCases ? '?all_cases=true' : '';
    const cases = await api.get(`/api/cases${query}`);
    return cases;
  }

  async createDemoCase() {
    const result = await api.post('/api/cases/demo');
    this.notify('case_created', result);
    return result;
  }

  async uploadCase(file, targetSide = 'left') {
    const formData = new FormData();
    formData.append('file', file);
    const result = await api.postFormData(`/api/cases/upload?target_side=${targetSide}`, formData);
    this.notify('case_uploaded', result);
    return result;
  }

  async getCaseStatus(caseId) {
    const switchedCase = this.currentCaseId !== caseId;
    const status = await api.get(`/api/cases/${caseId}/status`);
    this.currentCaseId = caseId;
    window.currentCaseId = caseId;
    this.currentMeta = status;
    window.currentCaseMeta = status;
    if (switchedCase) {
      this.currentCandidates = [];
      this.currentSelectedCandidateId = status.active_candidate_id || null;
      if (typeof window !== 'undefined') {
        window.currentCandidates = [];
        window.selectedCandidateId = this.currentSelectedCandidateId;
        window.activeTrajectoryId = this.currentSelectedCandidateId;
      }
    } else if (status.active_candidate_id) {
      this.currentSelectedCandidateId = status.active_candidate_id;
    }
    this.notify('case_selected', status);
    return status;
  }

  async runPlanning(caseId, targetSide = 'left', coarseStepMm = 15.0, options = {}) {
    const payload = {
      target_side: targetSide,
      coarse_step_mm: coarseStepMm,
      allow_fallback_segmentation: options.allow_fallback_segmentation || false
    };
    if (options.segmentation_method) {
      payload.segmentation_method = options.segmentation_method;
    }
    const result = await api.post(`/api/cases/${caseId}/plan`, payload);
    this.notify('plan_generated', result);
    return result;
  }

  async selectTrajectory(caseId, candidateId, rationale = '') {
    const result = await api.post(`/api/cases/${caseId}/select`, {
      candidate_id: candidateId,
      clinician_id: 'Attending_Surgeon',
      clinical_rationale: rationale || 'Optimal calyx infundibular access with minimal deflection.'
    });
    this.notify('trajectory_selected', { candidateId, result });
    return result;
  }

  async getComparisonMatrix(caseId) {
    return api.get(`/api/cases/${caseId}/candidates/comparison-matrix`);
  }

  async getCaseProvenance(caseId) {
    return api.get(`/api/cases/${encodeURIComponent(caseId)}/provenance`);
  }

  async getQuality(caseId) {
    return api.get(`/api/cases/${encodeURIComponent(caseId)}/quality`);
  }

  async getStones(caseId) {
    return api.get(`/api/cases/${encodeURIComponent(caseId)}/stones`);
  }

  async getNephrolithometry(caseId) {
    return api.get(`/api/cases/${encodeURIComponent(caseId)}/nephrolithometry`);
  }

  async updateCase(caseId, payload) {
    const res = await api.patch(`/api/cases/${encodeURIComponent(caseId)}`, payload);
    if (this.currentCaseId === caseId) {
      this.currentMeta = res;
      if (typeof window !== 'undefined') window.currentCaseMeta = res;
    }
    this.notify('case_updated', res);
    return res;
  }

  async deleteCase(caseId) {
    const res = await api.delete(`/api/cases/${encodeURIComponent(caseId)}`);
    if (this.currentCaseId === caseId) {
      this.clearSelection();
    } else {
      this.notify('case_deleted', { case_id: caseId });
    }
    return res;
  }

  async getAuditTrail(caseId) {
    return api.get(`/api/cases/${encodeURIComponent(caseId)}/audit-trail`);
  }
}

export const caseService = new CaseService();
