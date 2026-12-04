import Foundation

/// 按刷新节拍显示用的小队列（规格 8.2）：解码完的帧先排进来，每个刷新周期取最旧的一帧去显示。
///
/// 自适应相位：真机上帧的到达时刻聚在刷新时刻前后一两毫秒，「到了就排、每个周期取一帧」会一拍空一拍挤两帧，
/// 只能靠长期多垫一帧来稳。这里记下每帧到达时刻落在刷新周期里的位置（相位），取最近约 1 秒的圆周均值 μ，
/// 把「算不算这一拍」的分界线放在 μ 的正对面（离帧聚集处最远）：这个周期只显示到达时刻 ≤ 刷新时刻 − cut 的帧，
/// cut = (T/2 − μ) mod T。μ 还没学好（样本不足，或相位散得看不出聚集）时退回「到了就排、每个周期取一帧」。
///
/// 另外两条保险：深度超过上限就丢最旧的；连续 trimAfter 个周期「该这一拍显示的帧」都有 2 帧以上
/// （落后了一帧），就多丢一帧最旧的追回来。调用方保证只在一个线程上用（App 里是主线程）。
struct FramePacer<Element> {
    let capacity: Int
    let trimAfter: Int            // 连续这么多个周期取帧前「到期的帧」都 ≥ 2 就裁一帧；60 Hz 下 30 约 0.5 秒
    let phaseMinSamples = 30      // 相位样本少于这么多：还没学好，不按相位卡
    let phaseWindow = 60          // 只看最近这么多帧的相位（60 帧约 1 秒）

    private var queue: [(e: Element, at: Double)] = []
    private var fresh: [Double] = []                  // 上次取帧以来新到的帧的到达时刻，等下次取帧时换算成相位
    private var phases: [(s: Double, c: Double)] = [] // 最近各帧相位的正弦、余弦（按角度平均，跨周期边界也不会算错）
    private var period = 0.0                          // 最近一次取帧时给的刷新周期，秒
    private var appliedCut: Double?                   // 最近一次取帧用的 cut（秒）；没按相位卡时为 nil
    private var deepStreak = 0    // 取帧前到期的帧 ≥ 2 已连续几个周期
    private var depthSum = 0      // 上次 takeStats 以来各周期取帧前到期帧数之和
    private var pops = 0          // 上次 takeStats 以来取了几次
    private var queueMax = 0      // 上次 takeStats 以来的最大深度（丢弃之后的深度）
    private var lateDrop = 0      // 上次 takeStats 以来因超深或落后丢掉的帧数

    init(capacity: Int = 2, trimAfter: Int = 30) {
        self.capacity = max(1, capacity)
        self.trimAfter = max(1, trimAfter)
    }

    var depth: Int { return queue.count }

    /// 排进一帧，t 是到达时刻（秒，和取帧时给的刷新时刻同一个时钟）。
    /// 超深时返回被挤掉的最旧那帧（它没显示过，调用方照「没显示」回报）。
    mutating func push(_ e: Element, at t: Double = 0) -> Element? {
        queue.append((e: e, at: t))
        if fresh.count < 16 { fresh.append(t) }  // 一个周期里到不了这么多；取帧停了也不会一直涨
        var evicted: Element?
        if queue.count > capacity {
            evicted = queue.removeFirst().e
            lateDrop += 1
        }
        queueMax = max(queueMax, queue.count)
        return evicted
    }

    /// 到达相位的圆周均值 μ（秒，0 ..< 周期）；样本不足或相位散得看不出聚集时为 nil。
    private var phase: Double? {
        guard period > 0, phases.count >= phaseMinSamples else { return nil }
        var x = 0.0, y = 0.0
        for p in phases { x += p.c; y += p.s }
        guard (x * x + y * y).squareRoot() / Double(phases.count) >= 0.5 else { return nil }
        var a = atan2(y, x) / (2 * Double.pi)
        if a < 0 { a += 1 }
        return a * period
    }

