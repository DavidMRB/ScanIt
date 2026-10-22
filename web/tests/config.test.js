import { describe, expect, it } from 'vitest';
import { normalizeBaseUrl, resolveConfig, validateScanId } from '../src/config.js';

describe('configuración', () => {
  it('normaliza la URL base y quita la barra final', () => {
    expect(normalizeBaseUrl('http://192.168.1.50:8000/')).toBe('http://192.168.1.50:8000');
    expect(normalizeBaseUrl(' https://api.example.com/base// ')).toBe('https://api.example.com/base');
  });

  it.each(['', 'no es url', 'ftp://x', 'javascript:alert(1)', 'https://u:p@x.test', 'https://x.test?a=1', 'https://x.test#h'])(
    'rechaza una URL base no válida: %s',
    (value) => {
      expect(() => normalizeBaseUrl(value)).toThrowError(expect.objectContaining({ code: 'INVALID_API_BASE_URL' }));
    },
  );

  it('valida el identificador del escaneo igual que el backend', () => {
    expect(validateScanId('scan-0123456789ab')).toBe('scan-0123456789ab');
    for (const bad of ['', null, undefined, '../x', 'a b', 'x'.repeat(65), 'scan/1']) {
      expect(() => validateScanId(bad)).toThrowError(expect.objectContaining({ code: 'INVALID_SCAN_ID' }));
    }
  });

  it('toma la URL del backend de la configuración de construcción y el escaneo de ?scan=', () => {
    const config = resolveConfig({ search: '?scan=scan-1', env: { VITE_SCANIT_API_BASE_URL: 'http://b.test:8000/' } });
    expect(config).toEqual({ apiBaseUrl: 'http://b.test:8000', scanId: 'scan-1' });
  });

  it('sin configuración no inventa una URL', () => {
    expect(resolveConfig({ search: '', env: {} })).toEqual({ apiBaseUrl: null, scanId: null });
  });

  it('?api= solo se admite en desarrollo (un enlace no puede apuntar el visor a otro backend)', () => {
    const search = '?api=https://evil.test&scan=scan-1';
    expect(resolveConfig({ search, env: { VITE_SCANIT_API_BASE_URL: 'http://b.test' } }).apiBaseUrl).toBe('http://b.test');
    expect(resolveConfig({ search, env: { DEV: true, VITE_SCANIT_API_BASE_URL: 'http://b.test' } }).apiBaseUrl).toBe('https://evil.test');
  });
});
