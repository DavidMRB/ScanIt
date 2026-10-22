/**
 * Error explícito del visor. `code` es estable (los de la API del backend se
 * conservan: `MODEL_NOT_READY`, `STORAGE_NOT_CONFIGURED`…) y `message` está en
 * español para mostrarlo. Nunca incluye URLs prefirmadas: llevan una firma que
 * da acceso al modelo.
 */
export class ViewerError extends Error {
  /**
   * @param {string} code
   * @param {string} message
   * @param {{ status?: number, cause?: unknown }} [options]
   */
  constructor(code, message, options = {}) {
    super(message);
    this.name = 'ViewerError';
    this.code = code;
    this.status = options.status ?? null;
    if (options.cause !== undefined) this.cause = options.cause;
  }
}
