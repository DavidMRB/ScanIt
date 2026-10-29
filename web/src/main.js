import './style.css';
import { ViewerApp } from './app.js';
import { createNativeBridge } from './bridge.js';
import { resolveConfig } from './config.js';
import { ViewerError } from './errors.js';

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
const app = new ViewerApp({ root, config, onState: bridge.state });
bridge.ready();
if (configError) {
  app.showError(configError instanceof ViewerError ? configError.message : 'Configuración no válida.');
} else if (!config.apiBaseUrl) {
  app.showError('Falta la URL del backend: define VITE_SCANIT_API_BASE_URL al construir el visor.');
} else if (config.scanId) {
  app.load(config.scanId);
}
