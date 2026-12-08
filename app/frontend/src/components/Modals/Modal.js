/**
 * Generic Accessible Modal Controller
 * Enforces role="dialog", aria-modal="true", aria-labelledby support, Tab focus trap,
 * background inertness (#app-shell), Escape closing, and focus restoration.
 */

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])'
].join(', ');

export class Modal {
  static _openStack = [];
  static _previousFocusMap = new Map();
  static _inertSnapshot = new Map();
  static _initialized = false;

  static getVisibleModals() {
    return Array.from(document.querySelectorAll('.modal-overlay')).filter((el) => {
      return el.style.display === 'flex' || el.style.display === 'block';
    });
  }

  static getFocusableElements(container) {
    return Array.from(container.querySelectorAll(FOCUSABLE_SELECTOR)).filter((el) => {
      if (el.disabled) return false;
      if (el.getClientRects().length === 0) return false;
      const style = window.getComputedStyle(el);
      return style.display !== 'none' && style.visibility !== 'hidden';
    });
  }

  static _updateBackgroundInertness() {
    const activeTopModal = Modal._openStack[Modal._openStack.length - 1] || null;
    const isAnyModalOpen = Boolean(activeTopModal);

    if (isAnyModalOpen) {
      // Snapshot & mark non-modal body children (including #app-shell) inert
      Array.from(document.body.children).forEach((child) => {
        if (!(child instanceof HTMLElement)) return;
        const tag = child.tagName;
        if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'TEMPLATE') return;
        if (child.classList.contains('clinical-toast')) return;

        if (child === activeTopModal) {
          child.inert = false;
          child.setAttribute('aria-hidden', 'false');
          return;
        }

        if (!Modal._inertSnapshot.has(child)) {
          Modal._inertSnapshot.set(child, {
            inert: Boolean(child.inert),
            ariaHidden: child.getAttribute('aria-hidden')
          });
        }
        child.inert = true;
        child.setAttribute('aria-hidden', 'true');
      });
    } else {
      Modal._inertSnapshot.forEach((prev, el) => {
        if (!document.contains(el)) return;
        el.inert = Boolean(prev.inert);
        if (prev.ariaHidden === null) {
          el.removeAttribute('aria-hidden');
        } else {
          el.setAttribute('aria-hidden', prev.ariaHidden);
        }
      });
      Modal._inertSnapshot.clear();
    }
  }

  static _syncOpenedModal(el) {
    if (!el) return;
    el.setAttribute('role', 'dialog');
    el.setAttribute('aria-modal', 'true');
    el.setAttribute('aria-hidden', 'false');
    el.inert = false;

    if (!Modal._openStack.includes(el)) {
      const prev = document.activeElement;
      if (prev && prev instanceof HTMLElement && !el.contains(prev)) {
        Modal._previousFocusMap.set(el, prev);
      }
      Modal._openStack.push(el);
    }

    Modal._updateBackgroundInertness();

    requestAnimationFrame(() => {
      const active = document.activeElement;
      if (!active || !el.contains(active)) {
        const focusables = Modal.getFocusableElements(el);
        const preferred = focusables.find(n => n.tagName !== 'BUTTON') || focusables[0];
        preferred?.focus();
      }
    });
  }

  static _syncClosedModal(el) {
    if (!el) return;
    el.setAttribute('aria-hidden', 'true');
    const idx = Modal._openStack.indexOf(el);
    if (idx !== -1) {
      Modal._openStack.splice(idx, 1);
    }
    Modal._updateBackgroundInertness();

    const prevFocus = Modal._previousFocusMap.get(el);
    Modal._previousFocusMap.delete(el);
    if (prevFocus && typeof prevFocus.focus === 'function' && document.contains(prevFocus)) {
      requestAnimationFrame(() => prevFocus.focus());
    }
  }

  static open(modalId) {
    const el = document.getElementById(modalId);
    if (!el) return;
    el.style.display = 'flex';
    Modal._syncOpenedModal(el);
  }

  static close(modalId) {
    const el = typeof modalId === 'string' ? document.getElementById(modalId) : modalId;
    if (!el) return;
    el.style.display = 'none';
    Modal._syncClosedModal(el);
  }

  static initEscapeListener() {
    if (Modal._initialized) return;
    Modal._initialized = true;

    window.openModal = (id) => Modal.open(id);
    window.closeModal = (id) => Modal.close(id);

    // Ensure every modal-overlay starts with semantic dialog ARIA attributes
    document.querySelectorAll('.modal-overlay').forEach((m) => {
      m.setAttribute('role', 'dialog');
      m.setAttribute('aria-modal', 'true');
      const isOpen = m.style.display === 'flex' || m.style.display === 'block';
      m.setAttribute('aria-hidden', isOpen ? 'false' : 'true');

      // Backdrop click closes modal if clicking directly on the overlay
      m.addEventListener('click', (e) => {
        if (e.target === m) {
          Modal.close(m);
        }
      });
    });

    // Observe legacy style.display mutations so non-Modal.open() triggers also get focus trap + inertness
    const observer = new MutationObserver((mutations) => {
      for (const mut of mutations) {
        const target = mut.target;
        if (!(target instanceof HTMLElement) || !target.classList.contains('modal-overlay')) continue;
        const isOpen = target.style.display === 'flex' || target.style.display === 'block';
        const wasOpen = target.getAttribute('aria-hidden') === 'false';
        if (isOpen && !wasOpen) {
          Modal._syncOpenedModal(target);
        } else if (!isOpen && wasOpen) {
          Modal._syncClosedModal(target);
        }
      }
    });
    document.querySelectorAll('.modal-overlay').forEach((m) => {
      observer.observe(m, { attributes: true, attributeFilter: ['style'] });
    });

    window.addEventListener('keydown', (e) => {
      const visibleModals = Modal.getVisibleModals();
      if (visibleModals.length === 0) return;

      const topModal = Modal._openStack[Modal._openStack.length - 1] || visibleModals[visibleModals.length - 1];
      if (!topModal) return;

      if (e.key === 'Escape') {
        e.preventDefault();
        Modal.close(topModal);
        return;
      }

      if (e.key === 'Tab') {
        const focusables = Modal.getFocusableElements(topModal);
        if (focusables.length === 0) {
          e.preventDefault();
          return;
        }
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && (document.activeElement === first || !topModal.contains(document.activeElement))) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && (document.activeElement === last || !topModal.contains(document.activeElement))) {
          e.preventDefault();
          first.focus();
        }
      }
    });
  }
}
