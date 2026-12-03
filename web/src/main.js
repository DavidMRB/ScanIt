import './style.css';
import { ViewerApp } from './app.js';
import { createNativeBridge } from './bridge.js';
import { resolveConfig } from './config.js';
import { ViewerError } from './errors.js';
import { browserFinishPreferences, normalizeFinishes } from './finishPreferences.js';

const root = document.getElementById('app');
let config = { apiBaseUrl: null, scanId: null, embedded: false };
let configError = null;
try {
  config = resolveConfig({ search: window.location.search, env: import.meta.env, injected: window.__SCANIT_CONFIG__ });
} catch (error) {
  configError = error;
}

// Dentro del WKWebView de la app iOS, los cambios de estado se comunican al código nativo.
const bridge = createNativeBridge(window);
if (config.embedded && bridge.available) {
  config.closeNativeViewer = bridge.closeViewer;
  config.authorizeNativeViewer = bridge.authorizeViewer;
}
const preferences = config.embedded ? {
  load: () => normalizeFinishes(window.__SCANIT_CONFIG__?.finishPreferences),
  save: (_, surfaces) => bridge.finishes(normalizeFinishes(surfaces)),
} : browserFinishPreferences(window, config.apiBaseUrl);
config.loadFinishes = preferences.load;
config.onFinishSave = preferences.save;
const nativeEdit = config.embedded && window.webkit?.messageHandlers?.scanitEdit;
if (nativeEdit) config.saveNativeFinish = (payload) => nativeEdit.postMessage(payload);
const requestedThumbnail = config.embedded && bridge.available && window.__SCANIT_CONFIG__?.captureThumbnail === true;
let thumbnailSent = false;
const app = new ViewerApp({
  root, config,
  onState: (state, message) => {
    bridge.state(state, message);
    if (state !== 'loaded' || !requestedThumbnail || thumbnailSent) return;
    try {
      const jpeg = app.viewer.createThumbnail();
      if (jpeg) {
        bridge.thumbnail(jpeg);
        thumbnailSent = true;
      }
    } catch {
      // Si la captura del lienzo falla, la ficha conserva la foto del recorrido.
    }
  },
});
bridge.ready();
if (configError) {
  app.showError(configError instanceof ViewerError ? configError.message : 'Configuración no válida.');
} else if (!config.apiBaseUrl) {
  app.showError('Falta la URL del backend: define VITE_SCANIT_API_BASE_URL al construir el visor.');
} else if (config.scanId) {
  app.load(config.scanId);
}
