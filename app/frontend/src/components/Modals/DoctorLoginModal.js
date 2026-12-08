/**
 * Unified 3-Tab Clinical Authentication Component
 * Powers both #modal-doctor-login and standalone #/login route:
 *  - Tab 1: Demo Clinicians [SANDBOX] (1-click passwordless demo-login)
 *  - Tab 2: Sign In (Hospital credentials + inline error feedback)
 *  - Tab 3: Sign Up (Physician self-registration with live password policy checklist)
 */

import { authService } from '../../services/auth.js';
import { escapeHtml } from '../../utils/dom.js';
import { showToast } from '../Toast.js';
import { Modal } from './Modal.js';

const DEMO_CLINICIANS = [
  {
    username: 'elena.chen',
    initials: 'EC',
    full_name: 'Dr. Elena Chen, MD, FACS',
    specialty: 'Chief of Endourology & Minimally Invasive Surgery',
    role: 'CHIEF_SURGEON',
    roleLabel: 'Chief Surgeon',
    avatar_color: '#0284c7',
    vaultScope: 'Institutional oversight vault • Johns Hopkins Stone Center'
  },
  {
    username: 'marcus.ramirez',
    initials: 'MR',
    full_name: 'Dr. Marcus Ramirez, MD',
    specialty: 'Attending Interventional Urologist',
    role: 'ATTENDING_SURGEON',
    roleLabel: 'Attending',
    avatar_color: '#047857',
    vaultScope: 'Isolated attending partition • Memorial Endourology'
  },
  {
    username: 'sarah.jenkins',
    initials: 'SJ',
    full_name: 'Dr. Sarah Jenkins, MD',
    specialty: 'Endourology & Robotics Clinical Fellow',
    role: 'FELLOW',
    roleLabel: 'Fellow',
    avatar_color: '#7c3aed',
    vaultScope: 'Scoped fellowship partition • Robotics & Calibration'
  }
];

export class DoctorLoginModal {
  constructor() {
    this.modalId = 'modal-doctor-login';
    this.activeTab = 'demo';
    this.widgetEl = null;
    this.init();
  }

  init() {
    this.demoEnabled = true;
    this._ensureWidget();
    this.refreshDemoAvailability();

    window.portalOpenLogin = (tab = 'demo') => this.open(tab);
    window.openAuthExperience = (tab = 'demo') => this.open(tab);
    window.portalCloseLogin = () => this.close();
    window.portalSwitchDoctor = (username, password) => this.switchDoctor(username, password);

    document.getElementById('btn-close-login-modal')?.addEventListener('click', () => {
      this.close();
    });
  }

  async refreshDemoAvailability() {
    const profiles = await authService.listDemoProfiles();
    this.demoEnabled = Array.isArray(profiles) && profiles.length > 0;
    const panel = this.widgetEl?.querySelector('#auth-panel-demo');
    if (panel && !this.demoEnabled) {
      panel.innerHTML = `
        <div class="auth-demo-disabled-note">
          <strong>Sandbox demo disabled in production — use Sign In</strong>
          <p>Demo clinician profiles are disabled when running in production mode without demo access enabled. Please sign in with your hospital credentials.</p>
          <button type="button" class="btn btn-primary btn-sm" id="auth-demo-goto-signin">Go to Sign In</button>
        </div>
      `;
      panel.querySelector('#auth-demo-goto-signin')?.addEventListener('click', () => this.setTab('signin'));
    }
    return this.demoEnabled;
  }

