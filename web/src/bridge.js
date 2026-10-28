/**
 * Puente hacia la app iOS. Solo SALE información (estado de carga) hacia el
 * `WKScriptMessageHandler` llamado `scanitViewer`; el código nativo no llama a
 * funciones del visor (la configuración se inyecta al cargar la página). Los
 * mensajes llevan únicamente textos de estado propios del visor: nunca URLs
 * prefirmadas ni datos del modelo.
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
    /** @param {'idle'|'loading'|'loaded'|'error'} state @param {string} message */
    state: (state, message) => post({ type: 'state', state, message }),
  };
}
