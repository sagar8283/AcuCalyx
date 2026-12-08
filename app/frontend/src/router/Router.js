/**
 * Client-Side SPA Hash Router Component
 * Enforces auth route guards, public landing default, and 404 route fallback.
 */

import { authService } from '../services/auth.js';
import { showToast } from '../components/Toast.js';

const PUBLIC_ROUTES = new Set(['landing', 'login']);

export class Router {
  constructor(routes = {}, topbar = null) {
    this.routes = routes;
    this.topbar = topbar;
    this.currentRoute = null;
    this.currentRawPath = null;
    this.pendingRedirectRoute = null;
    this.init();
  }

  init() {
    window.__acucalyxRouterActive = true;
    window.addEventListener('hashchange', () => this.handleHashChange());
    window.portalNavigateTo = (route) => this.navigate(route);
  }

  navigate(routeName) {
    const targetHash = `#/${routeName}`;
    if (window.location.hash === targetHash) {
      this.handleHashChange(true);
    } else {
      window.location.hash = targetHash;
    }
  }

  consumePendingRedirect() {
    const route = this.pendingRedirectRoute;
    this.pendingRedirectRoute = null;
    return route;
  }

  getRouteFromHash() {
    const raw = window.location.hash.replace(/^#\/?/, '').trim();
    if (!raw) {
      return { routeName: authService.isAuthenticated() ? 'dashboard' : 'landing', rawPath: '', params: {} };
    }
    if (this.routes[raw]) {
      return { routeName: raw, rawPath: raw, params: {} };
    }
    const caseMatch = raw.match(/^cases\/([^/]+)$/);
    if (caseMatch && this.routes['case-detail']) {
      return {
        routeName: 'case-detail',
        rawPath: raw,
        params: { caseId: decodeURIComponent(caseMatch[1]) }
      };
    }
    return { routeName: 'not-found', rawPath: raw, params: {} };
  }

  handleHashChange(force = false) {
    const { routeName: resolvedRoute, rawPath, params } = this.getRouteFromHash();
    let routeName = resolvedRoute;

    // Auth guard: protect clinical routes when unauthenticated
    if (!PUBLIC_ROUTES.has(routeName) && routeName !== 'not-found' && !authService.isAuthenticated()) {
      const attemptedPath = rawPath || routeName;
      routeName = 'landing';
      if (attemptedPath !== 'dashboard') {
        this.pendingRedirectRoute = attemptedPath;
        showToast('Please sign in or launch a demo clinician vault to open clinical workspace.', 'info', 4000);
        if (typeof window.openAuthExperience === 'function') {
          window.openAuthExperience('signin');
        }
      }
      if (window.location.hash !== '#/landing') {
        window.location.hash = '#/landing';
      }
    }

    document.body.setAttribute('data-active-route', routeName);
    document.documentElement.setAttribute('data-active-route', routeName);

    if (!force && this.currentRoute === routeName && this.currentRawPath === rawPath && routeName !== 'not-found') return;
    this.currentRoute = routeName;
    this.currentRawPath = rawPath;

    // 1. Update navigation active state in sidebar
    const navMatchRoute = routeName === 'case-detail' ? 'cases' : routeName;
    document.querySelectorAll('.sidebar-nav .nav-item').forEach((item) => {
      const target = item.getAttribute('data-view');
      item.classList.toggle('active', target === navMatchRoute);
    });

    // 2. Switch page view visibility
    document.querySelectorAll('.page-view').forEach((view) => {
      view.classList.remove('active');
    });
    const targetEl = document.getElementById(`view-${routeName}`);
    if (targetEl) {
      targetEl.classList.add('active');
    }

    // Populate 404 route fallback details safely if unknown route
    if (routeName === 'not-found') {
      const pathEl = document.getElementById('not-found-route-label');
      if (pathEl) {
        pathEl.textContent = rawPath ? `#/${rawPath}` : '(unknown)';
      }
      const backBtn = document.getElementById('btn-not-found-home');
      if (backBtn) {
        const homeRoute = authService.isAuthenticated() ? 'dashboard' : 'landing';
        backBtn.textContent = authService.isAuthenticated() ? 'Return to Surgical Dashboard' : 'Return to Landing Portal';
        backBtn.onclick = () => this.navigate(homeRoute);
      }
    }

    // 3. Update breadcrumbs
    const labels = {
      landing: 'AcuCalyx™ Clinical Portal',
      login: 'Clinical Physician Access',
      dashboard: 'Surgical Control Center',
      cases: 'Private Patient Directory',
      'case-detail': params?.caseId ? `Case Dossier — ${params.caseId}` : 'Case Dossier',
      cockpit: '3D Rehearsal Cockpit',
      workbench: 'Multi-Tract Planning Workbench',
      learning: 'Privacy-Preserving Federated Learning',
      usability: 'Human Factors & Cognitive Workload (IEC 62366)',
      validation: 'M15-V CT Urography Validation Gate',
      team: 'Department & Clinical Team Directory',
      settings: 'Physician Profile & Privacy Controls',
      'not-found': 'Route Not Found (404)'
    };
    if (this.topbar && labels[routeName]) {
      this.topbar.setBreadcrumb(labels[routeName]);
    }

    // 4. Trigger view mount lifecycle
    const activeView = this.routes[routeName];
    if (activeView && typeof activeView.mount === 'function') {
      activeView.mount(params);
    }
  }

  start() {
    this.handleHashChange(true);
  }
}
