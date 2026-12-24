import Foundation
#if canImport(Darwin)
import Darwin
#else
import Glibc
#endif

struct LocalError: Error, CustomStringConvertible {
    let description: String
    let viewerMessage: String?
    let noSession: Bool
    init(_ message: String, viewerMessage: String? = nil, noSession: Bool = false) {
        self.noSession = noSession
        description = message
        self.viewerMessage = viewerMessage
    }
}

// Both programs use the login account's home even if SSH sets a different HOME.
struct Local {
    let folder: String
    private let path: String

    init(folder: String? = nil) throws {
        if let folder {
            self.folder = folder
        } else {
            guard let home = getpwuid(geteuid())?.pointee.pw_dir,
                  let base = String(validatingCString: home), base.hasPrefix("/") else {
                throw LocalError("Cannot find home directory")
            }
            self.folder = base + "/.qoo-share"
        }
        path = self.folder + "/s"
        guard path.utf8.count < MemoryLayout.size(ofValue: sockaddr_un().sun_path) else {
            throw LocalError("Local socket path is too long")
        }
    }

    func directory(create: Bool) throws -> Int32 {
        if create && mkdir(folder, 0o700) != 0 && errno != EEXIST {
            throw LocalError("Cannot create sharing folder")
        }
        let fd = open(folder, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC)
        if !create && fd < 0 && errno == ENOENT {
            throw LocalError("No local sharing session. Start qoo-mac-share or Qoo Mac Host on the Mac.", noSession: true)
        }
        var info = stat()
        guard fd >= 0, fstat(fd, &info) == 0, info.st_uid == geteuid(),
              info.st_mode & 0o7777 == 0o700 else {
            if fd >= 0 { close(fd) }
            throw LocalError("Need a private sharing folder owned by this user with mode 0700")
        }
        return fd
    }

    private func socketInfo() throws -> stat? {
        var info = stat()
        if lstat(path, &info) != 0 {
            if errno == ENOENT { return nil }
            throw LocalError("Cannot inspect local socket")
        }
        guard info.st_mode & S_IFMT == S_IFSOCK, info.st_uid == geteuid() else {
            throw LocalError("Unexpected file at local socket path")
        }
        return info
    }

    private func stream() throws -> Int32 {
        #if canImport(Darwin)
        let type = SOCK_STREAM
        #else
        let type = Int32(SOCK_STREAM.rawValue)
        #endif
        let fd = socket(AF_UNIX, type, 0)
        guard fd >= 0 else { throw LocalError("Cannot open local socket") }
        return fd
    }

