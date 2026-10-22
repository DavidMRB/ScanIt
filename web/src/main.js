import './style.css';
import { ViewerApp } from './app.js';
import { resolveConfig } from './config.js';
import { ViewerError } from './errors.js';

const root = document.getElementById('app');
let config = { apiBaseUrl: null, scanId: null };
let configError = null;
try {
  config = resolveConfig({ search: window.location.search, env: import.meta.env });
} catch (error) {
  configError = error;
}

const app = new ViewerApp({ root, config });
if (configError) {
  app.showError( configError instanceof ViewerError ? configError.message : 'Configuración no válida.');
} else if (!config.apiBaseUrl) {
  app.showError( 'Falta la URL del backend: define VITE_SCANIT_API_BASE_URL al construir el visor.');
} else if (config.scanId) {
  app.load(config.scanId);
}
