import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const WEB = process.cwd(); // `npm test` se ejecuta desde web/

function files(dir, extensions) {
  return readdirSync(dir).flatMap((name) => {
    if (['node_modules', 'dist', 'fixtures', 'test-results'].includes(name)) return [];
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return files(path, extensions);
    return extensions.some((e) => name.endsWith(e)) ? [path] : [];
  });
}

const sources = files(join(WEB, 'src'), ['.js', '.css']).concat(join(WEB, 'index.html'));
const read = (path) => readFileSync(path, 'utf8');

describe('el frontend no contiene credenciales ni URLs permanentes de R2', () => {
  it('no menciona las claves de R2 ni el endpoint del bucket', () => {
    const forbidden = [
      /SCANIT_R2/i, /R2_ACCESS/i, /R2_SECRET/i, /access[_-]?key/i, /secret[_-]?access/i,
      /r2\.cloudflarestorage\.com/i, /r2\.dev/i, /X-Amz-/i, /AWS4-HMAC/i, /BEGIN [A-Z ]*PRIVATE KEY/,
    ];
    for (const file of sources) {
      const text = read(file);
      for (const pattern of forbidden) expect(text, `${file} contiene ${pattern}`).not.toMatch(pattern);
    }
  });

  it('no usa almacenamiento persistente del navegador (las URLs prefirmadas viven solo en memoria)', () => {
    const forbidden = [/localStorage/, /sessionStorage/, /indexedDB/, /document\.cookie/, /caches\./, /serviceWorker/];
    for (const file of sources) {
      const text = read(file);
      for (const pattern of forbidden) expect(text, `${file} usa ${pattern}`).not.toMatch(pattern);
    }
  });

  it('no escribe nada en la consola (una URL prefirmada es una credencial temporal)', () => {
    for (const file of sources) expect(read(file), file).not.toMatch(/console\.(log|debug|info|warn|error|trace)/);
  });

  it('no hay variables de entorno de construcción con secretos', () => {
    for (const file of sources) {
      const names = [...read(file).matchAll(/import\.meta\.env\.([A-Z0-9_]+)/g)].map((m) => m[1]);
      for (const name of names) expect(['VITE_SCANIT_API_BASE_URL', 'DEV']).toContain(name);
    }
  });

  it('las peticiones al backend y al bucket no envían cookies ni usan la caché HTTP', () => {
    const text = ['modelsApi.js', 'assetLoader.js'].map((n) => read(join(WEB, 'src', n))).join('\n');
    expect(text.match(/credentials: 'omit'/g)).toHaveLength(2);
    expect(text.match(/cache: 'no-store'/g)).toHaveLength(2);
  });

  it('el HTML no envía el referente (las URLs firmadas no deben filtrarse)', () => {
    expect(read(join(WEB, 'index.html'))).toMatch(/name="referrer" content="no-referrer"/);
  });
});
