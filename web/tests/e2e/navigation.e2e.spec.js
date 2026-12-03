import { expect, test } from '@playwright/test';
import { API, SCAN_ID, mockBackend, paintedPixels, pixelDiff } from './support.js';

const SCREENSHOT = process.env.SCANIT_E2E_SCREENSHOT_NAV; // opcional: ruta base para inspección visual

async function open(page, options, path = `/?scan=${SCAN_ID}`) {
  const calls = await mockBackend(page, options);
  await page.goto(path);
  await expect(page.locator('[data-role="status"]')).toHaveAttribute('data-state', 'loaded');
  await expect(page.locator('[data-role="mode-walk"]')).toBeEnabled();
  return calls;
}

const stageShot = async (page) => (await page.locator('[data-role="stage"]').screenshot()).toString('base64');

test.describe('escritorio', () => {
  test.use({ viewport: { width: 1200, height: 760 } });

  test('las mediciones del resultado se ven sobre el modelo y en la lista con su estado y error', async ({ page }) => {
    await open(page);
    const items = page.locator('[data-role="measurement-list"] > li');
    await expect(items).toHaveCount(7);
    await expect(items.first()).toContainText('Longitud de wall-1');
    await expect(items.first()).toContainText('4.000 m');
    await expect(items.first()).toContainText('Escala por referencia');
    await expect(items.first()).toContainText('M_real 4.050 m · error 0.050 m (1.23 %)');

    // Etiquetas proyectadas sobre la vista 3D, dentro de ella y con el valor.
    const labels = page.locator('.labels .label');
    await expect(labels).toHaveCount(7);
    await expect(page.locator('.labels [data-measurement="room-height"]')).toHaveText('Altura (suelo a techo): 2.500 m');
    const stage = await page.locator('[data-role="stage"]').boundingBox();
    const visible = await labels.evaluateAll((els) => els.filter((el) => el.style.display !== 'none').map((el) => {
      const r = el.getBoundingClientRect();
      return { text: el.textContent, x: r.x + r.width / 2, y: r.y + r.height / 2 };
    }));
    expect(visible.length).toBeGreaterThanOrEqual(3);
    for (const l of visible) {
      expect(l.x).toBeGreaterThan(stage.x - 5);
      expect(l.x).toBeLessThan(stage.x + stage.width + 5);
      expect(l.y).toBeGreaterThan(stage.y - 5);
      expect(l.y).toBeLessThan(stage.y + stage.height + 5);
    }
    expect(visible.some((l) => l.text === 'Longitud de wall-1: 4.000 m')).toBe(true);

    if (SCREENSHOT) await page.screenshot({ path: `${SCREENSHOT}-desktop.png` });
  });

  test('"Mostrar en el modelo" oculta las etiquetas y "Ver en el modelo" resalta una medición', async ({ page }) => {
    await open(page);
    await page.locator('[data-role="measurement-list"] > li').first().getByRole('button', { name: 'Ver en el modelo' }).click();
    await expect(page.locator('.label.selected')).toHaveAttribute('data-measurement', 'wall-1-length');
    await page.getByLabel('Mostrar en el modelo').uncheck();
    await expect(page.locator('.labels .label').first()).toBeHidden();
    await page.getByLabel('Mostrar en el modelo').check();
    await expect(page.locator('.labels .label').first()).toBeVisible();
  });

  test('un modelo sin escala muestra sus mediciones sin escala y en u.a.', async ({ page }) => {
    await open(page, { glb: 'room-points.glb', result: 'result-unscaled.json' });
    const height = page.locator('[data-role="measurement-list"] > li[data-measurement="room-height"]');
    await expect(height).toHaveAttribute('data-status', 'unscaled');
    await expect(height).toContainText('2.500 u.a. (sin escala)');
    await expect(height).toContainText('Sin escala');
    await expect(height).toContainText('no se puede calcular sin escala métrica');
    await expect(page.locator('.label-unscaled').first()).toContainText('u.a.');
  });

  test('recorrido: con el teclado se avanza por dentro de la habitación y la vista cambia', async ({ page }) => {
    await open(page);
    await page.getByRole('button', { name: 'Recorrido' }).click();
    await expect(page.getByRole('button', { name: 'Recorrido' })).toHaveAttribute('aria-pressed', 'true');
    await expect(page.locator('[data-role="joystick"]')).toBeVisible();
    const height = page.getByLabel('Altura de ojos (cm)');
    await expect(height).toHaveValue('160');
    await height.fill('145.5');
    await page.getByRole('button', { name: 'Aplicar' }).click();
    await expect(height).toHaveValue('145,5');
    await page.waitForTimeout(300);
    const start = await stageShot(page);
    expect((await paintedPixels(page)).painted).toBeGreaterThan(5000);          // se ve el interior de la habitación
    if (SCREENSHOT) await page.screenshot({ path: `${SCREENSHOT}-walk.png` });

    await page.mouse.move(600, 400);
    await page.keyboard.down('w');
    await page.waitForTimeout(1500);
    await page.keyboard.up('w');
    await page.waitForTimeout(200);
    const moved = await stageShot(page);
    expect(await pixelDiff(page, start, moved)).toBeGreaterThan(0.03);

    // Mantener pulsado mucho tiempo no saca la cámara de la habitación: sigue viéndose el interior.
    await page.keyboard.down('s');
    await page.waitForTimeout(6000);
    await page.keyboard.up('s');
    await page.keyboard.down('a');
    await page.waitForTimeout(4000);
    await page.keyboard.up('a');
    await page.waitForTimeout(200);
    expect((await paintedPixels(page)).painted).toBeGreaterThan(5000);

    // Arrastrar gira la vista.
    const before = await stageShot(page);
    await page.mouse.move(600, 400);
    await page.mouse.down();
    await page.mouse.move(450, 400, { steps: 8 });
    await page.mouse.up();
    await page.waitForTimeout(200);
    expect(await pixelDiff(page, before, await stageShot(page))).toBeGreaterThan(0.05);

    await page.getByRole('button', { name: 'Inspección' }).click();
    await expect(page.locator('[data-role="joystick"]')).toBeHidden();
    expect((await paintedPixels(page)).painted).toBeGreaterThan(500);
  });

  test('medir: dos clics sobre el modelo dan una distancia con su estado de validación', async ({ page }) => {
    await open(page);
    await page.getByRole('button', { name: 'Medir' }).click();
    await expect(page.locator('[data-role="measure-bar"]')).toBeVisible();
    const box = await page.locator('[data-role="stage"]').boundingBox();
    const cx = box.x + box.width / 2;
    const cy = box.y + box.height / 2;
    await page.mouse.click(cx - 80, cy);
    await expect(page.locator('[data-role="measure-result"]')).toContainText('Toca el segundo punto');
    await page.mouse.click(cx + 120, cy);
    const result = page.locator('[data-role="measure-result"]');
    await expect(result).toContainText(/Distancia: \d+\.\d{3} m · Escala por referencia/);
    await expect(page.locator('.label-user')).toHaveCount(1);
    expect(await result.getAttribute('data-status')).toBe('validated');

    // Arrastrar para orbitar no mide.
    await page.mouse.move(cx, cy);
    await page.mouse.down();
    await page.mouse.move(cx + 60, cy + 20, { steps: 5 });
    await page.mouse.up();
    await expect(result).toContainText('Distancia:');

    await page.getByRole('button', { name: 'Borrar' }).click();
    await expect(result).toHaveText('');
    await expect(page.locator('.label-user')).toHaveCount(0);
  });

  test('medir sin escala da unidades arbitrarias, nunca metros', async ({ page }) => {
    await open(page, { glb: 'room-points.glb', result: 'result-unscaled.json' });
    await page.getByRole('button', { name: 'Medir' }).click();
    const box = await page.locator('[data-role="stage"]').boundingBox();
    // La nube de puntos es dispersa: se prueba una rejilla hasta fijar dos puntos.
    let found = 0;
    for (let y = box.y + box.height * 0.3; y < box.y + box.height * 0.8 && found < 2; y += 14) {
      for (let x = box.x + box.width * 0.25; x < box.x + box.width * 0.75 && found < 2; x += 14) {
        await page.mouse.click(x, y);
        found = (await page.locator('.label-user').count()) > 0 && (await page.locator('[data-role="measure-result"]').textContent()).includes('Distancia') ? 2 : found;
      }
    }
    const text = await page.locator('[data-role="measure-result"]').textContent();
    expect(text).toMatch(/Distancia: \d+\.\d{3} u\.a\. \(sin escala\) · Sin escala/);
    expect(text).not.toMatch(/\d m\b/);
  });
});

