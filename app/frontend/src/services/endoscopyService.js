/**
 * M15 Endoscopic Reachability & Caliber Analysis Service
 */

import { api } from './api.js';

class EndoscopyService {
  async listInstruments(caseId) {
    return api.get(`/api/cases/${caseId}/endoscopy/instruments`);
  }

  async getTrajectoryReachability(caseId, candidateId, demoMode = false) {
    const q = demoMode ? '?demo_mode=true' : '';
    return api.get(`/api/cases/${caseId}/endoscopy/${candidateId}/reachability${q}`);
  }

  async getStoneCoverage(caseId, candidateId, demoMode = false) {
    const q = demoMode ? '?demo_mode=true' : '';
    return api.get(`/api/cases/${caseId}/endoscopy/${candidateId}/stone-coverage${q}`);
  }

  async getAccessCaliberProfiles(caseId, candidateId, demoMode = false) {
    const q = demoMode ? '?demo_mode=true' : '';
    return api.get(`/api/cases/${caseId}/endoscopy/${candidateId}/access-caliber-profiles${q}`);
  }

  async getValidationGateReport(caseId) {
    return api.get(`/api/cases/${caseId}/endoscopy/validation-gate`);
  }
}

export const endoscopyService = new EndoscopyService();
