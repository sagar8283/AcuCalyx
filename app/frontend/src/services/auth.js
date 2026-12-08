/**
 * Doctor Authentication & Patient Privacy Isolation Service
 * Governed by HIPAA Privacy Rule (45 CFR § 164.502).
 */

const AUTH_STORAGE_KEY = 'acucalyx_doctor_auth';

class AuthService {
  constructor() {
    this.currentDoctor = null;
    this.token = null;
    this.listeners = new Set();
    this.init();
  }

  init() {
    this.currentDoctor = null;
    this.token = null;
    try {
      const stored = localStorage.getItem(AUTH_STORAGE_KEY);
      if (stored) {
        const parsed = JSON.parse(stored);
        if (parsed?.doctor && parsed?.token && parsed.token !== 'DEMO_DEFAULT_TOKEN') {
          this.currentDoctor = parsed.doctor;
          this.token = parsed.token;
        } else {
          localStorage.removeItem(AUTH_STORAGE_KEY);
        }
      }
    } catch (e) {
      console.warn('Failed to parse doctor session from localStorage:', e);
      try {
        localStorage.removeItem(AUTH_STORAGE_KEY);
      } catch (_) {}
    }
  }

  subscribe(callback) {
    this.listeners.add(callback);
    callback(this.currentDoctor);
    return () => this.listeners.delete(callback);
  }

  notify() {
    this.listeners.forEach(cb => cb(this.currentDoctor));
  }

  isAuthenticated() {
    return Boolean(this.currentDoctor && this.getToken());
  }

  getToken() {
    return (this.token && this.token !== 'DEMO_DEFAULT_TOKEN') ? this.token : null;
  }

  getCurrentDoctor() {
    return this.currentDoctor;
  }

  _setSession(doctor, token) {
    this.currentDoctor = doctor;
    this.token = token;
    localStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify({
      doctor: this.currentDoctor,
      token: this.token
    }));
    this.notify();
    window.dispatchEvent(new CustomEvent('acucalyx:doctor-changed', { detail: this.currentDoctor }));
  }

  _clearSession() {
    try {
      localStorage.removeItem(AUTH_STORAGE_KEY);
    } catch (_) {}
    this.currentDoctor = null;
    this.token = null;
    this.notify();
  }

  async _extractErrorMessage(res, fallback) {
    try {
      const err = await res.json();
      if (Array.isArray(err.detail)) {
        return err.detail.map(d => d.msg || d.message || JSON.stringify(d)).join('; ');
      }
      return err.detail || err.message || fallback;
    } catch (_) {
      return res.statusText || fallback;
    }
  }

  async login(username, password) {
    const res = await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password })
    });
    if (!res.ok) {
      throw new Error(await this._extractErrorMessage(res, 'Login failed'));
    }
    const data = await res.json();
    this._setSession(data.doctor, data.access_token);
    return this.currentDoctor;
  }

  async register(payload) {
    const res = await fetch('/api/auth/register', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    if (!res.ok) {
      throw new Error(await this._extractErrorMessage(res, 'Registration failed'));
    }
    const data = await res.json();
    this._setSession(data.doctor, data.access_token);
    return this.currentDoctor;
  }

  async listDemoProfiles() {
    if (this._demoProfilesCache !== undefined) {
      return this._demoProfilesCache;
    }
    try {
      const res = await fetch('/api/auth/demo-profiles');
      if (res.status === 403 || res.status === 404) {
        this._demoProfilesCache = [];
        return [];
      }
      if (!res.ok) {
        throw new Error(await this._extractErrorMessage(res, 'Could not load demo profiles'));
      }
      const profiles = await res.json();
      this._demoProfilesCache = Array.isArray(profiles) ? profiles : [];
      return this._demoProfilesCache;
    } catch (err) {
      console.warn('Demo profile discovery unavailable:', err);
      return [];
    }
  }

  async loginDemoDoctor(username) {
    const res = await fetch('/api/auth/demo-login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username })
    });
    if (res.status === 403 || res.status === 404) {
      const err = new Error('Sandbox demo login is disabled in production mode — please use Sign In with your credentials.');
      err.status = res.status;
      err.code = 'DEMO_DISABLED';
      throw err;
    }
    if (!res.ok) {
      const err = new Error(await this._extractErrorMessage(res, 'Demo sign-in failed'));
      err.status = res.status;
      throw err;
    }
    const data = await res.json();
    this._setSession(data.doctor, data.access_token);
    return this.currentDoctor;
  }

  async listDoctors() {
    const token = this.getToken();
    const headers = { 'Content-Type': 'application/json' };
    if (token) {
      headers['Authorization'] = `Bearer ${token}`;
    }
    const res = await fetch('/api/auth/doctors', { method: 'GET', headers });
    if (res.status === 401 || res.status === 403) {
      window.dispatchEvent(new CustomEvent('acucalyx:auth-required', {
        detail: { status: res.status, url: '/api/auth/doctors', message: `Authentication required (${res.status})` }
      }));
      throw new Error(await this._extractErrorMessage(res, 'Could not load clinical team directory'));
    }
    if (!res.ok) {
      throw new Error(await this._extractErrorMessage(res, 'Could not load clinical team directory'));
    }
    return res.json();
  }

  async logout({ redirect = true } = {}) {
    const token = this.getToken();
    try {
      const headers = {};
      if (token) {
        headers['Authorization'] = `Bearer ${token}`;
      }
      await fetch('/api/auth/logout', { method: 'POST', headers });
    } catch (e) {
      console.warn('Logout request warning:', e);
    } finally {
      this._clearSession();
      window.dispatchEvent(new CustomEvent('acucalyx:doctor-changed', { detail: null }));
      if (redirect && !window.__acucalyxRouterActive) {
        window.location.hash = '#/landing';
      }
    }
  }
}

export const authService = new AuthService();

if (typeof window !== 'undefined') {
  window.__acucalyxAuthService = authService;
}
