import SwiftUI

/// Sistema visual de ScanIt, tomado de los diseños de `docs/design/`: paleta teal sobre fondo
/// claro azulado, tipografía serif, tarjetas blancas con esquinas redondeadas y botones
/// principales teal. Solo contiene presentación; no hay lógica de negocio.
enum Theme {
    static let primary = Color(red: 0.043, green: 0.404, blue: 0.447)
    static let primarySoft = Color(red: 0.353, green: 0.647, blue: 0.682)
    static let background = Color(red: 0.969, green: 0.976, blue: 0.992)
    static let tile = Color(red: 0.937, green: 0.953, blue: 0.980)
    static let chip = Color(red: 0.851, green: 0.925, blue: 0.945)
    static let ink = Color(red: 0.102, green: 0.110, blue: 0.125)
    static let muted = Color(red: 0.290, green: 0.333, blue: 0.376)
    static let dark = Color(red: 0.180, green: 0.200, blue: 0.220)
    static let warn = Color(red: 0.72, green: 0.42, blue: 0.05)
    static let warnSoft = Color(red: 0.99, green: 0.93, blue: 0.80)
    static let danger = Color(red: 0.73, green: 0.15, blue: 0.15)
    static let dangerSoft = Color(red: 0.99, green: 0.89, blue: 0.89)

    /// Serif con estilos dinámicos (respeta Dynamic Type).
    static func serif(_ style: Font.TextStyle, weight: Font.Weight = .regular) -> Font {
        .system(style, design: .serif, weight: weight)
    }

    static let corner: CGFloat = 12
}

// MARK: - Contenedores

extension View {
    /// Tarjeta blanca con borde suave, como las del diseño.
    func scanItCard(padding: CGFloat = 16) -> some View {
        self
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color.white, in: RoundedRectangle(cornerRadius: Theme.corner + 4))
            .overlay(RoundedRectangle(cornerRadius: Theme.corner + 4).stroke(Theme.primary.opacity(0.08)))
            .shadow(color: .black.opacity(0.04), radius: 6, y: 2)
    }

    /// Fondo claro de pantalla y tipografía/tinte base.
    func scanItScreen() -> some View {
        self
            .font(Theme.serif(.body))
            .foregroundStyle(Theme.ink)
            .tint(Theme.primary)
            .background(Theme.background.ignoresSafeArea())
    }
}

// MARK: - Cabecera y textos

/// Logo + nombre de la app + sección actual (barra superior de los diseños).
struct ScanItBackActionKey: EnvironmentKey {
    static var defaultValue: (() -> Void)? { nil }
}

extension EnvironmentValues {
    /// Acción de «Atrás» de la pantalla actual; `nil` si no se puede retroceder desde ella.
    var scanItBack: (() -> Void)? {
        get { self[ScanItBackActionKey.self] }
        set { self[ScanItBackActionKey.self] = newValue }
    }
}

struct ScanItHeader: View {
    let subtitle: String
    var onBack: (() -> Void)? = nil
    @Environment(\.scanItBack) private var back

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: "cube")
                .font(.system(size: 18, weight: .semibold))
                .foregroundStyle(Theme.primarySoft)
                .frame(width: 40, height: 40)
                .background(Theme.ink, in: RoundedRectangle(cornerRadius: 10))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 0) {
                Text("ScanIt").font(Theme.serif(.headline, weight: .bold))
                Text(subtitle.uppercased())
                    .font(Theme.serif(.caption2, weight: .bold))
                    .tracking(1.2)
                    .foregroundStyle(Theme.primary)
            }
            Spacer()
            if let action = onBack ?? back {
                Button(action: action) {
                    Label("Atrás", systemImage: "chevron.left")
                        .font(Theme.serif(.subheadline, weight: .semibold))
                        .foregroundStyle(Theme.primary)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 8)
                        .frame(minHeight: onBack == nil ? nil : 44)
                        .background(Theme.chip, in: Capsule())
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
    }
}

/// Texto pequeño en mayúsculas con punto, sobre los títulos (p. ej. «● CALIBRACIÓN ESPACIAL»).
struct Eyebrow: View {
    let text: String

    var body: some View {
        HStack(spacing: 6) {
            Circle().fill(Theme.primary).frame(width: 6, height: 6)
            Text(text.uppercased())
                .font(Theme.serif(.caption2, weight: .bold))
                .tracking(1)
                .foregroundStyle(Theme.primary)
        }
    }
}

/// Título grande + subtítulo, como «Nuevo espacio» / «Tu espacio está listo.».
struct ScreenTitle: View {
    let title: String
    var subtitle: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(Theme.serif(.largeTitle, weight: .bold))
            if let subtitle {
                Text(subtitle).font(Theme.serif(.subheadline)).foregroundStyle(Theme.muted)
            }
        }
    }
}

// MARK: - Chips y tiles

enum ChipTone {
    case info, ok, warn, danger

    fileprivate var foreground: Color {
        switch self {
        case .info, .ok: return Theme.primary
        case .warn: return Theme.warn
        case .danger: return Theme.danger
        }
    }

    fileprivate var background: Color {
        switch self {
        case .info, .ok: return Theme.chip
        case .warn: return Theme.warnSoft
        case .danger: return Theme.dangerSoft
        }
    }
}

/// Píldora de estado (p. ej. «LISTO», «MEDIDAS VALIDADAS»).
struct StatusChip: View {
    let text: String
    var tone: ChipTone = .info

