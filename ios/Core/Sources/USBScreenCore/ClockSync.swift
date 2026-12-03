import Foundation

/// 靠心跳估算两端时钟偏移：offsetUs = 对方（电脑）时钟 − 本端（iPad）时钟，单位微秒。
/// 注意方向与电脑端相反：电脑端记的是 iPad 时钟 − 电脑时钟。
/// 每次心跳应答给一个样本，取最近 keep 次里往返最短的那次。调用方自己加锁。
struct ClockSync {
    private var samples: [(rtt: Int64, offset: Int64)] = []
    private let keep: Int

    init(keep: Int = 10) { self.keep = keep }

    /// tSend：本端发请求的时刻；tRxRemote：对方收到请求的时刻（对方时钟）；now：本端收到应答的时刻。
    /// 返回这次往返的微秒数；往返为负（时刻对不上）或时刻超出 Int64（线上来的坏值）返回 nil，不计入样本。
    @discardableResult
    mutating func onPong(tSend: UInt64, tRxRemote: UInt64, now: UInt64) -> Int64? {
        guard let s = Int64(exactly: tSend), let r = Int64(exactly: tRxRemote), let n = Int64(exactly: now) else { return nil }
        let rtt = n - s
        if rtt < 0 { return nil }
        samples.append((rtt, r - (s + rtt / 2)))
        if samples.count > keep { samples.removeFirst() }
        return rtt
    }

    var offsetUs: Int64? {
        return samples.min(by: { $0.rtt < $1.rtt })?.offset
    }

    mutating func reset() { samples.removeAll() }
}
