import AppKit
import SwiftUI

private let port = 8765
private let supportDir = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
    .appendingPathComponent("HandsOff", isDirectory: true)

/// What /api/ping says (contract 1). nil = nothing answered, or not HandsOff, or an older web.py
/// without /api/ping.
struct Ping {
    let busy: Int
}

func pingHandsOff() async -> Ping? {
    guard let url = URL(string: "http://127.0.0.1:\(port)/api/ping") else { return nil }
    let config = URLSessionConfiguration.ephemeral
    config.timeoutIntervalForRequest = 1
    config.timeoutIntervalForResource = 1
    config.connectionProxyDictionary = [:]
    let session = URLSession(configuration: config)
    defer { session.invalidateAndCancel() }
    guard let reply = try? await session.data(from: url),
          (reply.1 as? HTTPURLResponse)?.statusCode == 200,
          let object = try? JSONSerialization.jsonObject(with: reply.0) as? [String: Any],
          object["app"] as? String == "HandsOff" else { return nil }
    return Ping(busy: (object["busy"] as? NSNumber)?.intValue ?? 0)
}

@MainActor
final class Bootstrap: ObservableObject {
    static let shared = Bootstrap()

    @Published var lines: [String] = ["HandsOff is ready to start."]
    @Published var running = false
    @Published var hasPrevious = false
    private var process: Process?
    private var buffer = ""
    private var onExit: [() -> Void] = []
    private var quitDone: (() -> Void)?

    init() { refreshPrevious() }

    func start() {
        guard !running else { return }
        let p = Process()
        let pipe = Pipe()
        let resources = Bundle.main.resourceURL!.path
        p.executableURL = URL(fileURLWithPath: "/bin/bash")
        p.arguments = ["\(resources)/bootstrap.sh"]
        // HANDSOFF_TEST_* swap bootstrap's programs in tests; never let them reach a real launch.
        var env = ProcessInfo.processInfo.environment.filter { !$0.key.hasPrefix("HANDSOFF_TEST_") }
        env["HANDSOFF_APP_RESOURCES"] = resources
        env["HANDSOFF_SUPPORT_DIR"] = supportDir.path
        env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
        p.environment = env
        p.standardOutput = pipe
        p.standardError = pipe
        pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty {
                handle.readabilityHandler = nil
                return
            }
            let text = String(decoding: data, as: UTF8.self)
            Task { @MainActor [weak self] in self?.append(text) }
        }
        p.terminationHandler = { [weak self] ended in
            let status = ended.terminationStatus
            let reason = ended.terminationReason
            Task { @MainActor in
                guard let self else { return }
                self.running = false
                self.process = nil
                self.refreshPrevious()
                if status != 0 && reason == .exit {
                    self.append("\nHandsOff stopped with an error. You can try again.\n")
                }
                let waiting = self.onExit
                self.onExit = []
                waiting.forEach { $0() }
            }
        }
        do {
            try p.run()
            process = p
            running = true
            lines = []
        } catch {
            lines = ["Couldn't start HandsOff: \(error.localizedDescription)"]
        }
    }

    /// SIGTERM to bootstrap.sh, which forwards it to web.py (web.py stops its runs and Chromium).
    func stop() {
        process?.terminate()
    }

    /// Stop and call done once bootstrap has ended, or after `grace` seconds (then SIGKILL).
    func stopForQuit(grace: UInt64 = 12, done: @escaping () -> Void) {
        guard let p = process, p.isRunning else { done(); return }
        quitDone = done
        onExit.append { [weak self] in self?.finishQuit() }
        p.terminate()
        Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: grace * 1_000_000_000)
            if p.isRunning { kill(p.processIdentifier, SIGKILL) }
            self?.finishQuit()
        }
    }

    private func finishQuit() {  // runs once, whichever comes first: bootstrap ended or the grace ran out
        let done = quitDone
        quitDone = nil
        done?()
    }

    /// "Use previous version": bootstrap.sh starts the previous version once instead of updating.
    func usePrevious() {
        guard !running else { return }
        try? Data().write(to: supportDir.appendingPathComponent("use-previous"))
        start()
    }

    func refreshPrevious() {
        let file = supportDir.appendingPathComponent("previous")
        guard let text = try? String(contentsOf: file, encoding: .utf8) else { hasPrevious = false; return }
        let sha = text.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let valid = sha.count == 64 && sha.allSatisfy { $0.isHexDigit }
        let web = supportDir.appendingPathComponent("versions/\(sha)/web.py").path
        hasPrevious = valid && FileManager.default.fileExists(atPath: web)
    }

    func append(_ text: String) {
        buffer += text
        let parts = buffer.components(separatedBy: .newlines)
        buffer = parts.last ?? ""
        lines.append(contentsOf: parts.dropLast().filter { !$0.isEmpty }.map(Bootstrap.dropTime))
        if lines.count > 250 { lines.removeFirst(lines.count - 250) }
    }

    /// bootstrap.sh prefixes its lines with "YYYY-MM-DD HH:MM:SS " for the log file; the window
    /// doesn't need it.
    static func dropTime(_ line: String) -> String {
        let chars = Array(line)
        guard chars.count > 20, chars[4] == "-", chars[7] == "-", chars[10] == " ", chars[13] == ":",
              chars[16] == ":", chars[19] == " ", chars[0].isNumber else { return line }
        return String(chars[20...])
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        let bootstrap = Bootstrap.shared
        guard bootstrap.running else { return .terminateNow }
        Task { @MainActor in
            let ping = await pingHandsOff()
            if let ping, ping.busy > 0 {
                let alert = NSAlert()
                alert.messageText = "A run is in progress. Quit anyway?"
                alert.informativeText = "Quitting stops the run and closes its browser."
                alert.addButton(withTitle: "Quit")
                alert.addButton(withTitle: "Keep running")
                if alert.runModal() != .alertFirstButtonReturn {
                    sender.reply(toApplicationShouldTerminate: false)
                    return
                }
            }
            bootstrap.append("Closing HandsOff...\n")
            bootstrap.stopForQuit { sender.reply(toApplicationShouldTerminate: true) }
        }
        return .terminateLater
    }
}