  _ensureWidget() {
    if (this.widgetEl) return this.widgetEl;

    const widget = document.createElement('div');
    widget.id = 'auth-unified-widget';
    widget.className = 'auth-unified-widget';
    widget.innerHTML = `
      <div class="auth-tabs" role="tablist" aria-label="Authentication Options">
        <button type="button" class="auth-tab-btn active" role="tab" id="auth-tab-btn-demo" data-auth-tab="demo" aria-selected="true">
          Demo Clinicians <span class="auth-sandbox-tag">SANDBOX</span>
        </button>
        <button type="button" class="auth-tab-btn" role="tab" id="auth-tab-btn-signin" data-auth-tab="signin" aria-selected="false">
          Sign In
        </button>
        <button type="button" class="auth-tab-btn" role="tab" id="auth-tab-btn-signup" data-auth-tab="signup" aria-selected="false">
          Sign Up
        </button>
      </div>

      <div id="auth-inline-error" class="auth-error-box" role="alert" style="display: none;"></div>

      <!-- TAB 1: Demo Clinicians -->
      <div id="auth-panel-demo" class="auth-tab-panel active">
        <p class="auth-panel-desc">
          Select a sandboxed clinician to explore <strong>HIPAA § 164.502 Multi-Tenant Vault Isolation</strong>. Each account maintains a strictly separated patient partition.
        </p>
        <div class="auth-demo-list">
          ${DEMO_CLINICIANS.map(c => `
            <button type="button" class="auth-demo-card" data-auth-demo-user="${escapeHtml(c.username)}">
              <div class="auth-demo-avatar" style="background: ${escapeHtml(c.avatar_color)};">${escapeHtml(c.initials)}</div>
              <div class="auth-demo-meta">
                <div class="auth-demo-name-row">
                  <strong>${escapeHtml(c.full_name)}</strong>
                  <span class="state-badge state-ready auth-demo-role">${escapeHtml(c.roleLabel)}</span>
                </div>
                <div class="auth-demo-spec">${escapeHtml(c.specialty)}</div>
                <div class="auth-demo-scope">${escapeHtml(c.vaultScope)}</div>
              </div>
              <span class="auth-demo-action" data-demo-action-label>Enter Vault →</span>
            </button>
          `).join('')}
        </div>
      </div>

      <!-- TAB 2: Sign In -->
      <div id="auth-panel-signin" class="auth-tab-panel" style="display: none;">
        <form id="auth-signin-form" novalidate>
          <div class="auth-field">
            <label for="login-username">Username or Hospital Email</label>
            <input type="text" id="login-username" autocomplete="username" placeholder="e.g. elena.chen or name@hospital.org" required>
          </div>
          <div class="auth-field">
            <label for="login-password">Password</label>
            <div class="auth-pwd-wrap">
              <input type="password" id="login-password" autocomplete="current-password" placeholder="Enter hospital password" required>
              <button type="button" class="auth-pwd-toggle" data-toggle-pwd="login-password" aria-label="Show password">Show</button>
            </div>
          </div>
          <button type="submit" id="auth-signin-submit" class="btn btn-primary auth-submit-btn">
            Authenticate &amp; Open Private Vault
          </button>
        </form>
      </div>

      <!-- TAB 3: Sign Up -->
      <div id="auth-panel-signup" class="auth-tab-panel" style="display: none;">
        <form id="auth-signup-form" novalidate>
          <div class="auth-form-grid">
            <div class="auth-field">
              <label for="signup-fullname">Full Name *</label>
              <input type="text" id="signup-fullname" placeholder="Dr. Priya Nair, MD" required>
            </div>
            <div class="auth-field">
              <label for="signup-username">Username *</label>
              <input type="text" id="signup-username" autocomplete="username" placeholder="priya.nair" required>
            </div>
            <div class="auth-field">
              <label for="signup-email">Hospital Email *</label>
              <input type="email" id="signup-email" autocomplete="email" placeholder="priya.nair@hospital.org" required>
            </div>
            <div class="auth-field">
              <label for="signup-npi">10-Digit NPI *</label>
              <input type="text" id="signup-npi" inputmode="numeric" maxlength="10" placeholder="1234567890" required>
            </div>
            <div class="auth-field">
              <label for="signup-department">Department *</label>
              <input type="text" id="signup-department" value="Department of Urology" required>
            </div>
            <div class="auth-field">
              <label for="signup-institution">Institution *</label>
              <input type="text" id="signup-institution" value="AcuCalyx Clinical Center" required>
            </div>
          </div>

          <div class="auth-field">
            <label for="signup-role">Clinical Role *</label>
            <select id="signup-role" required>
              <option value="ATTENDING_SURGEON">Attending Urologist (ATTENDING_SURGEON)</option>
              <option value="FELLOW">Endourology Fellow (FELLOW)</option>
              <option value="RESIDENT">Urology Resident (RESIDENT)</option>
              <option value="RADIOLOGIST">Interventional Radiologist (RADIOLOGIST)</option>
            </select>
          </div>

          <div class="auth-field">
            <label for="signup-password">Password *</label>
            <div class="auth-pwd-wrap">
              <input type="password" id="signup-password" autocomplete="new-password" placeholder="Minimum 8 chars, 1 uppercase, 1 number" required>
              <button type="button" class="auth-pwd-toggle" data-toggle-pwd="signup-password" aria-label="Show password">Show</button>
            </div>
            <div class="auth-pwd-checklist" id="signup-pwd-checklist">
              <span data-rule="len">○ 8+ characters</span>
              <span data-rule="upper">○ 1 uppercase letter</span>
              <span data-rule="num">○ 1 number</span>
            </div>
          </div>

          <button type="submit" id="auth-signup-submit" class="btn btn-primary auth-submit-btn">
            Create Clinician Account &amp; Enter Vault
          </button>
        </form>
      </div>
    `;

    this.widgetEl = widget;
    this._bindWidgetEvents(widget);
    const modalSlot = document.getElementById('auth-modal-slot');
    if (modalSlot) {
      modalSlot.appendChild(widget);
    }
    return widget;
  }

