/**
 * Team Directory View Component (#/team)
 * Displays credentialed institutional clinicians fetched from GET /api/auth/doctors.
 */

import { authService } from '../services/auth.js';
import { escapeHtml } from '../utils/dom.js';

export class TeamView {
  constructor() {
    this.container = document.getElementById('view-team');
    this.doctors = [];
  }

  async mount() {
    if (!this.container) return;
    this.container.innerHTML = `
      <div class="section-container">
        <div class="section-header" style="margin-bottom: 16px;">
          <div>
            <h2 style="font-size: 18px; font-weight: 700; color: var(--text-primary);">Department &amp; Clinical Team Directory</h2>
            <p style="color: var(--text-secondary); font-size: 12.5px;">
              Credentialed endourologists, fellows, and radiologists registered in your institution.
            </p>
          </div>
          <div style="display: flex; gap: 10px; align-items: center;">
            <input type="text" id="team-search-input" placeholder="Search name, role, NPI, or department..." style="padding: 6px 12px; border-radius: 6px; border: 1px solid var(--border-color); background: var(--bg-surface); color: var(--text-primary); font-size: 12px; min-width: 240px;">
            <button type="button" class="btn btn-sm" id="btn-team-refresh">Refresh</button>
          </div>
        </div>
        <div id="team-directory-grid" class="team-grid">
          <div style="color: var(--text-muted); padding: 24px;">Loading clinical team directory...</div>
        </div>
      </div>
    `;

    document.getElementById('team-search-input')?.addEventListener('input', () => this.renderGrid());
    document.getElementById('btn-team-refresh')?.addEventListener('click', () => this.fetchAndRender());

    await this.fetchAndRender();
  }

  async fetchAndRender() {
    const grid = document.getElementById('team-directory-grid');
    if (!grid) return;
    try {
      this.doctors = await authService.listDoctors();
      this.renderGrid();
    } catch (err) {
      grid.innerHTML = `
        <div style="grid-column: 1 / -1; padding: 24px; border: 1px dashed var(--border-color); border-radius: 10px; color: var(--text-secondary);">
          Unable to load team directory: ${escapeHtml(err.message)}
        </div>
      `;
    }
  }

  renderGrid() {
    const grid = document.getElementById('team-directory-grid');
    if (!grid) return;

    const query = (document.getElementById('team-search-input')?.value || '').trim().toLowerCase();
    const current = authService.getCurrentDoctor();
    const filtered = (this.doctors || []).filter((doc) => {
      if (!query) return true;
      const hay = `${doc.full_name} ${doc.title} ${doc.role} ${doc.department} ${doc.institution} ${doc.npi} ${doc.email}`.toLowerCase();
      return hay.includes(query);
    });

    if (filtered.length === 0) {
      grid.innerHTML = `
        <div style="grid-column: 1 / -1; padding: 32px; text-align: center; color: var(--text-muted);">
          No matching clinicians found.
        </div>
      `;
      return;
    }

    grid.innerHTML = filtered.map((doc) => {
      const isSelf = current && current.doctor_id === doc.doctor_id;
      const initials = (doc.full_name || 'MD')
        .split(' ')
        .filter(p => !p.startsWith('Dr.') && !p.startsWith('MD') && !p.startsWith('FACS'))
        .slice(0, 2)
        .map(p => p[0] || '')
        .join('') || 'MD';
      const avatarColor = escapeHtml(doc.avatar_color || '#0284c7');
      return `
        <article class="team-card ${isSelf ? 'team-card-self' : ''}">
          <div style="display: flex; align-items: center; gap: 12px; margin-bottom: 12px;">
            <div class="doctor-avatar" style="background-color: ${avatarColor}; width: 42px; height: 42px; font-size: 14px;">${escapeHtml(initials)}</div>
            <div style="min-width: 0; flex: 1;">
              <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
                <strong style="font-size: 14px; color: var(--text-primary);">${escapeHtml(doc.full_name || doc.username)}</strong>
                ${isSelf ? '<span class="state-badge state-ready">YOU</span>' : ''}
              </div>
              <div style="font-size: 12px; color: var(--text-secondary);">${escapeHtml(doc.title || 'Clinician')}</div>
            </div>
          </div>
          <div style="display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px;">
            <span class="meta-tag">${escapeHtml(doc.role || 'ATTENDING_SURGEON')}</span>
            <span class="meta-tag">NPI: ${escapeHtml(doc.npi || 'N/A')}</span>
          </div>
          <div style="font-size: 12px; color: var(--text-secondary); line-height: 1.5;">
            <div><strong>Department:</strong> ${escapeHtml(doc.department || '--')}</div>
            <div><strong>Institution:</strong> ${escapeHtml(doc.institution || '--')}</div>
            <div><strong>Contact:</strong> ${escapeHtml(doc.email || '--')}</div>
          </div>
        </article>
      `;
    }).join('');
  }
}
