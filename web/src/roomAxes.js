/** Ejes de planta: u sigue la base de una pared observada y v es perpendicular. */
export function roomAxes(spatial) {
  const preferred = spatial?.coordinate_system?.plan_reference_wall_id;
  let axis = { x: 1, z: 0, originX: 0, originZ: 0 };
  let bestLength = 0;
  for (const surface of spatial?.surfaces ?? []) {
    if (surface?.kind !== 'wall' || surface.inferred) continue;
    const [a, b] = surface.vertices ?? [];
    if (!a || !b || a[1] !== b[1]) continue;
    let x = b[0] - a[0];
    let z = b[2] - a[2];
    const length = Math.hypot(x, z);
    if (!Number.isFinite(length) || length <= 0 || (surface.id !== preferred && length <= bestLength)) continue;
    if (x < 0 || (x === 0 && z < 0)) {
      x = -x;
      z = -z;
    }
    axis = { x: x / length, z: z / length, originX: a[0], originZ: a[2] };
    bestLength = length;
    if (surface.id === preferred) break;
  }
  return axis;
}

export function planCoordinates(x, z, axis) {
  const dx = x - axis.originX;
  const dz = z - axis.originZ;
  return [dx * axis.x + dz * axis.z, -dx * axis.z + dz * axis.x];
}