  _bindWidgetEvents(widget) {
    // Tab switching
    widget.querySelectorAll('[data-auth-tab]').forEach(btn => {
      btn.addEventListener('click', () => {
        this.setTab(btn.getAttribute('data-auth-tab'));
      });
    });

    // Show / hide password toggles
    widget.querySelectorAll('[data-toggle-pwd]').forEach(btn => {
      btn.addEventListener('click', () => {
        const inputId = btn.getAttribute('data-toggle-pwd');
        const input = document.getElementById(inputId);
        if (!input) return;
        const nextType = input.type === 'password' ? 'text' : 'password';
        input.type = nextType;
        btn.textContent = nextType === 'password' ? 'Show' : 'Hide';
      });
    });

    // Demo clinician 1-click sign-in
    widget.querySelectorAll('[data-auth-demo-user]').forEach(card => {
      card.addEventListener('click', async () => {
        const username = card.getAttribute('data-auth-demo-user');
        const actionLabel = card.querySelector('[data-demo-action-label]');
        this._clearError();
        card.disabled = true;
        if (actionLabel) {
          actionLabel.innerHTML = '<span class="auth-spinner" aria-hidden="true"></span> Signing in...';
        }
        try {
          const doc = await authService.loginDemoDoctor(username);
          this._onAuthSuccess(doc);
        } catch (err) {
          if (err.status === 403 || err.status === 404 || err.code === 'DEMO_DISABLED') {
            this.setTab('signin');
            const userEl = document.getElementById('login-username');
            if (userEl) userEl.value = username || '';
            document.getElementById('login-password')?.focus();
          }
          this._showError(err.message);
        } finally {
          card.disabled = false;
          if (actionLabel) actionLabel.textContent = 'Enter Vault →';
        }
      });
    });

    // Sign In form submit
    const signinForm = widget.querySelector('#auth-signin-form');
    signinForm?.addEventListener('submit', async (e) => {
      e.preventDefault();
      this._clearError();
      const username = (document.getElementById('login-username')?.value || '').trim();
      const password = document.getElementById('login-password')?.value || '';
      if (!username || !password) {
        this._showError('Please enter both your username/email and password.');
        return;
      }
      const btn = document.getElementById('auth-signin-submit');
      if (btn) {
        btn.disabled = true;
        btn.textContent = 'Authenticating...';
      }
      try {
        const doc = await authService.login(username, password);
        this._onAuthSuccess(doc);
      } catch (err) {
        this._showError(err.message);
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.textContent = 'Authenticate & Open Private Vault';
        }
      }
    });

    // Live password checklist on Sign Up
    const signupPwd = widget.querySelector('#signup-password');
    signupPwd?.addEventListener('input', () => {
      const val = signupPwd.value || '';
      const checks = {
        len: val.length >= 8,
        upper: /[A-Z]/.test(val),
        num: /[0-9]/.test(val)
      };
      Object.entries(checks).forEach(([rule, ok]) => {
        const el = widget.querySelector(`#signup-pwd-checklist [data-rule="${rule}"]`);
        if (!el) return;
        el.classList.toggle('passed', ok);
        const label = el.textContent.replace(/^[✓○]\s*/, '');
        el.textContent = `${ok ? '✓' : '○'} ${label}`;
      });
    });

