/**
 * AcuCalyx HTTP Client Service
 * Centralized API communication with automatic Authorization header injection.
 */

import { authService } from './auth.js';

class ApiService {
  constructor(baseUrl = '') {
    this.baseUrl = baseUrl;
  }

  getHeaders(customHeaders = {}) {
    const headers = {
      'Content-Type': 'application/json',
      ...customHeaders
    };
    const token = authService.getToken();
    if (token) {
      headers['Authorization'] = `Bearer ${token}`;
    }
    return headers;
  }

  async get(endpoint, customHeaders = {}) {
    const res = await fetch(`${this.baseUrl}${endpoint}`, {
      method: 'GET',
      headers: this.getHeaders(customHeaders)
    });
    return this.handleResponse(res);
  }

  async post(endpoint, body = {}, customHeaders = {}) {
    const res = await fetch(`${this.baseUrl}${endpoint}`, {
      method: 'POST',
      headers: this.getHeaders(customHeaders),
      body: JSON.stringify(body)
    });
    return this.handleResponse(res);
  }

  async patch(endpoint, body = {}, customHeaders = {}) {
    const res = await fetch(`${this.baseUrl}${endpoint}`, {
      method: 'PATCH',
      headers: this.getHeaders(customHeaders),
      body: JSON.stringify(body)
    });
    return this.handleResponse(res);
  }

  async delete(endpoint, customHeaders = {}) {
    const res = await fetch(`${this.baseUrl}${endpoint}`, {
      method: 'DELETE',
      headers: this.getHeaders(customHeaders)
    });
    return this.handleResponse(res);
  }

  async postFormData(endpoint, formData) {
    const headers = {};
    const token = authService.getToken();
    if (token) {
      headers['Authorization'] = `Bearer ${token}`;
    }
    const res = await fetch(`${this.baseUrl}${endpoint}`, {
      method: 'POST',
      headers,
      body: formData
    });
    return this.handleResponse(res);
  }

  async getBlob(endpoint, options = {}) {
    const headers = {};
    const token = authService.getToken();
    if (token) {
      headers['Authorization'] = `Bearer ${token}`;
    }
    const res = await fetch(`${this.baseUrl}${endpoint}`, {
      method: 'GET',
      headers,
      signal: options.signal
    });
    if (!res.ok) {
      if ((res.status === 401 || res.status === 403) && !endpoint.startsWith('/api/auth/')) {
        window.dispatchEvent(new CustomEvent('acucalyx:auth-required', {
          detail: { status: res.status, endpoint, message: `Session authorization required (${res.status}).` }
        }));
      }
      throw new Error(`HTTP Error ${res.status}`);
    }
    return res.blob();
  }

  async handleResponse(res) {
    if (!res.ok) {
      let errorMsg = `HTTP Error ${res.status}`;
      try {
        const errorData = await res.json();
        errorMsg = errorData.detail || errorData.message || errorMsg;
      } catch (e) {
        // Fallback to status text
        errorMsg = res.statusText || errorMsg;
      }
      const reqUrl = res.url || '';
      if ((res.status === 401 || res.status === 403) && !reqUrl.includes('/api/auth/')) {
        window.dispatchEvent(new CustomEvent('acucalyx:auth-required', {
          detail: { status: res.status, url: reqUrl, message: errorMsg }
        }));
      }
      throw new Error(errorMsg);
    }
    if (res.status === 204) {
      return { status: 'deleted' };
    }
    const text = await res.text();
    if (!text) return {};
    try {
      return JSON.parse(text);
    } catch (_) {
      return { raw: text };
    }
  }
}

export const api = new ApiService();
