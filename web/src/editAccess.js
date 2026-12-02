import { ViewerError } from './errors.js';

export class EditAccess {
  constructor(root, apiBaseUrl, fetchImpl, embedded) {
    const q = (role) => root.querySelector(`[data-role="${role}"]`);
    this.details = q('edit-access');
    this.button = q('edit-authorize');
    this.qr = q('edit-qr');
    this.code = q('edit-code');
    this.status = q('edit-status');
    this.apiBaseUrl = apiBaseUrl;
    this.fetchImpl = fetchImpl;
    this.embedded = embedded;
    this.button.addEventListener('click', () => this.start());
    this.load(null, null);
  }

  load(scanId, signal) {
    this.request?.abort();
    this.request = null;
    this.scanId = scanId;
    this.signal = signal;
    this.token = null;
    this.details.hidden = this.embedded || !scanId;
    this.details.open = false;
    this.details.querySelector('summary').textContent = 'Autorizar edición';
    this.button.disabled = false;
    this.qr.hidden = true;
    this.qr.removeAttribute('src');
    this.code.hidden = true;
    this.status.textContent = '';
  }

  async get(path, method, signal, token) {
    const result = await this.fetchImpl(`${this.apiBaseUrl}/scans/${this.scanId}/edit-sessions${path}`, {
      method, signal, headers: token ? { Authorization: `Bearer ${token}` } : {},
      credentials: 'omit', cache: 'no-store',
    });
    const data = await result.json();
    if (!result.ok) throw new ViewerError(data.error_code, data.message ?? 'No se pudo autorizar la edición.');
    return data;
  }

  async start() {
    this.request?.abort();
    const request = new AbortController();
    this.request = request;
    const signal = AbortSignal.any([request.signal, this.signal]);
    this.button.disabled = true;
    this.qr.hidden = true;
    this.code.hidden = true;
    this.status.textContent = 'Solicitando un código…';
    try {
      const session = await this.get('', 'POST', signal);
      if (signal.aborted) return;
      this.qr.src = `data:image/png;base64,${session.qr_png}`;
      this.qr.hidden = false;
      this.code.textContent = `scanit-edit-v1:${this.scanId}:${session.session_id}`;
      this.code.hidden = false;
      this.status.textContent = 'Abre este escaneo en el iPhone y elige Autorizar web.';
      while (!signal.aborted) {
        const state = await this.get(`/${session.session_id}`, 'GET', signal, session.token);
        if (signal.aborted) return;
        if (state.approved) {
          this.token = session.token;
          this.expiresAt = state.expires_at * 1000;
          this.qr.hidden = true;
          this.code.hidden = true;
          this.status.textContent = 'Edición autorizada en este navegador.';
          this.details.open = false;
          this.details.querySelector('summary').textContent = 'Edición autorizada';
          return;
        }
        await new Promise((resolve) => setTimeout(resolve, 1500));
      }
    } catch (error) {
      if (!signal.aborted) {
        this.qr.hidden = true;
        this.code.hidden = true;
        this.status.textContent = error instanceof ViewerError ? error.message : 'No se pudo conectar con el backend.';
      }
    } finally {
      if (!signal.aborted) this.button.disabled = false;
    }
  }

  credential() {
    if (this.token && Date.now() < this.expiresAt) return this.token;
    this.details.open = true;
    throw new ViewerError('EDIT_AUTHORIZATION_REQUIRED', 'Autoriza la edición con el iPhone de origen.');
  }
}
