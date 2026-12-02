import { GLTFExporter } from 'three/addons/exporters/GLTFExporter.js';

export async function exportModel(model) {
  const copy = model.clone(true);
  copy.traverse((object) => {
    if (!object.material) return;
    const material = object.material;
    object.material = Array.isArray(material) ? material.map((entry) => entry.clone()) : material.clone();
    // Los grupos de materiales de Estructura pueden cambiar mientras se exporta.
    if (object.name === 'structure') object.geometry = object.geometry.clone();
  });
  const binary = await new GLTFExporter().parseAsync(copy, { binary: true, onlyVisible: true });
  return new Blob([binary], { type: 'model/gltf-binary' });
}

export function downloadModel(blob, filename) {
  const href = URL.createObjectURL(blob);
  const download = document.createElement('a');
  download.href = href;
  download.download = filename;
  document.body.append(download);
  try {
    download.click();
  } finally {
    download.remove();
    // WebKit y los navegadores de escritorio abren el blob después del evento.
    setTimeout(() => URL.revokeObjectURL(href), 60_000);
  }
}