    private func address(_ fd: Int32, bindSocket: Bool) -> Int32 {
        var addr = sockaddr_un()
        addr.sun_family = sa_family_t(AF_UNIX)
        let length = socklen_t(MemoryLayout<sockaddr_un>.size)
        #if canImport(Darwin)
        addr.sun_len = UInt8(length)
        #endif
        withUnsafeMutableBytes(of: &addr.sun_path) { $0.copyBytes(from: path.utf8) }
        return withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bindSocket ? bind(fd, $0, length) : connect(fd, $0, length)
            }
        }
    }

    private func sameUser(_ fd: Int32) -> Bool {
        #if canImport(Darwin)
        var uid = uid_t.max, gid = gid_t.max
        return getpeereid(fd, &uid, &gid) == 0 && uid == geteuid()
        #else
        var cred = (pid_t(0), uid_t.max, gid_t.max)
        var size = socklen_t(MemoryLayout.size(ofValue: cred))
        return getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &cred, &size) == 0
            && size == MemoryLayout.size(ofValue: cred) && cred.1 == geteuid()
        #endif
    }

    func connectViewer() throws -> Int32 {
        let dir = try directory(create: false)
        defer { close(dir) }
        func unavailable(_ message: String) -> LocalError {
            // The desktop keeps its exclusive lock after removing the name.
            // Check only on a miss so a viewer cannot delay a valid accept.
            if flock(dir, LOCK_SH | LOCK_NB) == 0 { return LocalError(message, noSession: true) }
            guard errno == EWOULDBLOCK else { return LocalError("Cannot connect to local sharer") }
            let busy = "The Mac sharing session is busy. Only one viewer can connect."
            return LocalError(busy, viewerMessage: busy)
        }
        guard try socketInfo() != nil else { throw unavailable("No local sharing session") }
        let fd = try stream()
        guard address(fd, bindSocket: false) == 0 else {
            let absent = errno == ECONNREFUSED || errno == ENOENT
            close(fd)
            if absent { throw unavailable("Cannot connect to local sharer") }
            throw LocalError("Cannot connect to local sharer")
        }
        guard sameUser(fd) else {
            close(fd)
            throw LocalError("Cannot connect to local sharer")
        }
        return fd
    }

    private func remove(_ old: stat) throws {
        guard let info = try socketInfo(), info.st_dev == old.st_dev, info.st_ino == old.st_ino,
              unlink(path) == 0 else { throw LocalError("Local socket changed") }
    }

    // Hold the lock through the entire session, including after unlink.
    func withViewer(cancelled: (() -> Bool)? = nil, waiting: () -> Void, serve: (Int32) throws -> Void) throws {
        let dir = try directory(create: true)
        defer { close(dir) }
        // A probing viewer can briefly hold a shared lock while no
        // socket exists. Give it a chance to finish without waiting
        // indefinitely behind a real listener or active session.
        let deadline = ContinuousClock.now + .milliseconds(200)
        while flock(dir, LOCK_EX | LOCK_NB) < 0 {
            guard errno == EWOULDBLOCK, ContinuousClock.now < deadline else {
                throw LocalError("A sharing session is already running")
            }
            if cancelled?() == true { return }
            Thread.sleep(forTimeInterval: 0.01)
        }
        if let old = try socketInfo() {
            // A killed process may have left its name behind. Recover only
            // from a refused connection, never a busy or unknown listener.
            let probe = try stream()
            defer { close(probe) }
            let flags = fcntl(probe, F_GETFL)
            guard flags >= 0, fcntl(probe, F_SETFL, flags | O_NONBLOCK) == 0,
                  address(probe, bindSocket: false) < 0, errno == ECONNREFUSED else {
                throw LocalError("Local socket already in use")
            }
            try remove(old)
        }
        let listener = try stream()
        var listening = true
        defer { if listening { close(listener) } }
        guard address(listener, bindSocket: true) == 0, let info = try socketInfo(),
              listen(listener, 1) == 0 else { throw LocalError("Cannot listen for a viewer") }
        // The menu can cancel while waiting. Keep the lock and all file
        // descriptors on this thread, including during concurrent connects.
        defer { if listening { try? remove(info) } }
        if cancelled != nil {
            let flags = fcntl(listener, F_GETFL)
            guard flags >= 0, fcntl(listener, F_SETFL, flags | O_NONBLOCK) == 0 else {
                throw LocalError("Cannot configure listener")
            }
        }
        waiting()
        while true {
            if let cancelled {
                if cancelled() { return }
                var p = pollfd(fd: listener, events: Int16(POLLIN), revents: 0)
                let n = poll(&p, 1, 100)
                if n == 0 || (n < 0 && errno == EINTR) { continue }
                guard n > 0, p.revents & Int16(POLLIN) != 0 else { throw LocalError("Viewer wait failed") }
                if cancelled() { return }
            }
            let fd = accept(listener, nil, nil)
            if fd < 0 && (errno == EINTR || (cancelled != nil && errno == EAGAIN)) { continue }
            guard fd >= 0 else { throw LocalError("Cannot accept viewer") }
            defer { close(fd) }
            guard sameUser(fd) else { continue }
            try remove(info)
            close(listener)
            listening = false
            try serve(fd)
            return
        }
    }
}
