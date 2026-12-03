// swift-tools-version:5.5
import PackageDescription

// 不依赖 UIKit 的纯逻辑：协议编解码、对时、显示节奏统计。
// App 直接把 Sources/USBScreenCore 里的文件编进自己的 target（见 ios/project.yml）；这个包只为了在 macOS 上跑 swift test。
let package = Package(
    name: "USBScreenCore",
    targets: [
        .target(name: "USBScreenCore", path: "Sources/USBScreenCore"),
        .testTarget(name: "USBScreenCoreTests", dependencies: ["USBScreenCore"], path: "Tests/USBScreenCoreTests"),
    ]
)