test.describe('móvil embebido (WKWebView)', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 });

  async function embedded(page, options) {
    await mockBackend(page, options);
    await page.addInitScript(({ api, scan }) => {
      window.__SCANIT_CONFIG__ = { apiBaseUrl: api, scanId: scan, embedded: true };
    }, { api: API, scan: SCAN_ID });
    await page.goto('/');
    await expect(page.locator('[data-role="status"]')).toHaveAttribute('data-state', 'loaded');
    await expect(page.locator('[data-role="mode-walk"]')).toBeEnabled();
  }

  test('los modos son tocables y la lista de mediciones está en la hoja', async ({ page }) => {
    await embedded(page);
    await page.getByRole('button', { name: 'Información del modelo' }).tap();
    await expect(page.locator('[data-role="measurement-list"] > li')).toHaveCount(7);
    await expect(page.locator('[data-role="measurement-list"] > li').first()).toContainText('Escala por referencia');
    await page.getByRole('button', { name: 'Información del modelo' }).tap();
    if (SCREENSHOT) await page.screenshot({ path: `${SCREENSHOT}-mobile.png` });
  });

  test('recorrido táctil: el joystick virtual mueve la cámara', async ({ page }) => {
    await embedded(page);
    await page.getByRole('button', { name: 'Abrir menú del visor' }).tap();
    await page.getByRole('button', { name: 'Recorrido' }).tap();
    const joystick = page.locator('[data-role="joystick"]');
    await expect(joystick).toBeVisible();
    const sheet = page.locator('[data-role="sheet-toggle"]');
    await sheet.tap();
    await expect(joystick).toBeHidden();
    await sheet.tap();
    await expect(joystick).toBeVisible();
    await page.getByRole('button', { name: 'Abrir menú del visor' }).tap();
    const height = page.getByLabel('Estatura de la persona (cm)');
    await expect(height).toHaveValue('175');
    await height.fill('135.5');
    await page.getByRole('button', { name: 'Aplicar' }).tap();
    await expect(height).toHaveValue('135,5');
    await page.getByRole('button', { name: 'Cerrar menú' }).tap();
    await page.waitForTimeout(300);
    const start = await stageShot(page);
    const box = await joystick.boundingBox();
    const cx = box.x + box.width / 2;
    const cy = box.y + box.height / 2;
    const cdp = await page.context().newCDPSession(page);
    const send = (type, x, y) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x, y, id: 0 }] });
    await send('touchStart', cx, cy);
    await send('touchMove', cx, cy - 50);          // hacia arriba: avanzar
    await page.waitForTimeout(1200);
    await send('touchEnd');
    await page.waitForTimeout(200);
    expect(await pixelDiff(page, start, await stageShot(page))).toBeGreaterThan(0.03);
    // El pomo vuelve al centro al soltar.
    expect(await page.locator('.joystick .knob').evaluate((el) => el.style.transform)).toBe('');
    if (SCREENSHOT) await page.screenshot({ path: `${SCREENSHOT}-mobile-walk.png` });
  });

  test('medir con toques: dos toques dan la distancia y la medición aparece con su estado', async ({ page }) => {
    await embedded(page);
    await page.getByRole('button', { name: 'Abrir menú del visor' }).tap();
    await page.getByRole('button', { name: 'Medir' }).tap();
    await page.touchscreen.tap(120, 420);
    await page.touchscreen.tap(300, 430);
    await expect(page.locator('[data-role="measure-result"]')).toContainText(/Distancia: \d+\.\d{3} m · Escala por referencia/);
    await expect(page.locator('.label-user')).toHaveCount(1);
  });
});
