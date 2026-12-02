import SwiftUI

/// Mapa angular de cobertura sobre la cámara (vista cenital).
///
/// Cada sector del anillo es un `wall_N` de `FrameSelector`: porciones iguales de
/// 360° de **rumbo** (hacia dónde apunta el iPhone), no paredes detectadas. Un
/// sector está cubierto cuando acumula `cellTarget` frames aceptados; antes se
/// pinta parcialmente. La flecha marca el rumbo actual. Suelo y techo van en dos
/// indicadores aparte. Solo lee `GuidanceSnapshot`; no toca la `ARSession`.
///
/// Geometría: `yaw = atan2(forward.x, -forward.z)`; el sector `s` cubre
/// `[-180° + s·360°/n, -180° + (s+1)·360°/n)`. Con yaw 0 arriba y creciente
/// en sentido horario, el ángulo de pantalla de SwiftUI es `yaw - 90°`.
struct CoverageMapView: View {
    let snapshot: GuidanceSnapshot
    /// Solo el anillo (sin fondo ni indicadores de suelo/techo), para la barra de contadores.
    var compact = false

    private var sectorCount: Int { snapshot.wallSectorCounts.count }

    var body: some View {
        if compact {
            ring
                .frame(width: 40, height: 40)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(accessibilityText)
        } else {
            fullMap
        }
    }

    private var fullMap: some View {
        VStack(spacing: 6) {
            ring
                .frame(width: 96, height: 96)
            HStack(spacing: 6) {
                pill("Suelo", count: snapshot.floorCount, current: snapshot.currentZone == CaptureZone.floor)
                if snapshot.requiresCeiling {
                    pill("Techo", count: snapshot.ceilingCount, current: snapshot.currentZone == CaptureZone.ceiling)
                }
            }
        }
        .padding(10)
        .background(Theme.dark.opacity(0.75), in: RoundedRectangle(cornerRadius: Theme.corner))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(accessibilityText)
    }

    private var ring: some View {
        ZStack {
            ForEach(0..<sectorCount, id: \.self) { s in
                SectorShape(index: s, count: sectorCount)
                    .fill(sectorColor(snapshot.wallSectorCounts[s]))
                SectorShape(index: s, count: sectorCount)
                    .stroke(Color.white.opacity(0.35), lineWidth: 1)
            }
            if let yaw = snapshot.currentYawDegrees {
                // La flecha apunta hacia arriba cuando yaw = 0, que es la orientación de la
                // geometría del anillo (sector 0 empieza en yaw -180°, abajo).
                Image(systemName: "location.north.fill")
                    .font(.system(size: compact ? 10 : 18, weight: .bold))
                    .foregroundStyle(Color.white)
                    .shadow(radius: 2)
                    .rotationEffect(.degrees(yaw))
            }
        }
    }

    private func sectorColor(_ count: Int) -> Color {
        guard snapshot.cellTarget > 0 else { return Color.white.opacity(0.12) }
        let progress = min(1, Double(count) / Double(snapshot.cellTarget))
        if progress >= 1 { return Theme.primarySoft.opacity(0.9) }
        if progress == 0 { return Color.white.opacity(0.12) }
        return Theme.primarySoft.opacity(0.25 + 0.4 * progress)
    }

    private func pill(_ label: String, count: Int, current: Bool) -> some View {
        let covered = snapshot.cellTarget > 0 && count >= snapshot.cellTarget
        return Text(label.uppercased())
            .font(Theme.serif(.caption2, weight: .bold))
            .tracking(0.6)
            .foregroundStyle(Color.white)
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .background(covered ? Theme.primarySoft.opacity(0.9) : Color.white.opacity(0.12), in: Capsule())
            .overlay(Capsule().stroke(Color.white.opacity(current ? 0.9 : 0), lineWidth: 1.5))
    }

    private var accessibilityText: String {
        let done = snapshot.wallSectorCounts.filter { snapshot.cellTarget > 0 && $0 >= snapshot.cellTarget }.count
        return "Cobertura: \(done) de \(sectorCount) sectores completos"
    }
}

/// Sector del anillo. El sector `index` cubre yaw `[-180° + index·w, -180° + (index+1)·w)`.
private struct SectorShape: Shape {
    let index: Int
    let count: Int

    func path(in rect: CGRect) -> Path {
        let width = 360.0 / Double(max(count, 1))
        let startYaw = -180.0 + Double(index) * width
        let center = CGPoint(x: rect.midX, y: rect.midY)
        let outer = min(rect.width, rect.height) / 2
        var path = Path()
        path.addArc(center: center, radius: outer,
                    startAngle: .degrees(startYaw - 90 + 1), endAngle: .degrees(startYaw + width - 90 - 1),
                    clockwise: false)
        path.addArc(center: center, radius: outer * 0.45,
                    startAngle: .degrees(startYaw + width - 90 - 1), endAngle: .degrees(startYaw - 90 + 1),
                    clockwise: true)
        path.closeSubpath()
        return path
    }
}
