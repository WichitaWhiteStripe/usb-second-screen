import Foundation

/// 按刷新节拍显示用的小队列（规格 8.2）：解码完的帧先排进来，每个刷新周期取最旧的一帧去显示。
/// 深度超过上限就丢最旧的，把排队带来的额外延迟限制在约一帧。
/// 目标深度是 1：成团到达时可以临时攒到 2（吸收抖动），但连续 trimAfter 个周期取帧前都排着 2 帧以上，
/// 就多丢一帧最旧的，不让队列长期多垫一帧延迟（真机实测不裁的话队列会一直停在 2）。
/// 调用方保证只在一个线程上用（App 里是主线程）。
struct FramePacer<Element> {
    let capacity: Int
    let trimAfter: Int         // 连续这么多个周期取帧前深度都 ≥ 2 就裁一帧；60 Hz 下 30 约 0.5 秒
    private var deepStreak = 0 // 取帧前深度 ≥ 2 已连续几个周期
    private var depthSum = 0   // 上次 takeStats 以来各周期取帧前深度之和
    private var pops = 0       // 上次 takeStats 以来取了几次
    private var queue: [Element] = []
    private var queueMax = 0   // 上次 takeStats 以来的最大深度（丢弃之后的深度）
    private var lateDrop = 0   // 上次 takeStats 以来因超深丢掉的帧数

    init(capacity: Int = 2, trimAfter: Int = 30) {
        self.capacity = max(1, capacity)
        self.trimAfter = max(1, trimAfter)
    }

    var depth: Int { return queue.count }

    /// 排进一帧；超深时返回被挤掉的最旧那帧（它没显示过，调用方照「没显示」回报）。
    mutating func push(_ e: Element) -> Element? {
        queue.append(e)
        var evicted: Element?
        if queue.count > capacity {
            evicted = queue.removeFirst()
            lateDrop += 1
        }
        queueMax = max(queueMax, queue.count)
        return evicted
    }

    /// 每个刷新周期调用一次：frame 是这个周期该显示的一帧，没有就是 nil。
    /// 队列长期排着 2 帧以上时，trimmed 是被裁掉的最旧那帧（没显示过，照「没显示」回报，计入超深丢弃），
    /// 这时 frame 是它后面那一帧。
    mutating func pop() -> (frame: Element?, trimmed: Element?) {
        depthSum += queue.count; pops += 1
        deepStreak = queue.count >= 2 ? deepStreak + 1 : 0
        var trimmed: Element?
        if deepStreak >= trimAfter {
            trimmed = queue.removeFirst()
            lateDrop += 1
            deepStreak = 0
        }
        return (queue.isEmpty ? nil : queue.removeFirst(), trimmed)
    }

    /// 清空（暂停、新会话、新世代），返回还没显示的帧，从旧到新。不算超深丢弃。
    mutating func clear() -> [Element] {
        let rest = queue
        queue.removeAll()
        deepStreak = 0
        return rest
    }

    /// 取走这一秒的统计并清零；队列里还排着的帧带进下一秒的最大深度。
    /// queueAvg 是各周期取帧前深度的平均；这一秒没取过帧时为 0。连续深排的计数不清，跨秒延续。
    mutating func takeStats() -> (queueMax: Int, lateDrop: Int, queueAvg: Double) {
        let s = (queueMax, lateDrop, pops > 0 ? Double(depthSum) / Double(pops) : 0)
        queueMax = queue.count; lateDrop = 0; depthSum = 0; pops = 0
        return s
    }
}
