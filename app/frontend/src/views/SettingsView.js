/**
 * Settings & Physician Profile View Component
 * Manages clinician credentials, persistent C-arm / US hardware preferences,
 * visual theme selection, and vault sign-out.
 */

import { authService } from '../services/auth.js';
import { applyAppTheme, getUserPreferences, saveUserPreferences } from '../utils/network.js';
import { showToast } from '../components/Toast.js';

export class SettingsView {
  constructor() {
    this.container = document.getElementById('view-settings');
    this._wired = false;
  }

  initControls() {
    if (this._wired) return;
    this._wired = true;

    const themeSel = document.getElementById('settings-theme-select');
    const carmSel = document.getElementById('settings-carm-select');
    const probeSel = document.getElementById('settings-us-probe-select');
    const saveBtn = document.getElementById('btn-save-settings-prefs');
    const signOutBtn = document.getElementById('btn-settings-signout');

    if (themeSel) {
      themeSel.addEventListener('change', (e) => {
        applyAppTheme(e.target.value);
      });
    }

    if (saveBtn) {
      saveBtn.addEventListener('click', () => {
        const nextPrefs = saveUserPreferences({
          defaultCarm: carmSel?.value || 'philips_zenition_70',
          defaultUsProbe: probeSel?.value || 'CURV_C5_2',
          theme: themeSel?.value || 'hybrid'
        });
        applyAppTheme(nextPrefs.theme);
        showToast('Operative hardware & display preferences saved.', 'success');
      });
    }

    if (signOutBtn) {
      signOutBtn.addEventListener('click', async () => {
        await authService.logout({ redirect: true });
      });
    }
  }

  mount() {
    this.initControls();

    const prefs = getUserPreferences();
    const themeSel = document.getElementById('settings-theme-select');
    const carmSel = document.getElementById('settings-carm-select');
    const probeSel = document.getElementById('settings-us-probe-select');
    if (themeSel) themeSel.value = prefs.theme;
    if (carmSel) carmSel.value = prefs.defaultCarm;
    if (probeSel) probeSel.value = prefs.defaultUsProbe;

    const doctor = authService.getCurrentDoctor();
    if (!doctor) return;

    const elName = document.getElementById('settings-doc-name');
    const elTitle = document.getElementById('settings-doc-title');
    const elDept = document.getElementById('settings-doc-dept');
    const elNpi = document.getElementById('settings-doc-npi');
    const elRole = document.getElementById('settings-doc-role');

    if (elName) elName.textContent = doctor.full_name;
    if (elTitle) elTitle.textContent = doctor.title;
    if (elDept) elDept.textContent = `${doctor.department} — ${doctor.institution}`;
    if (elNpi) elNpi.textContent = `NPI: ${doctor.npi}`;
    if (elRole) elRole.textContent = doctor.role;
  }
}
