import { Color, SRGBColorSpace } from 'three';
import { FINISHES } from './surfaceFinishes.js';
import { HEX_COLOR, normalizeFinishes } from './finishPreferences.js';

export class FinishesPanel {
  constructor(root, { onSave, onPublish, onExport }) {
    const q = (role) => root.querySelector(`[data-role="${role}"]`);
    this.details = q('finishes');
    this.surface = q('finish-surface');
    this.texture = q('finish-texture');
    this.hue = q('finish-hue');
    this.tone = q('finish-tone');
    this.hex = q('finish-color');
    this.sample = q('finish-sample');
    this.saveButton = q('finish-save');
    this.exportButton = q('finish-export');
    this.status = q('finish-status');
    this.onSave = onSave;
    this.onPublish = onPublish;
    this.onExport = onExport;
    this.generation = 0;
    this.saveButton.addEventListener('click', () => this.publish());
    this.exportButton.addEventListener('click', () => this.export());
    this.texture.append(...Object.entries(FINISHES).map(([key, { label }]) => new Option(label, key)));
    this.surface.addEventListener('change', () => this.render());
    this.texture.addEventListener('change', () => this.update({ texture: this.texture.value }));
    for (const slider of [this.hue, this.tone]) {
      slider.addEventListener('input', () => {
        if (slider === this.hue && !this.saturation) this.saturation = 0.72;
        this.setColorFromSliders();
      });
      slider.addEventListener('change', () => this.save());
    }
    this.hex.addEventListener('change', () => {
      const input = this.hex.value.trim();
      if (input && !HEX_COLOR.test(input)) {
        this.hex.setCustomValidity('Usa un color hexadecimal de seis dígitos, por ejemplo #3A5416.');
        this.hex.reportValidity();
        return;
      }
      this.hex.setCustomValidity('');
      this.update({ color: input.toUpperCase() });
      this.render();
    });
    this.hex.addEventListener('input', () => this.hex.setCustomValidity(''));
    q('finish-reset').addEventListener('click', () => {
      this.update({ texture: '', color: '' });
      this.render();
    });
    this.load(null, null, {});
  }

  load(finishes, scanId, saved, design = null) {
    this.generation += 1;
    this.revision = design?.revision ?? null;
    this.saving = this.exporting = false;
    this.editVersion = 0;
    this.status.textContent = '';
    this.finishes = finishes;
    this.scanId = scanId;
    this.values = new Map();
    this.details.open = false;
    const surfaces = finishes?.surfaces ?? [];
    this.surface.replaceChildren(...surfaces.map(({ id, label }) => new Option(label, id)));
    const preferences = normalizeFinishes(design?.revision > 0 ? design.surfaces : saved);
    for (const { id } of surfaces) {
      const entry = preferences[id];
      if (entry) {
        this.values.set(id, entry);
        finishes.set(id, entry);
      }
    }
    this.render();
    this.renderActions();
  }

  setLayer(layer) {
    this.details.hidden = !this.finishes || !['structure', 'both'].includes(layer);
    if (this.details.hidden) this.details.open = false;
  }

  render() {
    const finish = this.values.get(this.surface.value);
    this.texture.value = finish?.texture ?? '';
    this.hex.value = finish?.color ?? '';
    this.hex.setCustomValidity('');
    const color = finish?.color
      ? new Color(finish.color).getHSL({}, SRGBColorSpace)
      : { h: 0, s: 0.72, l: 0.55 };
    this.saturation = color.s;
    this.hue.value = Math.min(Math.round(color.h * 360), 359);
    this.tone.value = Math.round(color.l * 100);
    this.renderSample();
  }

  renderSample() {
    this.sample.style.backgroundColor = this.hex.value || 'transparent';
    this.tone.style.setProperty('--finish-mid', `hsl(${this.hue.value} ${this.saturation * 100}% 50%)`);
  }

  setColorFromSliders() {
    const color = new Color().setHSL(Number(this.hue.value) / 360, this.saturation, Number(this.tone.value) / 100, SRGBColorSpace);
    this.hex.value = `#${color.getHexString().toUpperCase()}`;
    this.renderSample();
    this.update({ color: this.hex.value }, false);
  }

  update(change, persist = true) {
    const id = this.surface.value;
    if (!id || !this.finishes) return;
    const value = { texture: '', color: '', ...this.values.get(id), ...change };
    if (value.texture || value.color) this.values.set(id, value);
    else this.values.delete(id);
    this.finishes.set(id, value);
    this.editVersion += 1;
    if (this.revision !== null && !this.saving) this.status.textContent = 'Cambios por guardar.';
    if (persist) this.save();
  }

  save() {
    if (this.scanId) this.onSave(this.scanId, Object.fromEntries(this.values));
  }

  renderActions() {
    this.saveButton.disabled = !this.finishes || this.revision === null || this.saving;
    this.saveButton.title = this.revision === null ? 'Abre el escaneo desde el backend actualizado para guardar.' : '';
    this.exportButton.disabled = !this.finishes || this.exporting;
  }

  async publish() {
    if (this.saveButton.disabled) return;
    const { generation, editVersion, scanId, revision } = this;
    this.saving = true;
    this.status.textContent = 'Guardando acabados…';
    this.renderActions();
    try {
      const design = await this.onPublish(scanId, revision, Object.fromEntries(this.values));
      if (generation !== this.generation) return;
      this.revision = design.revision;
      this.status.textContent = editVersion === this.editVersion ? 'Acabados guardados.' : 'Hay cambios nuevos por guardar.';
    } catch (error) {
      if (generation === this.generation) this.status.textContent = error.message;
    } finally {
      if (generation === this.generation) {
        this.saving = false;
        this.renderActions();
      }
    }
  }

  async export() {
    if (this.exportButton.disabled) return;
    const { generation } = this;
    this.exporting = true;
    this.status.textContent = 'Generando GLB…';
    this.renderActions();
    try {
      await this.onExport(this.scanId);
      if (generation === this.generation) this.status.textContent = 'GLB listo.';
    } catch (error) {
      if (generation === this.generation) this.status.textContent = error.message;
    } finally {
      if (generation === this.generation) {
        this.exporting = false;
        this.renderActions();
      }
    }
  }
}
