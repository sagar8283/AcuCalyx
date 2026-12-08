/**
 * Centralized Network, Theme, Preferences & Legacy Global Bridge Utilities
 * Consolidates fetch auth interception, authenticated media blob loading,
 * theme switching, and legacy window.* hooks cleanly inside ES modules.
 */

const AUTH_STORAGE_KEY = 'acucalyx_doctor_auth';
const THEME_STORAGE_KEY = 'acucalyx_theme';
const PREFS_STORAGE_KEY = 'acucalyx_user_preferences';

export const DEFAULT_PREFERENCES = {
  defaultCarm: 'philips_zenition_70',
  defaultUsProbe: 'CURV_C5_2',
  theme: 'hybrid'
};

export function getUserPreferences() {
  try {
    const raw = localStorage.getItem(PREFS_STORAGE_KEY);
    const themeFallback = localStorage.getItem(THEME_STORAGE_KEY) || DEFAULT_PREFERENCES.theme;
    if (!raw) return { ...DEFAULT_PREFERENCES, theme: themeFallback };
    const parsed = JSON.parse(raw);
    return {
      ...DEFAULT_PREFERENCES,
      theme: themeFallback,
      ...(parsed && typeof parsed === 'object' ? parsed : {})
    };
  } catch (_) {
    return { ...DEFAULT_PREFERENCES };
  }
}

export function saveUserPreferences(partial = {}) {
  const merged = { ...getUserPreferences(), ...partial };
  try {
    localStorage.setItem(PREFS_STORAGE_KEY, JSON.stringify(merged));
    if (merged.theme) {
      localStorage.setItem(THEME_STORAGE_KEY, merged.theme);
    }
  } catch (_) {}
  window.__acucalyxPreferences = merged;
  applyHardwareDefaultsToDom(merged);
  return merged;
}

export function applyHardwareDefaultsToDom(prefs = getUserPreferences()) {
  const usProbeEl = document.getElementById('us-probe-select');
  if (usProbeEl && prefs.defaultUsProbe) {
    const exists = Array.from(usProbeEl.options).some(o => o.value === prefs.defaultUsProbe);
    if (exists) usProbeEl.value = prefs.defaultUsProbe;
  }
}

export function applyAppTheme(theme = 'hybrid') {
  const validTheme = ['hybrid', 'light', 'dark'].includes(theme) ? theme : 'hybrid';
  document.documentElement.setAttribute('data-theme', validTheme);
  const topSel = document.getElementById('theme-select');
  if (topSel && topSel.value !== validTheme) topSel.value = validTheme;
  const settingsSel = document.getElementById('settings-theme-select');
  if (settingsSel && settingsSel.value !== validTheme) settingsSel.value = validTheme;
  try {
    localStorage.setItem(THEME_STORAGE_KEY, validTheme);
    const currentPrefs = getUserPreferences();
    if (currentPrefs.theme !== validTheme) {
      localStorage.setItem(PREFS_STORAGE_KEY, JSON.stringify({ ...currentPrefs, theme: validTheme }));
    }
  } catch (_) {}
  if (window.viewer3d && typeof window.viewer3d.setTheme === 'function') {
    window.viewer3d.setTheme(validTheme);
  }
}

export function installAuthenticatedFetchInterceptor() {
  if (typeof window === 'undefined' || window.__acucalyxAuthFetchInstalled) return;
  window.__acucalyxAuthFetchInstalled = true;
  const nativeFetch = window.fetch.bind(window);

  window.fetch = function (input, init) {
    let url = '';
    try {
      url = typeof input === 'string' ? input : (input && input.url ? input.url : '');
      if (url && (url.startsWith('/api') || url.includes('/api/'))) {
        init = init ? { ...init } : {};
        let headers = init.headers;
        let hasAuth = false;
        if (headers instanceof Headers) {
          hasAuth = headers.has('Authorization') || headers.has('authorization');
        } else if (headers && typeof headers === 'object') {
          hasAuth = Boolean(headers['Authorization'] || headers['authorization']);
        } else if (!headers) {
          headers = {};
          init.headers = headers;
        }
        if (!hasAuth) {
          const authRaw = localStorage.getItem(AUTH_STORAGE_KEY);
          if (authRaw) {
            const parsed = JSON.parse(authRaw);
            if (parsed?.token && parsed.token !== 'DEMO_DEFAULT_TOKEN') {
              if (headers instanceof Headers) {
                headers.set('Authorization', `Bearer ${parsed.token}`);
              } else {
                headers['Authorization'] = `Bearer ${parsed.token}`;
              }
            }
          }
        }
      }
    } catch (err) {
      console.warn('Auth fetch interceptor warning:', err);
    }

    const fetchPromise = nativeFetch(input, init);
    try {
      if (url && (url.startsWith('/api') || url.includes('/api/')) && !url.includes('/api/auth/')) {
        return fetchPromise.then((res) => {
          if (res && (res.status === 401 || res.status === 403)) {
            window.dispatchEvent(new CustomEvent('acucalyx:auth-required', {
              detail: { status: res.status, url, message: `Authentication required (${res.status})` }
            }));
          }
          return res;
        });
      }
    } catch (_) {}
    return fetchPromise;
  };
}

