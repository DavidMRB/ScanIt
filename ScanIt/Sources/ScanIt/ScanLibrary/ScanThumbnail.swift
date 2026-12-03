import Foundation
#if canImport(ImageIO)
import ImageIO
import UniformTypeIdentifiers
#endif

enum ScanThumbnail {
    static let width = 384

    static func fromPhoto(_ url: URL) throws -> Data {
        #if canImport(ImageIO)
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
              let image = CGImageSourceCreateThumbnailAtIndex(source, 0, [
                kCGImageSourceCreateThumbnailFromImageAlways: true,
                kCGImageSourceCreateThumbnailWithTransform: true,
                kCGImageSourceThumbnailMaxPixelSize: width,
              ] as CFDictionary) else { throw ScanLibrary.StorageError.invalidThumbnail }
        let data = NSMutableData()
        guard let destination = CGImageDestinationCreateWithData(data as CFMutableData, UTType.jpeg.identifier as CFString, 1, nil)
        else { throw ScanLibrary.StorageError.invalidThumbnail }
        CGImageDestinationAddImage(destination, image, [kCGImageDestinationLossyCompressionQuality: 0.8] as CFDictionary)
        guard CGImageDestinationFinalize(destination) else { throw ScanLibrary.StorageError.invalidThumbnail }
        return data as Data
        #else
        throw ScanLibrary.StorageError.invalidThumbnail
        #endif
    }
}
