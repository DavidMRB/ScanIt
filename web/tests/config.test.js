import { describe, expect, it } from 'vitest';
import { normalizeBaseUrl, resolveConfig, validateScanId } from '../src/config.js';

describe('configuración', () => {
  it('la configuración inyectada por la app iOS tiene prioridad y se admite en producción', () => {
    const injected = { apiBaseUrl: 'http://192.168.1.50:8000/', scanId: 'scan-9', embedded: true };
    const config = resolveConfig({ search: '?scan=otro&api=https://evil.test', env: { VITE_SCANIT_API_BASE_URL: 'http://b.test' }, injected });
    expect(config).toEqual({ apiBaseUrl: 'http://192.168.1.50:8000', scanId: 'scan-9', embedded: true });
  });

  it('la configuración inyectada se valida igual que cualquier otra', () => {
    expect(() => resolveConfig({ injected: { apiBaseUrl: 'javascript:alert(1)', scanId: 'scan-1' } })).toThrowError(expect.objectContaining({ code: 'INVALID_API_BASE_URL' }));
    expect(() => resolveConfig({ injected: { apiBaseUrl: 'http://b.test', scanId: '../x' } })).toThrowError(expect.objectContaining({ code: 'INVALID_SCAN_ID' }));
  });

  it('embedded solo es verdadero si la app lo indica explícitamente', () => {
    expect(resolveConfig({ search: '?embedded=true', injected: { embedded: 'yes' } }).embedded).toBe(false);
  });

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
    expect(config).toEqual({ apiBaseUrl: 'http://b.test:8000', scanId: 'scan-1', embedded: false });
  });

  it('sin configuración no inventa una URL', () => {
    expect(resolveConfig({ search: '', env: {} })).toEqual({ apiBaseUrl: null, scanId: null, embedded: false });
  });

  it('?api= solo se admite en desarrollo (un enlace no puede apuntar el visor a otro backend)', () => {
    const search = '?api=https://evil.test&scan=scan-1';
    expect(resolveConfig({ search, env: { VITE_SCANIT_API_BASE_URL: 'http://b.test' } }).apiBaseUrl).toBe('http://b.test');
    expect(resolveConfig({ search, env: { DEV: true, VITE_SCANIT_API_BASE_URL: 'http://b.test' } }).apiBaseUrl).toBe('https://evil.test');
  });
});
