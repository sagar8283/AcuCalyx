/**
 * Clinical Landing View Component (#/landing)
 * Public entry experience with workflow overview, U1-U5 safety summary,
 * and direct Sign In, Sign Up, and 1-click Sandbox Demo Doctor triggers.
 */

import { authService } from '../services/auth.js';
import { showToast } from '../components/Toast.js';

export class LandingView {
  constructor() {
    this.container = document.getElementById('view-landing');
    this._bound = false;
  }

  async mount() {
    if (!this.container) {
      this.container = document.getElementById('view-landing');
    }
    if (!this.container || this._bound) return;
    this._bound = true;

    // Smooth-scroll anchor links without overwriting the SPA hash route
    this.container.querySelectorAll('[data-landing-scroll]').forEach((link) => {
      link.addEventListener('click', (e) => {
        e.preventDefault();
        const targetId = link.getAttribute('data-landing-scroll');
        const targetEl = document.getElementById(targetId);
        if (targetEl) {
          targetEl.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      });
    });

    // Topbar / Hero CTAs opening unified Auth modal or #/login on the requested tab
    const openAuthTab = (tabName, prefillUsername = '') => {
      if (typeof window.openAuthExperience === 'function') {
        window.openAuthExperience(tabName);
      } else if (typeof window.portalOpenLogin === 'function') {
        window.portalOpenLogin(tabName);
      } else {
        window.location.hash = '#/login';
      }
      if (prefillUsername) {
        const userEl = document.getElementById('login-username');
        if (userEl) userEl.value = prefillUsername;
        document.getElementById('login-password')?.focus();
      }
    };

    document.getElementById('landing-btn-signin')?.addEventListener('click', () => openAuthTab('signin'));
    document.getElementById('landing-hero-signin')?.addEventListener('click', () => openAuthTab('signin'));
    document.getElementById('landing-btn-signup')?.addEventListener('click', () => openAuthTab('signup'));
    document.getElementById('landing-btn-launch-demo')?.addEventListener('click', () => openAuthTab('demo'));
    document.getElementById('landing-hero-demo')?.addEventListener('click', () => openAuthTab('demo'));

    // Check if sandbox demo profiles are enabled on this backend
    const demoProfiles = await authService.listDemoProfiles();
    if (!Array.isArray(demoProfiles) || demoProfiles.length === 0) {
      const btnNavDemo = document.getElementById('landing-btn-launch-demo');
      const btnHeroDemo = document.getElementById('landing-hero-demo');
      if (btnNavDemo) btnNavDemo.style.display = 'none';
      if (btnHeroDemo) btnHeroDemo.style.display = 'none';
      const grid = this.container.querySelector('.landing-doctors-grid');
      if (grid) {
        grid.innerHTML = `
          <div class="auth-demo-disabled-note" style="grid-column: 1 / -1;">
            <strong>Sandbox demo disabled in production — use Sign In</strong>
            <p>Passwordless demo profiles are disabled in production mode. Sign in with your institutional clinician credentials or register an account.</p>
            <button type="button" class="btn btn-primary btn-sm" id="landing-prod-signin-btn">Sign In</button>
          </div>
        `;
        document.getElementById('landing-prod-signin-btn')?.addEventListener('click', () => openAuthTab('signin'));
      }
      return;
    }

    // 1-click Demo Doctor cards
    this.container.querySelectorAll('[data-demo-username]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const username = btn.getAttribute('data-demo-username');
        if (!username) return;
        const originalHtml = btn.innerHTML;
        btn.disabled = true;
        btn.textContent = 'Signing in...';
        try {
          const doc = await authService.loginDemoDoctor(username);
          showToast(`Signed in to ${doc.full_name}'s private vault.`, 'success');
        } catch (err) {
          showToast(err.message, 'warning', 4500);
          if (err.status === 403 || err.status === 404 || err.code === 'DEMO_DISABLED') {
            openAuthTab('signin', username);
          } else {
            openAuthTab('signin');
          }
        } finally {
          btn.disabled = false;
          btn.innerHTML = originalHtml;
        }
      });
    });
  }
}