export async function fetchAuthenticatedBlobUrl(url, prevTarget = null) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const blob = await res.blob();
  if (prevTarget && prevTarget._prevBlobUrl) {
    URL.revokeObjectURL(prevTarget._prevBlobUrl);
  }
  const blobUrl = URL.createObjectURL(blob);
  if (prevTarget) prevTarget._prevBlobUrl = blobUrl;
  return blobUrl;
}

export async function setAuthenticatedMediaSrc(imgEl, url, { onSuccess, onError } = {}) {
  if (!imgEl) return;
  try {
    const blobUrl = await fetchAuthenticatedBlobUrl(url, imgEl);
    imgEl.src = blobUrl;
    if (typeof onSuccess === 'function') onSuccess(imgEl, blobUrl);
  } catch (err) {
    if (typeof onError === 'function') onError(imgEl, err);
  }
}

export function registerGlobalBridges({ authService, learningService, router, showToast, openModal, closeModal }) {
  window.__acucalyxModularStartup = true;
  window.__acucalyxPreferences = getUserPreferences();

  window.applyAppTheme = applyAppTheme;
  applyAppTheme(window.__acucalyxPreferences.theme);
  applyHardwareDefaultsToDom(window.__acucalyxPreferences);

  window.fetchAuthenticatedBlobUrl = fetchAuthenticatedBlobUrl;
  window.setAuthenticatedMediaSrc = setAuthenticatedMediaSrc;

  window.portalNavigateTo = (routeName) => {
    if (router) {
      router.navigate(routeName);
    } else {
      window.location.hash = `#/${routeName}`;
    }
  };

  window.portalOpenLogin = (tab = 'demo') => {
    if (typeof window.openAuthExperience === 'function') {
      window.openAuthExperience(tab);
      return;
    }
    const slot = document.getElementById('auth-modal-slot');
    if (!slot || slot.children.length === 0) {
      window.portalNavigateTo('login');
      return;
    }
    openModal?.('modal-doctor-login');
  };

  window.portalCloseLogin = () => {
    closeModal?.('modal-doctor-login');
  };

  window.portalLogout = async () => {
    await authService.logout({ redirect: true });
  };

  window.portalSwitchDoctor = async (username, password) => {
    if (window.__acucalyxApp?.doctorModal) {
      await window.__acucalyxApp.doctorModal.switchDoctor(username, password);
    }
  };

  window.portalTrainLocalFL = async () => {
    const btn = document.getElementById('btn-train-fl-local');
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Computing Local DP-SGD Gradients...';
    }
    try {
      const data = await learningService.trainLocal();
      showToast?.(`Differentially Private update committed! Proof: ${data.privacy_proof_hash}`, 'success');
      if (router?.currentRoute === 'learning') {
        router.handleHashChange(true);
      }
    } catch (err) {
      showToast?.(`Training error: ${err.message}`, 'error');
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.innerHTML = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg> <span>Train Local Model & Contribute Differential Privacy Update</span>';
      }
    }
  };

  window.loadEndoscopyReachabilityData = async (caseId, candidateId) => {
    if (router?.routes?.cockpit) {
      return router.routes.cockpit.loadEndoscopyData(caseId, candidateId);
    }
  };
}
