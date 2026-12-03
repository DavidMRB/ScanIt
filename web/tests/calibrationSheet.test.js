import { afterEach, describe, expect, it, vi } from 'vitest';
import { ViewerApp } from '../src/app.js';
import { buildSheetUrl, sheetFilename } from '../src/calibrationSheet.js';
import { ModelViewer } from '../src/viewer.js';
import { API, fakeRenderer } from './helpers.js';

const apps = [];
afterEach(() => {
  apps.splice(0).forEach((app) => app.dispose());
  document.body.replaceChildren();
});

function mount({ fetchImpl = vi.fn(), embedded = false, apiBaseUrl = API } = {}) {
  const root = document.createElement('div');
  document.body.append(root);
  const app = new ViewerApp({
    root,
    config: { apiBaseUrl, scanId: null, embedded },
    fetchImpl,
    createViewer: (stage) => new ModelViewer(stage, { createRenderer: fakeRenderer }),
  });
  apps.push(app);
  const q = (role) => root.querySelector(`[data-role="${role}"]`);
  return { app, q };
}

describe('hoja imprimible ArUco', () => {
  it('construye la URL en metros con el papel elegido', () => {
    expect(buildSheetUrl(API, { markerSideCm: '12,5', paper: 'a4' }))
      .toBe(`${API}/calibration-board/sheet.pdf?marker_side_m=0.125&paper=a4`);
    expect(buildSheetUrl(API, { markerSideCm: 10, paper: 'letter' })).toContain('marker_side_m=0.1&paper=letter');
  });

  it('rechaza lados no numéricos y papeles desconocidos', () => {
    expect(() => buildSheetUrl(API, { markerSideCm: 'abc', paper: 'letter' })).toThrow(/centímetros/);
    expect(() => buildSheetUrl(API, { markerSideCm: '0', paper: 'letter' })).toThrow(/centímetros/);
    expect(() => buildSheetUrl(API, { markerSideCm: '10', paper: 'legal' })).toThrow(/Papel/);
  });

  it('lee el nombre de archivo de Content-Disposition', () => {
    expect(sheetFilename('inline; filename="scanit-aruco-x.pdf"')).toBe('scanit-aruco-x.pdf');
    expect(sheetFilename(null)).toBe('scanit-aruco.pdf');
  });

  it('se oculta dentro de la app iOS y sin backend', () => {
    expect(mount({ embedded: true }).q('aruco-sheet').hidden).toBe(true);
    expect(mount({ apiBaseUrl: null }).q('aruco-sheet').hidden).toBe(true);
    expect(mount().q('aruco-sheet').hidden).toBe(false);
  });

  it('pide el PDF al backend y ofrece la descarga', async () => {
    const fetchImpl = vi.fn(async () => new Response(new TextEncoder().encode('%PDF-1.4'), {
      status: 200, headers: { 'content-type': 'application/pdf', 'content-disposition': 'inline; filename="hoja.pdf"' },
    }));
    const { app, q } = mount({ fetchImpl });
    app.calibrationSheet.createObjectURL = () => 'blob:hoja';
    app.calibrationSheet.revokeObjectURL = () => {};
    await app.calibrationSheet.generate();
    expect(fetchImpl).toHaveBeenCalledWith(`${API}/calibration-board/sheet.pdf?marker_side_m=0.1&paper=letter`, { cache: 'no-store' });
    expect(q('aruco-link').hidden).toBe(false);
    expect(q('aruco-link').getAttribute('href')).toBe('blob:hoja');
    expect(q('aruco-link').download).toBe('hoja.pdf');
    expect(q('aruco-status').dataset.state).toBe('loaded');
  });

  it('muestra el error explícito del backend', async () => {
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify({
      error_code: 'MARKER_TOO_LARGE_FOR_PAPER', message: 'Un marcador de 20,0 cm no cabe en papel carta.',
      details: { max_marker_side_m: 0.1349, paper: 'letter' },
    }), { status: 400, headers: { 'content-type': 'application/json' } }));
    const { app, q } = mount({ fetchImpl });
    q('aruco-side').value = '20';
    await app.calibrationSheet.generate();
    expect(q('aruco-status').dataset.state).toBe('error');
    expect(q('aruco-status').textContent).toBe('Un marcador de 20,0 cm no cabe en papel carta. Máximo para este papel: 13,5 cm.');
    expect(q('aruco-link').hidden).toBe(true);
  });
});
