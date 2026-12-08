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

  mount() {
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
    const openAuthTab = (tabName) => {
      if (typeof window.openAuthExperience === 'function') {
        window.openAuthExperience(tabName);
      } else if (typeof window.portalOpenLogin === 'function') {
        window.portalOpenLogin(tabName);
      } else {
        window.location.hash = '#/login';
      }
    };

    document.getElementById('landing-btn-signin')?.addEventListener('click', () => openAuthTab('signin'));
    document.getElementById('landing-hero-signin')?.addEventListener('click', () => openAuthTab('signin'));
    document.getElementById('landing-btn-signup')?.addEventListener('click', () => openAuthTab('signup'));
    document.getElementById('landing-btn-launch-demo')?.addEventListener('click', () => openAuthTab('demo'));
    document.getElementById('landing-hero-demo')?.addEventListener('click', () => openAuthTab('demo'));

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
          window.location.hash = '#/dashboard';
        } catch (err) {
          showToast(err.message, 'warning', 4500);
          openAuthTab('signin');
        } finally {
          btn.disabled = false;
          btn.innerHTML = originalHtml;
        }
      });
    });
  }
}