    var body: some View {
        Text(text.uppercased())
            .font(Theme.serif(.caption2, weight: .bold))
            .tracking(0.8)
            .foregroundStyle(tone.foreground)
            .padding(.horizontal, 10)
            .padding(.vertical, 5)
            .background(tone.background, in: Capsule())
    }
}

/// Celda de la ficha técnica: etiqueta pequeña y valor grande.
struct StatTile: View {
    let label: String
    let value: String
    var tone: ChipTone = .info

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(label.uppercased())
                .font(Theme.serif(.caption2, weight: .bold))
                .tracking(0.8)
                .foregroundStyle(Theme.muted)
            Text(value)
                .font(Theme.serif(.title3, weight: .medium))
                .foregroundStyle(tone == .info ? Theme.ink : tone.foreground)
                .minimumScaleFactor(0.7)
                .lineLimit(1)
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.tile, in: RoundedRectangle(cornerRadius: Theme.corner))
    }
}

// MARK: - Fases (pantalla «Construyendo tu espacio»)

enum PhaseState { case done, active, pending, failed }

/// Fila de la lista de fases: icono de estado, título y detalle.
struct PhaseRow: View {
    let state: PhaseState
    let title: String
    let detail: String

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            icon.frame(width: 32, height: 32)
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(Theme.serif(.body, weight: state == .active ? .bold : .regular))
                    .foregroundStyle(titleColor)
                Text(detail)
                    .font(Theme.serif(.footnote))
                    .foregroundStyle(Theme.muted.opacity(state == .pending ? 0.6 : 1))
            }
            Spacer(minLength: 0)
        }
        .accessibilityElement(children: .combine)
    }

    private var titleColor: Color {
        switch state {
        case .active: return Theme.primary
        case .failed: return Theme.danger
        case .pending: return Theme.muted.opacity(0.7)
        case .done: return Theme.ink
        }
    }

    @ViewBuilder
    private var icon: some View {
        switch state {
        case .done:
            Image(systemName: "checkmark")
                .font(.system(size: 14, weight: .bold))
                .foregroundStyle(Theme.primary)
                .frame(width: 32, height: 32)
                .background(Theme.chip, in: RoundedRectangle(cornerRadius: 10))
        case .active:
            ProgressView()
                .tint(.white)
                .frame(width: 32, height: 32)
                .background(Theme.primary, in: RoundedRectangle(cornerRadius: 10))
        case .failed:
            Image(systemName: "exclamationmark")
                .font(.system(size: 14, weight: .bold))
                .foregroundStyle(Theme.danger)
                .frame(width: 32, height: 32)
                .background(Theme.dangerSoft, in: RoundedRectangle(cornerRadius: 10))
        case .pending:
            Circle()
                .stroke(Theme.muted.opacity(0.35), lineWidth: 1.5)
                .frame(width: 22, height: 22)
                .frame(width: 32, height: 32)
                .background(Theme.tile, in: RoundedRectangle(cornerRadius: 10))
        }
    }
}

// MARK: - Botones

/// Botón principal teal a todo el ancho (con tracking amplio, como «COMENZAR ESCANEO»).
struct ScanItPrimaryButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        PrimaryButtonContent(configuration: configuration)
    }

    private struct PrimaryButtonContent: View {
        let configuration: ButtonStyleConfiguration
        @Environment(\.isEnabled) private var isEnabled

        var body: some View {
            configuration.label
                .font(Theme.serif(.headline, weight: .semibold))
                .foregroundStyle(.white)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 16)
                .background(Theme.primary, in: RoundedRectangle(cornerRadius: Theme.corner))
                .opacity(isEnabled ? (configuration.isPressed ? 0.85 : 1) : 0.4)
        }
    }
}

/// Botón secundario gris azulado (p. ej. «Medir», «Compartir», «Pausa»).
struct ScanItSecondaryButtonStyle: ButtonStyle {
    var destructive = false

    func makeBody(configuration: Configuration) -> some View {
        SecondaryButtonContent(configuration: configuration, destructive: destructive)
    }

    private struct SecondaryButtonContent: View {
        let configuration: ButtonStyleConfiguration
        let destructive: Bool
        @Environment(\.isEnabled) private var isEnabled

        var body: some View {
            configuration.label
                .font(Theme.serif(.subheadline, weight: .semibold))
                .foregroundStyle(destructive ? Theme.danger : Theme.muted)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 14)
                .background(Theme.tile.opacity(1), in: RoundedRectangle(cornerRadius: Theme.corner))
                .overlay(RoundedRectangle(cornerRadius: Theme.corner).stroke(Theme.primary.opacity(0.08)))
                .opacity(isEnabled ? (configuration.isPressed ? 0.8 : 1) : 0.4)
        }
    }
}

extension ButtonStyle where Self == ScanItPrimaryButtonStyle {
    static var scanItPrimary: ScanItPrimaryButtonStyle { ScanItPrimaryButtonStyle() }
}

extension ButtonStyle where Self == ScanItSecondaryButtonStyle {
    static var scanItSecondary: ScanItSecondaryButtonStyle { ScanItSecondaryButtonStyle() }
    static var scanItDestructive: ScanItSecondaryButtonStyle { ScanItSecondaryButtonStyle(destructive: true) }
}

// MARK: - Campos

extension View {
    /// Campo de texto con el aspecto de las tarjetas del diseño (reemplaza `.roundedBorder`).
    func scanItField() -> some View {
        self
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .background(Color.white, in: RoundedRectangle(cornerRadius: Theme.corner))
            .overlay(RoundedRectangle(cornerRadius: Theme.corner).stroke(Theme.primary.opacity(0.15)))
    }
}