    /// 这次取帧用的 cut（秒）。μ 在半个周期附近时 cut 会在 0 和一整个周期之间跳（两者分界线位置相同，
    /// 但差一拍）：跳过去不到 1/8 周期就先按住不跳，免得 μ 在那附近晃时来回多等一拍、少等一拍。
    private func cut(prev: Double?) -> Double? {
        guard let mu = phase else { return nil }
        var c = (period / 2 - mu).truncatingRemainder(dividingBy: period)
        if c < 0 { c += period }
        if let prev = prev, abs(c - prev) > period / 2, min(c, period - c) < period / 8 {
            c = prev >= period / 2 ? period : 0
        }
        return c
    }

    /// 每个刷新周期调用一次：vsync 是这个周期的刷新时刻、period 是刷新周期（秒）。
    /// frame 是这个周期该显示的一帧，没有就是 nil。
    /// 长期落后一帧时，trimmed 是被裁掉的最旧那帧（没显示过，照「没显示」回报，计入丢弃），这时 frame 是它后面那一帧。
    /// 不给 period（或给 0）就不学相位，一直是「到了就排、每个周期取一帧」。
    mutating func pop(vsync: Double = 0, period T: Double = 0) -> (frame: Element?, trimmed: Element?) {
        if T > 0, T.isFinite, vsync.isFinite {
            period = T
            for a in fresh {
                var f = ((a - vsync) / T).truncatingRemainder(dividingBy: 1)
                if f < 0 { f += 1 }
                guard f.isFinite else { continue }
                let angle = 2 * Double.pi * f
                phases.append((s: sin(angle), c: cos(angle)))
            }
            if phases.count > phaseWindow { phases.removeFirst(phases.count - phaseWindow) }
        }
        fresh.removeAll()
        appliedCut = cut(prev: appliedCut)
        var due = queue.count  // 该这一拍显示的帧数
        if let c = appliedCut {
            let limit = vsync - c
            due = queue.prefix(while: { $0.at <= limit }).count
        }
        depthSum += due; pops += 1
        deepStreak = due >= 2 ? deepStreak + 1 : 0
        var trimmed: Element?
        if deepStreak >= trimAfter {
            trimmed = queue.removeFirst().e
            lateDrop += 1
            deepStreak = 0
            due -= 1
        }
        return (due > 0 ? queue.removeFirst().e : nil, trimmed)
    }

    /// 清空（暂停、新会话、新世代），返回还没显示的帧，从旧到新。不算丢弃。
    /// 学到的相位也忘掉：之后的码流多半是重启过的编码器出的，节拍对不上原来的。
    mutating func clear() -> [Element] {
        let rest = queue.map { $0.e }
        queue.removeAll()
        fresh.removeAll()
        phases.removeAll()
        appliedCut = nil
        deepStreak = 0
        return rest
    }

    /// 取走这一秒的统计并清零；队列里还排着的帧带进下一秒的最大深度。
    /// queueAvg 是各周期取帧前「该这一拍显示的帧数」的平均（没按相位卡时就是队列深度）；这一秒没取过帧时为 0。
    /// phaseMs 是当前的 μ、cutMs 是最近一次取帧用的 cut，毫秒；没按相位卡时都是 nil。连续落后的计数不清，跨秒延续。
    mutating func takeStats() -> (queueMax: Int, lateDrop: Int, queueAvg: Double, phaseMs: Double?, cutMs: Double?) {
        let cutMs = appliedCut.map { $0 * 1000 }
        let phaseMs: Double? = cutMs == nil ? nil : phase.map { $0 * 1000 }
        let s = (queueMax, lateDrop, pops > 0 ? Double(depthSum) / Double(pops) : 0, phaseMs, cutMs)
        queueMax = queue.count; lateDrop = 0; depthSum = 0; pops = 0
        return s
    }
}
