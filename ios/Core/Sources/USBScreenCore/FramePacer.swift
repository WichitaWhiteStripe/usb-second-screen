import Foundation

/// 按刷新节拍显示用的小队列（规格 8.2）：解码完的帧先排进来，每个刷新周期取最旧的一帧去显示。
/// 深度超过上限就丢最旧的，把排队带来的额外延迟限制在约一帧。调用方保证只在一个线程上用（App 里是主线程）。
struct FramePacer<Element> {
    let capacity: Int
    private var queue: [Element] = []
    private var queueMax = 0   // 上次 takeStats 以来的最大深度（丢弃之后的深度）
    private var lateDrop = 0   // 上次 takeStats 以来因超深丢掉的帧数

    init(capacity: Int = 2) { self.capacity = max(1, capacity) }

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

    /// 每个刷新周期调用一次：取最旧的一帧；没有就是 nil。
    mutating func pop() -> Element? {
        return queue.isEmpty ? nil : queue.removeFirst()
    }

    /// 清空（暂停、新会话、新世代），返回还没显示的帧，从旧到新。不算超深丢弃。
    mutating func clear() -> [Element] {
        let rest = queue
        queue.removeAll()
        return rest
    }

    /// 取走这一秒的统计并清零；队列里还排着的帧带进下一秒的最大深度。
    mutating func takeStats() -> (queueMax: Int, lateDrop: Int) {
        let s = (queueMax, lateDrop)
        queueMax = queue.count; lateDrop = 0
        return s
    }
}
