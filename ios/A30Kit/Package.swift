// swift-tools-version:5.9
// A30Kit: everything in the app that is not a view. Builds and tests on macOS with `swift test`,
// so the API models, status rules and history maths are checked without Xcode or a phone.
import PackageDescription

let package = Package(
    name: "A30Kit",
    platforms: [.iOS(.v17), .macOS(.v14)],
    products: [
        .library(name: "A30Kit", targets: ["A30Kit"]),
        .executable(name: "a30-smoke", targets: ["a30-smoke"]),
    ],
    targets: [
        .target(name: "A30Kit"),
        .executableTarget(name: "a30-smoke", dependencies: ["A30Kit"]),
        .testTarget(name: "A30KitTests", dependencies: ["A30Kit"], resources: [.copy("Fixtures")]),
    ]
)
