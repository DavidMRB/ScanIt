import { ViewerError } from './errors.js';

/**
 * Mantiene en MEMORIA las URLs prefirmadas de un escaneo y las renueva
 * consultando de nuevo al backend (`GET /models`) cuando están a punto de
 * caducar o cuando una descarga falla por caducidad.
 *
 * Nunca persiste nada (ni en el almacenamiento del navegador, ni en cookies, ni
 * en la caché HTTP): una URL prefirmada es una credencial temporal de lectura.
 */
export class ArtifactSession {
  /**
   * @param {object} options
   * @param {() => Promise<import('./modelsApi.js').ModelsResponse>} options.fetchModels
   * @param {() => number} [options.now]
   * @param {number} [options.skewMs]  margen antes de la caducidad para renovar
   */
  constructor({ fetchModels, now = () => Date.now(), skewMs = 30_000 }) {
    this._fetchModels = fetchModels;
    this._now = now;
    this._skewMs = skewMs;
    /** @type {import('./modelsApi.js').ModelsResponse | null} */
    this._models = null;
    /** @type {Promise<import('./modelsApi.js').ModelsResponse> | null} */
    this._pending = null;
    /** Veces que se pidieron URLs al backend (diagnóstico y pruebas). */
    this.requestCount = 0;
  }

  /** Datos del último `/models` (sin garantía de que las URLs sigan vigentes). */
  get models() {
    return this._models;
  }

  /** Pide URLs nuevas al backend. Varias llamadas simultáneas comparten una petición. */
  refresh() {
    if (!this._pending) {
      this.requestCount += 1;
      this._pending = this._fetchModels()
        .then((models) => {
          this._models = models;
          return models;
        })
        .finally(() => {
          this._pending = null;
        });
    }
    return this._pending;
  }

  /**
   * Artefacto con una URL vigente: usa la que tiene si no está por caducar y,
   * si no, la renueva.
   * @param {string} name
   * @param {{ forceRefresh?: boolean }} [options]
   */
  async getArtifact(name, { forceRefresh = false } = {}) {
    const stale = !this._models || [...this._models.artifacts.values()].some((a) => a.expiresAt - this._skewMs <= this._now());
    const models = forceRefresh || stale ? await this.refresh() : this._models;
    const artifact = models?.artifacts.get(name);
    if (!artifact) {
      throw new ViewerError('ARTIFACT_NOT_FOUND', `El backend no publica el artefacto ${name}.`);
    }
    return artifact;
  }
}
