import { ViewerError } from './errors.js';
import { normalizeFinishes } from './finishPreferences.js';

export function parseFinishDesign(data) {
  if (!data || !Number.isSafeInteger(data.revision) || data.revision < 0
    || !data.surfaces || typeof data.surfaces !== 'object' || Array.isArray(data.surfaces)) return null;
  return { revision: data.revision, surfaces: normalizeFinishes(data.surfaces) };
}

export async function saveFinishDesign({ apiBaseUrl, scanId, jobId, revision, surfaces, fetchImpl, signal, native, credential }) {
  let response;
  const payload = JSON.stringify({ job_id: jobId, revision, surfaces: normalizeFinishes(surfaces) });
  const token = native ? null : credential();
  try {
    response = native ? await native(payload) : await fetchImpl(`${apiBaseUrl}/scans/${encodeURIComponent(scanId)}/finishes`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json', Authorization: `Bearer ${token}` },
      cache: 'no-store',
      credentials: 'omit',
      signal,
      body: payload,
    });
  } catch (error) {
    if (signal.aborted || native) throw new ViewerError('EDIT_NATIVE_CANCELLED', error?.message ?? String(error));
    throw new ViewerError('FINISH_SAVE_UNREACHABLE', 'No se pudo conectar con el backend para guardar los acabados.');
  }
  const data = native ? response.body : await response.json().catch(() => null);
  if (native ? !(response.status >= 200 && response.status < 300) : !response.ok) {
    throw new ViewerError(data?.error_code ?? 'FINISH_SAVE_FAILED', data?.message ?? 'El backend no pudo guardar los acabados.');
  }
  const design = parseFinishDesign(data);
  if (!design) throw new ViewerError('FINISH_SAVE_INVALID', 'El backend no confirmó el diseño guardado.');
  return design;
}
