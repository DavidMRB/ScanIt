import { ViewerError } from './errors.js';

/**
 * Descarga un artefacto con su URL prefirmada vigente. Si la URL caducó (el
 * almacenamiento responde 401/403, o el navegador reporta un fallo de red porque
 * la respuesta de error no lleva cabeceras CORS) pide URLs nuevas al backend y
 * reintenta UNA vez. Nunca incluye la URL en los errores.
 *
 * @param {import('./artifactSession.js').ArtifactSession} session
 * @param {string} name
 * @param {{ fetchImpl?: typeof fetch, onProgress?: (fraction: number | null) => void, signal?: AbortSignal }} [options]
 * @returns {Promise<{ bytes: Uint8Array, artifact: import('./modelsApi.js').Artifact }>}
 */
export async function downloadArtifact(session, name, { fetchImpl = globalThis.fetch, onProgress, signal } = {}) {
  let artifact = await session.getArtifact(name);
  for (let attempt = 0; attempt < 2; attempt += 1) {
    let response;
    try {
      // Sin cookies ni caché: la URL es una credencial temporal.
      response = await fetchImpl(artifact.url, { credentials: 'omit', cache: 'no-store', signal });
    } catch (cause) {
      if (signal?.aborted) throw cause;
      if (attempt === 0) {
        artifact = await session.getArtifact(name, { forceRefresh: true });
        continue;
      }
      throw new ViewerError('DOWNLOAD_NETWORK', `No se pudo descargar ${name} (red, CORS del bucket o URL caducada).`, { cause });
    }
    if ((response.status === 401 || response.status === 403) && attempt === 0) {
      artifact = await session.getArtifact(name, { forceRefresh: true });
      continue;
    }
    if (!response.ok) {
      const expired = response.status === 401 || response.status === 403;
      throw new ViewerError(
        expired ? 'DOWNLOAD_DENIED' : 'DOWNLOAD_FAILED',
        expired ? `El almacenamiento rechazó la descarga de ${name} incluso con una URL nueva.` : `La descarga de ${name} falló (HTTP ${response.status}).`,
        { status: response.status },
      );
    }
    const bytes = await readBody(response, artifact.sizeBytes, onProgress);
    await verifyIntegrity(bytes, artifact);
    return { bytes, artifact };
  }
  throw new ViewerError('DOWNLOAD_FAILED', `La descarga de ${name} falló.`);
}

/**
 * @param {Response} response
 * @param {number | null} expectedSize
 * @param {((fraction: number | null) => void) | undefined} onProgress
 */
async function readBody(response, expectedSize, onProgress) {
  const total = Number(response.headers?.get?.('content-length')) || expectedSize || 0;
  if (!response.body?.getReader) {
    const bytes = new Uint8Array(await response.arrayBuffer());
    onProgress?.(1);
    return bytes;
  }
  const reader = response.body.getReader();
  /** @type {Uint8Array[]} */
  const chunks = [];
  let received = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    received += value.length;
    onProgress?.(total ? Math.min(received / total, 1) : null);
  }
  const bytes = new Uint8Array(received);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.length;
  }
  return bytes;
}

/** Comprueba tamaño y SHA-256 con los valores que publica el backend. */
async function verifyIntegrity(bytes, artifact) {
  if (artifact.sizeBytes !== null && bytes.length !== artifact.sizeBytes) {
    throw new ViewerError('INTEGRITY_FAILED', `${artifact.name} mide ${bytes.length} bytes; se esperaban ${artifact.sizeBytes}.`);
  }
  // `crypto.subtle` solo existe en contextos seguros (https o localhost).
  if (artifact.sha256 && globalThis.crypto?.subtle) {
    const digest = await globalThis.crypto.subtle.digest('SHA-256', bytes);
    const hex = [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('');
    if (hex !== artifact.sha256) {
      throw new ViewerError('INTEGRITY_FAILED', `El contenido de ${artifact.name} no coincide con su huella SHA-256.`);
    }
  }
}
