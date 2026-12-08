/**
 * Standalone Authentication Route View (#/login)
 * Mounts the unified 3-tab Auth experience (Demo Clinicians, Sign In, Sign Up).
 */

import { Modal } from '../components/Modals/Modal.js';

export class LoginView {
  constructor(doctorModal = null) {
    this.container = document.getElementById('view-login');
    this.doctorModal = doctorModal;
  }

  mount(tab = null) {
    Modal.close('modal-doctor-login');
    this.doctorModal?.close?.();
    const slot = document.getElementById('login-page-slot');
    if (slot && this.doctorModal && typeof this.doctorModal.mountInto === 'function') {
      this.doctorModal.mountInto(slot, tab || 'signin');
    }
  }
}
