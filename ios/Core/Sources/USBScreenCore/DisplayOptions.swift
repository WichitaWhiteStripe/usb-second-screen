import Foundation

/// 解码出来的帧走哪条路上屏（规格 8.2 的几个候选，做成可切换，上机对比后定）。
enum DisplayKind: String, CaseIterable {
    case immediate   // 解完马上交给系统的视频图层，不按刷新节拍（里程碑 1 的做法）
    case layer       // 按刷新节拍交给系统的视频图层，帧标「立即显示」（里程碑 2 末的做法）
    case timed       // 按刷新节拍交给系统的视频图层，帧带这个周期的目标显示时刻（候选三）
    case contents    // 按刷新节拍把解码结果直接设成普通图层的内容（候选二）
    case metal       // 按刷新节拍自己用 Metal 画（候选一）
}

/// 这次会话怎么显示。电脑在控制连接的握手里用两个可选字段指定（display、queue），对比实验用。
struct DisplayOptions: Equatable {
    /// 握手里不带时的做法。里程碑 3 上机对比后在这里改
    static let standard = DisplayOptions(kind: .layer, queue: 2)

    let kind: DisplayKind
    let queue: Int   // 按节拍显示时等着显示的帧最多排几帧：1 只留最新，2 多垫一帧吸收抖动

    init(kind: DisplayKind, queue: Int) {
        self.kind = kind
        self.queue = min(max(queue, 1), 2)
    }

    /// 从电脑的握手里取。字段缺失、类型不对、取值不认识的，各自退回默认值（旧的电脑端不带这两个字段）。
    init(hello: [String: Any]) {
        let d = DisplayOptions.standard
        let kind = (hello["display"] as? String).flatMap { DisplayKind(rawValue: $0) } ?? d.kind
        var queue = d.queue
        if let n = hello["queue"] as? Int, n == 1 || n == 2 { queue = n }
        self.init(kind: kind, queue: queue)
    }

    /// 解完的帧要不要先排队等刷新节拍
    var paced: Bool { return kind != .immediate }

    /// 每秒统计里报的名字，电脑端按它认这一秒用的是哪种显示方式：如 "layer/2"；不排队的只报 "immediate"
    var label: String { return paced ? "\(kind.rawValue)/\(queue)" : kind.rawValue }
}

/// 刷新时刻的推算。
enum Vsync {
    /// t 之后（含 t）最近的一个刷新时刻。lastTarget 是最近一次刷新回调给的目标显示时刻，period 是刷新周期，单位都是秒。
    /// 不按节拍显示时，用它估「这一帧最早在哪个刷新时刻上屏」，和按节拍显示的目标时刻是同一个口径。
    /// period 不是正数、或任何一项不是有限数时原样返回 t。
    static func next(after t: Double, lastTarget: Double, period: Double) -> Double {
        guard t.isFinite, lastTarget.isFinite, period.isFinite, period > 0 else { return t }
        if t <= lastTarget { return lastTarget }
        // 减去百万分之一个周期：t 正好落在某个刷新时刻上时，浮点误差不该把它推到下一个
        return lastTarget + ((t - lastTarget) / period - 1e-6).rounded(.up) * period
    }
}

/// YCbCr → RGB 的换算系数（自己画的那条显示路径用）。
enum YCbCr {
    /// 交给片元着色器的 8 个数：
    /// [亮度零点, 亮度放大, 色度放大, 色度取样的横向偏移, R 的 Cr 系数, G 的 Cb 系数, G 的 Cr 系数, B 的 Cb 系数]。
    /// 用法：y = (Y − 零点) × 亮度放大；cb、cr = (C − 128/255) × 色度放大；
    /// R = y + a·cr，G = y − b·cb − c·cr，B = y + d·cb。Y、C 是 0～1 的纹理取样值。
    /// 色度取样的横向偏移 = 0.5 ÷ 亮度宽度：H.264 的 4:2:0 色度样本在水平方向与左边那个亮度样本对齐，
    /// 而纹理取样把它当成在两个亮度样本正中间，要右移半个亮度像素取样才对得上。
    static func shaderParams(bt709: Bool, fullRange: Bool, lumaWidth: Int) -> [Float] {
        let kr = bt709 ? 0.2126 : 0.299, kb = bt709 ? 0.0722 : 0.114
        let kg = 1 - kr - kb
        let yZero = fullRange ? 0.0 : 16.0 / 255.0
        let yGain = fullRange ? 1.0 : 255.0 / 219.0
        let cGain = fullRange ? 1.0 : 255.0 / 224.0
        let shift = lumaWidth > 0 ? 0.5 / Double(lumaWidth) : 0
        let rCr = 2 - 2 * kr, bCb = 2 - 2 * kb
        return [yZero, yGain, cGain, shift, rCr, kb * bCb / kg, kr * rCr / kg, bCb].map { Float($0) }
    }

    /// 同一套系数在 CPU 上算一个像素（测试用，也是着色器那几行的说明）。y、cb、cr 是 0～255 的码值，返回 0～1 的 RGB（不裁剪）。
    static func rgb(y: Double, cb: Double, cr: Double, bt709: Bool, fullRange: Bool) -> (r: Double, g: Double, b: Double) {
        let p = shaderParams(bt709: bt709, fullRange: fullRange, lumaWidth: 0).map { Double($0) }
        let yy = (y / 255 - p[0]) * p[1], u = (cb - 128) / 255 * p[2], v = (cr - 128) / 255 * p[2]
        return (yy + p[4] * v, yy - p[5] * u - p[6] * v, yy + p[7] * u)
    }
}
