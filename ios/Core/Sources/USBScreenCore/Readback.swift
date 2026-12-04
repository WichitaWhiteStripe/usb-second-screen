import Foundation

/// 「回传一块」（规格 4.3）的纯逻辑：把请求的矩形收进画面、从 NV12 的两个平面里拷出像素。
enum Readback {
    /// 一次最多回传这么多像素（NV12 约 393 KB），与电脑端 READBACK_MAX_PIXELS 一致
    static let maxPixels = 1 << 18
    static let formatVideoRange: UInt8 = 1, formatFullRange: UInt8 = 2

    struct Rect: Equatable { var x: Int; var y: Int; var w: Int; var h: Int }

    /// 请求的矩形 [x, y, w, h] → 起点和宽高都向下取偶，并收进 width×height 的画面。
    /// 不是 4 个数、起点在画面外、收完之后宽或高为 0、或超过 maxPixels：返回 nil（不回传）。
    /// 请求本身已是偶数且整个在画面内时原样返回（电脑端按矩形全等来配对回传）。
    static func clamp(_ r: [UInt16], width: Int, height: Int) -> Rect? {
        guard r.count == 4 else { return nil }
        let x = Int(r[0]) / 2 * 2, y = Int(r[1]) / 2 * 2
        guard x < width, y < height else { return nil }
        let w = min(Int(r[2]), width - x) / 2 * 2, h = min(Int(r[3]), height - y) / 2 * 2
        guard w > 0, h > 0, w * h <= maxPixels else { return nil }
        return Rect(x: x, y: y, w: w, h: h)
    }

    /// 从 NV12 的亮度面和色度面（Cb Cr 交替，每行 width 字节）里拷出矩形：先 w×h 字节亮度，再 w×h/2 字节色度。
    /// rect 必须是 clamp 给出的（偶数、在画面内）；stride 是各平面每行的字节数（可能比宽度大）。
    /// 前置条件：两个指针来自 CVPixelBuffer 时，整个调用期间调用方要一直持有 CVPixelBufferLockBaseAddress（解锁后地址失效）；
    /// rect 要由 clamp 以平面 0（亮度面）的宽和高算出，本函数不再检查越界。
    static func copyNV12(luma: UnsafeRawPointer, lumaStride: Int, chroma: UnsafeRawPointer, chromaStride: Int,
                         rect: Rect) -> Data {
        var out = Data(capacity: rect.w * rect.h * 3 / 2)
        for row in 0..<rect.h {
            let p = luma + (rect.y + row) * lumaStride + rect.x
            out.append(p.assumingMemoryBound(to: UInt8.self), count: rect.w)
        }
        for row in 0..<(rect.h / 2) {
            let p = chroma + (rect.y / 2 + row) * chromaStride + rect.x
            out.append(p.assumingMemoryBound(to: UInt8.self), count: rect.w)
        }
        return out
    }
}