    // Sign Up form submit
    const signupForm = widget.querySelector('#auth-signup-form');
    signupForm?.addEventListener('submit', async (e) => {
      e.preventDefault();
      this._clearError();

      const full_name = (document.getElementById('signup-fullname')?.value || '').trim();
      const username = (document.getElementById('signup-username')?.value || '').trim();
      const email = (document.getElementById('signup-email')?.value || '').trim();
      const npi = (document.getElementById('signup-npi')?.value || '').trim();
      const department = (document.getElementById('signup-department')?.value || '').trim();
      const institution = (document.getElementById('signup-institution')?.value || '').trim();
      const role = document.getElementById('signup-role')?.value || 'ATTENDING_SURGEON';
      const password = document.getElementById('signup-password')?.value || '';

      if (!full_name || !username || !email || !npi || !department || !institution || !password) {
        this._showError('Please complete all required clinician registration fields.');
        return;
      }
      if (!/^\d{10}$/.test(npi)) {
        this._showError('NPI must be an exact 10-digit numeric identifier.');
        return;
      }
      if (password.length < 8 || !/[A-Z]/.test(password) || !/[0-9]/.test(password)) {
        this._showError('Password must be at least 8 characters with 1 uppercase letter and 1 number.');
        return;
      }

      const btn = document.getElementById('auth-signup-submit');
      if (btn) {
        btn.disabled = true;
        btn.textContent = 'Creating Clinician Account...';
      }
      try {
        const doc = await authService.register({
          full_name,
          username,
          email,
          npi,
          department,
          institution,
          role,
          password
        });
        this._onAuthSuccess(doc, `Account created! Welcome, ${doc.full_name}.`);
      } catch (err) {
        this._showError(err.message);
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.textContent = 'Create Clinician Account & Enter Vault';
        }
      }
    });
  }

  setTab(tab = 'demo') {
    const valid = ['demo', 'signin', 'signup'];
    this.activeTab = valid.includes(tab) ? tab : 'demo';
    this._clearError();
    const widget = this._ensureWidget();

    valid.forEach(t => {
      const btn = widget.querySelector(`#auth-tab-btn-${t}`);
      const panel = widget.querySelector(`#auth-panel-${t}`);
      const isActive = t === this.activeTab;
      if (btn) {
        btn.classList.toggle('active', isActive);
        btn.setAttribute('aria-selected', String(isActive));
      }
      if (panel) {
        panel.style.display = isActive ? 'block' : 'none';
        panel.classList.toggle('active', isActive);
      }
    });
  }

  _showError(message) {
    const box = this.widgetEl?.querySelector('#auth-inline-error');
    if (box) {
      box.textContent = message;
      box.style.display = 'block';
    }
  }

  _clearError() {
    const box = this.widgetEl?.querySelector('#auth-inline-error');
    if (box) {
      box.textContent = '';
      box.style.display = 'none';
    }
  }

  _onAuthSuccess(doc, toastMsg = null) {
    this.close();
    showToast(toastMsg || `Signed in as ${doc.full_name}. Private vault active.`, 'success');
  }

  mountInto(slotEl, tab = 'demo') {
    if (!slotEl) return;
    const widget = this._ensureWidget();
    if (widget.parentElement !== slotEl) {
      slotEl.innerHTML = '';
      slotEl.appendChild(widget);
    }
    this.setTab(tab);
  }

  open(tab = 'demo') {
    const modalSlot = document.getElementById('auth-modal-slot');
    if (modalSlot) {
      this.mountInto(modalSlot, tab);
    } else {
      this.setTab(tab);
    }
    Modal.open(this.modalId);
  }

  close() {
    Modal.close(this.modalId);
  }

  async switchDoctor(username, password) {
    if (!password) {
      this.open('signin');
      const userEl = document.getElementById('login-username');
      const passEl = document.getElementById('login-password');
      if (userEl) userEl.value = username || '';
      if (passEl) {
        passEl.value = '';
        passEl.focus();
      }
      this._showError(`Enter password for ${username} to sign in.`);
      return;
    }
    try {
      const doc = await authService.login(username, password);
      this._onAuthSuccess(doc);
    } catch (err) {
      this._showError(err.message);
      showToast(`Login failed: ${err.message}`, 'error');
    }
  }
}
