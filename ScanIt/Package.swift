// swift-tools-version: 6.0

import PackageDescription

let package = Package(
    name: "ScanIt",
    platforms: [
        .iOS(.v17),
        .macOS(.v14),
    ],
    products: [
        // An xtool project should contain exactly one library product,
        // representing the main app.
        .library(
            name: "ScanIt",
            targets: ["ScanIt"]
        ),
    ],
    targets: [
        .target(
            name: "ScanIt",
            // Visor Three.js empaquetado (Task 014): lo genera scripts/build-viewer.sh.
            resources: [.copy("Resources/Viewer")]
        ),
    ]
)
