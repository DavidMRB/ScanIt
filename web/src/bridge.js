/**
 * Puente hacia la app iOS por `scanitViewer`. Envía estados de carga y,
 * cuando la app la solicita, una miniatura JPEG de la vista del modelo.
 * La configuración se inyecta al cargar la página.
 *
 * Fuera de la app (navegador normal) no hace nada.
 *
 * @param {Window & { webkit?: any }} win
 */
export function createNativeBridge(win) {
  const handler = win?.webkit?.messageHandlers?.scanitViewer;
  const post = (message) => {
    try {
      handler?.postMessage(message);
    } catch {
      // El puente es informativo: un fallo del lado nativo no debe romper el visor.
    }
  };
  return {
    available: Boolean(handler),
    ready: () => post({ type: 'ready' }),
    closeViewer: () => post({ type: 'closeViewer' }),
    authorizeViewer: () => post({ type: 'authorizeViewer' }),
    /** @param {'idle'|'loading'|'loaded'|'error'} state @param {string} message */
    state: (state, message) => post({ type: 'state', state, message }),
    /** @param {string} jpeg */
    thumbnail: (jpeg) => post({ type: 'thumbnail', jpeg }),
    finishes: (surfaces) => post({ type: 'finishes', surfaces }),
  };
}
