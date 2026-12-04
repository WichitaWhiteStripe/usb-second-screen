import Foundation

/// 显示节奏统计（规格 4.2）：每个刷新周期新解出几帧、解码回调的间隔、光标延迟。调用方自己加锁。
struct PacingStats {
    private(set) var ticks0 = 0, ticks1 = 0, ticks2p = 0
    private(set) var gapMax = 0
    private(set) var step2 = 0          // 恰好一帧、且距上一个有新帧的周期正好 2 个周期：30 帧模式下的「准点」帧
    private(set) var inflightMax = 0
    private var gap = 0                 // 当前连续没有新帧的周期数，跨秒延续
    private var sinceFrame: Int?        // 距上一个有新帧的周期过了几个周期，跨秒延续；还没有过带新帧的周期时为 nil（没有参照，不计 step2）
    private var lastArrival: Double?    // 上一次解码回调的时刻（秒），跨秒延续
    private var arrivals: [Double] = [] // 解码回调间隔，毫秒
    private var cursor: [Double] = []   // 光标从钩子时刻到下一个刷新时刻，毫秒
    private var tickMsMax: Double?      // 主线程处理一个刷新周期最长花了多久，毫秒；这一秒没记过为 nil
    private var leadSum = 0.0           // 各帧「交给图层 → 目标显示时刻」之和，毫秒
    private var leadCount = 0

    /// 每个刷新周期调用一次；newFrames 是上个周期以来新解出的帧数。
    mutating func tick(newFrames: Int) {
        if let n = sinceFrame { sinceFrame = n + 1 }
        if newFrames == 0 {
            ticks0 += 1; gap += 1; gapMax = max(gapMax, gap)
        } else {
            gap = 0
            if newFrames == 1 {
                ticks1 += 1
                if sinceFrame == 2 { step2 += 1 }
            } else {
                ticks2p += 1
            }
            sinceFrame = 0
        }
    }

    /// 每个解码回调调用一次，t 是秒。
    mutating func frameArrived(at t: Double) {
        if let last = lastArrival { arrivals.append((t - last) * 1000) }
        lastArrival = t
    }

    mutating func cursorDelay(ms: Double) { cursor.append(ms) }
    /// 主线程处理完一个刷新周期（取帧、显示、记统计）用了多久。主线程忙不忙看它。
    mutating func tickTook(ms: Double) { tickMsMax = max(tickMsMax ?? 0, ms) }
    /// 显示了一帧：从交给图层到它的目标显示时刻还有多久。帧回报里报的是目标时刻，靠它换算回「交给图层的时刻」。
    mutating func presented(leadMs: Double) { leadSum += leadMs; leadCount += 1 }
    mutating func inflight(_ n: Int) { inflightMax = max(inflightMax, n) }

    /// 最近秩法分位数，p 取 0~100；空数组返回 0。
    static func percentile(_ values: [Double], _ p: Double) -> Double {
        if values.isEmpty { return 0 }
        let s = values.sorted()
        let k = max(1, Int((p / 100 * Double(s.count)).rounded(.up)))
        return s[min(k, s.count) - 1]
    }

    private static func r2(_ v: Double) -> Double { return (v * 100).rounded() / 100 }

    /// 取走这一秒的统计（规格 9.6 的字段名）并清零；连续无新帧的计数和上一帧到达时刻不清。
    /// 这一秒没有样本时不输出 arrive_ms_* / cursor_ms_* / tick_ms_max / present_lead_ms 这几个键（写 0 会被当成真实数值）。
    mutating func take() -> [String: Any] {
        var out: [String: Any] = [
            "ticks0": ticks0, "ticks1": ticks1, "ticks2p": ticks2p, "gap_max": gapMax, "ticks_step2": step2,
            "inflight_max": inflightMax,
        ]
        if let m = arrivals.max() {
            out["arrive_ms_p50"] = PacingStats.r2(PacingStats.percentile(arrivals, 50))
            out["arrive_ms_p95"] = PacingStats.r2(PacingStats.percentile(arrivals, 95))
            out["arrive_ms_max"] = PacingStats.r2(m)
        }
        if let m = cursor.max() {
            out["cursor_ms_p50"] = PacingStats.r2(PacingStats.percentile(cursor, 50))
            out["cursor_ms_p95"] = PacingStats.r2(PacingStats.percentile(cursor, 95))
            out["cursor_ms_max"] = PacingStats.r2(m)
        }
        if let m = tickMsMax { out["tick_ms_max"] = PacingStats.r2(m) }
        if leadCount > 0 { out["present_lead_ms"] = PacingStats.r2(leadSum / Double(leadCount)) }
        // gapMax 清零；跨秒还在继续的空档由下一次 tick 里的 max(gapMax, gap) 带上
        ticks0 = 0; ticks1 = 0; ticks2p = 0; gapMax = 0; inflightMax = 0; step2 = 0
        arrivals.removeAll(); cursor.removeAll()
        tickMsMax = nil; leadSum = 0; leadCount = 0
        return out
    }
}
