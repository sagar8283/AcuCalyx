/**
 * DOM & HTML Escaping Utilities
 * Prevents XSS when interpolating backend or user-supplied strings into HTML templates.
 */

const HTML_ESCAPE_MAP = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
  '`': '&#96;'
};

/**
 * Escapes HTML special characters in any value before inserting into innerHTML.
 * @param {unknown} value
 * @returns {string}
 */
export function escapeHtml(value) {
  if (value === null || value === undefined) return '';
  return String(value).replace(/[&<>"'`]/g, (ch) => HTML_ESCAPE_MAP[ch]);
}

/**
 * Safely sets textContent on an element or element ID.
 * @param {HTMLElement|string|null} target
 * @param {unknown} value
 */
export function setText(target, value) {
  const el = typeof target === 'string' ? document.getElementById(target) : target;
  if (el) {
    el.textContent = value === null || value === undefined ? '' : String(value);
  }
}

/**
 * Creates a DOM element with optional attributes and safe textContent.
 * @param {string} tag
 * @param {Record<string, string>} [attrs]
 * @param {unknown} [text]
 * @returns {HTMLElement}
 */
export function createEl(tag, attrs = {}, text = null) {
  const el = document.createElement(tag);
  Object.entries(attrs).forEach(([k, v]) => {
    if (v !== null && v !== undefined) {
      el.setAttribute(k, String(v));
    }
  });
  if (text !== null && text !== undefined) {
    el.textContent = String(text);
  }
  return el;
}

if (typeof window !== 'undefined') {
  window.__acucalyxEscapeHtml = escapeHtml;
}