struct ContentView: View {
    @ObservedObject private var bootstrap = Bootstrap.shared

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 12) {
                Image(nsImage: NSImage(named: NSImage.applicationIconName) ?? NSImage())
                    .resizable().frame(width: 42, height: 42)
                VStack(alignment: .leading, spacing: 3) {
                    Text("HandsOff").font(.title2.weight(.semibold))
                    Text(bootstrap.running ? "Setting up or running on this Mac" : "Mac beta")
                        .foregroundStyle(.secondary)
                }
                Spacer()
                if bootstrap.running { ProgressView().controlSize(.small) }
            }
            Text("Your profiles, resumes, trackers and browser logins stay in your Mac user account. HandsOff checks GitHub for beta updates when it opens and only installs ones signed by HandsOff.")
                .font(.callout).foregroundStyle(.secondary)
            ScrollView {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(Array(bootstrap.lines.enumerated()), id: \.offset) { _, line in
                        Text(line).font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                }.frame(maxWidth: .infinity, alignment: .leading).padding(12)
            }
            .background(Color(nsColor: .textBackgroundColor)).clipShape(RoundedRectangle(cornerRadius: 8))
            HStack {
                Text("Quit HandsOff to stop its local server.").font(.caption).foregroundStyle(.secondary)
                Spacer()
                if bootstrap.running {
                    Button("Stop") { bootstrap.stop() }
                } else {
                    if bootstrap.hasPrevious {
                        Button("Use previous version") { bootstrap.usePrevious() }
                    }
                    Button("Open HandsOff") { bootstrap.start() }.keyboardShortcut(.defaultAction)
                }
            }
        }
        .padding(20).frame(minWidth: 520, minHeight: 400)
        .onAppear { bootstrap.start() }
    }
}

@main
struct HandsOffApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate

    var body: some Scene {
        WindowGroup { ContentView() }
            .windowResizability(.contentMinSize)
    }
}
