import Foundation
import Darwin

// Private diagnostics share the already checked socket directory. Never
// send log text to stderr or the viewer. Drop lines if the disk is slow.
final class WindowLog: Sendable {
    private let queue = DispatchQueue(label: "qoo.mac.window-log", qos: .utility)
    private let capacity = DispatchSemaphore(value: 256)
    static let byteLimit = 256 * 1024

    #if QOO_PAIRING
    func trial(_ stage: TrialStage) {
        enqueue("trial=\(stage.rawValue)", create: true)
    }
    #endif

    func submit(_ line: String) { enqueue(line, create: false) }

    private func enqueue(_ line: String, create: Bool) {
        guard capacity.wait(timeout: .now()) == .success else { return }
        let time = Int(Date().timeIntervalSince1970)
        queue.async { [capacity] in
            defer { capacity.signal() }
            guard let local = try? Local() else { return }
            Self.append("\(time) \(line)", to: local, create: create)
        }
    }

    static func append(_ line: String, to local: Local, create: Bool = false) {
        guard let dir = try? local.directory(create: create) else { return }
        defer { close(dir) }
        let flags = O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK
        let fd = openat(dir, "windows.log", flags, mode_t(0o600))
        guard fd >= 0 else { return }
        defer { close(fd) }
        var info = stat()
        guard fstat(fd, &info) == 0, info.st_uid == geteuid(), info.st_nlink == 1,
              info.st_mode & S_IFMT == S_IFREG, info.st_mode & 0o7777 == 0o600 else { return }
        let data = Data((String(line.prefix(512)) + "\n").utf8)
        if info.st_size + Int64(data.count) > Self.byteLimit && ftruncate(fd, 0) != 0 { return }
        _ = data.withUnsafeBytes { write(fd, $0.baseAddress, $0.count) }
    }
}
