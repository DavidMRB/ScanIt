import Foundation

/// Indicadores de calidad de un frame, medidos sobre una versión reducida en
/// escala de grises.
struct FrameQuality: Codable, Sendable {
    /// Varianza del Laplaciano de 4 vecinos; baja = desenfocado.
    let blurVariance: Double
    /// Luminancia media 0...255.
    let meanLuma: Double
}

enum FrameQualityAssessor {
    /// `luma` es `width * height` bytes en orden de filas.
    static func assess(luma: [UInt8], width: Int, height: Int) -> FrameQuality {
        precondition(luma.count == width * height && width >= 3 && height >= 3)
        var sum = 0.0
        for v in luma { sum += Double(v) }
        let mean = sum / Double(luma.count)

        var lapSum = 0.0
        var lapSquares = 0.0
        var n = 0.0
        for y in 1..<(height - 1) {
            for x in 1..<(width - 1) {
                let i = y * width + x
                let lap = 4 * Double(luma[i]) - Double(luma[i - 1]) - Double(luma[i + 1])
                    - Double(luma[i - width]) - Double(luma[i + width])
                lapSum += lap
                lapSquares += lap * lap
                n += 1
            }
        }
        let lapMean = lapSum / n
        return FrameQuality(blurVariance: lapSquares / n - lapMean * lapMean, meanLuma: mean)
    }
}
