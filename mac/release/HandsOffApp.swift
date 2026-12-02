import AppKit
import SwiftUI

private let port = 8765
private let supportDir = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
    .appendingPathComponent("HandsOff", isDirectory: true)

/// The Dock icon follows the installed version: updates replace only the source in versions/<sha>, never
/// this bundle's HandsOff.icns, so a recolored icon would otherwise wait for a new DMG. Uses
/// versions/<current>/webapp/app-icon.png when it exists; else the bundle icon stays.
@MainActor func applyInstalledIcon() {
    let file = supportDir.appendingPathComponent("current")
    guard let text = try? String(contentsOf: file, encoding: .utf8) else { return }
    let sha = text.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    guard sha.count == 64, sha.allSatisfy({ $0.isHexDigit }) else { return }
    let png = supportDir.appendingPathComponent("versions/\(sha)/webapp/app-icon.png")
    guard let image = NSImage(contentsOf: png), image.isValid else { return }
    NSApp.applicationIconImage = image
}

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

/// One row of the launcher window (R4). bootstrap.sh prints `@@step <id> <state> [eta]`.
enum StepState: Equatable {
    case pending
    case running(Int?)  // percent, when bootstrap reports one
    case done
    case skipped
    case failed
}

struct SetupStep: Identifiable {
    let id: String
    let title: String
    var state: StepState = .pending
    var eta: Int?  // seconds left, only when bootstrap gave a real estimate
}

let initialSteps: [SetupStep] = [
    SetupStep(id: "download", title: "Download"),
    SetupStep(id: "python", title: "Python"),
    SetupStep(id: "packages", title: "Packages"),
    SetupStep(id: "browser", title: "Browser"),
    SetupStep(id: "start", title: "Start"),
]

/// "90s" -> 90. nil for anything else.
func parseEta(_ text: String) -> Int? {
    guard text.hasSuffix("s"), let n = Int(text.dropLast()), n >= 0 else { return nil }
    return n
}

func etaText(_ seconds: Int) -> String {
    if seconds < 60 { return "less than a minute left" }
    let minutes = (seconds + 59) / 60
    return "about \(minutes) min left"
}

@MainActor
final class Bootstrap: ObservableObject {
    static let shared = Bootstrap()

    @Published var lines: [String] = ["HandsOff is ready to start."]
    @Published var running = false
    @Published var hasPrevious = false
    @Published var steps: [SetupStep] = initialSteps
    @Published var readyVersion: String?  // set by `@@ready`; "" when no version was given
    @Published var updatedTo: String?  // set by `@@updated <old> <new>`
    @Published var failedReason: String?
    @Published var deferOffer: String?  // R13: full sha from `@@offer defer <sha>`; nil = no offer
    @Published var detailsOpen = false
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
                self.readyVersion = nil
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
            resetSteps()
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

    /// R13: "Start the current version now, update next time": bootstrap.sh starts the current
    /// version once and installs the update on the next launch.
    func deferUpdate() {
        guard let sha = deferOffer, process != nil else { return }
        let file = supportDir.appendingPathComponent("defer-update")
        try? Data((sha + "\n").utf8).write(to: file)
        deferOffer = nil
        onExit.append { [weak self] in self?.start() }
        process?.terminate()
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
        for part in parts.dropLast() where !part.isEmpty {
            if part.hasPrefix("@@") {
                handleMachineLine(part)  // never shown in the log text
            } else {
                lines.append(Bootstrap.dropTime(part))
            }
        }
        if lines.count > 250 { lines.removeFirst(lines.count - 250) }
    }

    func resetSteps() {
        steps = initialSteps
        readyVersion = nil
        updatedTo = nil
        failedReason = nil
        deferOffer = nil
    }

    /// `@@step <id> <state> [eta]`, `@@ready <version12>`, `@@failed <reason>`. Anything else is ignored.
    func handleMachineLine(_ line: String) {
        let words = line.split(separator: " ", omittingEmptySubsequences: true).map(String.init)
        guard let keyword = words.first else { return }
        switch keyword {
        case "@@step":
            guard words.count >= 3, let index = steps.firstIndex(where: { $0.id == words[1] }) else { return }
            let state = words[2]
            // A new sequence (after a failed start, or a restart after ready) begins at "download".
            if words[1] == "download", state == "start" || state == "skip",
               readyVersion != nil || steps.contains(where: { $0.state == .failed }) {
                resetSteps()
            }
            switch state {
            case "start": steps[index].state = .running(nil)
            case "done": steps[index].state = .done
            case "skip": steps[index].state = .skipped
            case "fail": steps[index].state = .failed
            default:
                guard let percent = Int(state), (0...100).contains(percent) else { return }
                steps[index].state = .running(percent)
            }
            steps[index].eta = words.count >= 4 ? parseEta(words[3]) : nil
        case "@@updated":
            updatedTo = words.count >= 3 ? words[2] : nil
        case "@@ready":
            readyVersion = words.count >= 2 ? words[1] : ""
            applyInstalledIcon()
            failedReason = nil
            deferOffer = nil
        case "@@failed":
            failedReason = words.dropFirst().joined(separator: " ")
            deferOffer = nil
            detailsOpen = true
        case "@@offer":
            // R13: `@@offer defer <sha>`. Only a full 64 character hex sha is accepted.
            guard words.count >= 3, words[1] == "defer", words[2].count == 64,
                  words[2].allSatisfy({ $0.isHexDigit }) else { return }
            deferOffer = words[2].lowercased()
        default:
            return
        }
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

struct StepRow: View {
    let step: SetupStep

    var body: some View {
        HStack(spacing: 10) {
            icon.frame(width: 18, height: 18)
            Text(step.title).foregroundColor(step.state == .pending ? Color.secondary : Color.primary)
            Spacer()
            Text(detail).font(.caption).foregroundColor(step.state == .failed ? Color.red : Color.secondary)
        }
    }

    @ViewBuilder private var icon: some View {
        switch step.state {
        case .pending: Image(systemName: "circle").foregroundStyle(.secondary)
        case .running(let percent):
            if let percent { ProgressView(value: Double(percent), total: 100).progressViewStyle(.circular).controlSize(.small) }
            else { ProgressView().controlSize(.small) }
        case .done: Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
        case .skipped: Image(systemName: "minus.circle").foregroundStyle(.gray)
        case .failed: Image(systemName: "xmark.circle.fill").foregroundStyle(.red)
        }
    }

    private var detail: String {
        switch step.state {
        case .skipped: return "already set up"
        case .failed: return "failed"
        case .running(let percent):
            var parts: [String] = []
            if let percent { parts.append("\(percent)%") }
            if let eta = step.eta { parts.append(etaText(eta)) }
            return parts.joined(separator: ", ")
        default: return ""
        }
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
            VStack(alignment: .leading, spacing: 8) {
                ForEach(bootstrap.steps) { step in StepRow(step: step) }
            }
            if let reason = bootstrap.failedReason {
                Text(reason).font(.callout).foregroundStyle(.red)
            }
            if let version = bootstrap.readyVersion {
                HStack(spacing: 10) {
                    Button("Open dashboard") {
                        if let url = URL(string: "http://127.0.0.1:\(port)/") { NSWorkspace.shared.open(url) }
                    }.keyboardShortcut(.defaultAction)
                    if !version.isEmpty {
                        Text("Version \(version)").font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
                    }
                }
                if let updated = bootstrap.updatedTo {
                    Text("Updated to version \(updated). See what's new on the dashboard.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            if let offer = bootstrap.deferOffer {
                HStack(spacing: 8) {
                    Button("Start the current version now, update next time") { bootstrap.deferUpdate() }
                        .controlSize(.small)
                    Text("Update \(offer.prefix(12)) needs a larger download.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            DisclosureGroup("Details", isExpanded: $bootstrap.detailsOpen) {
                ScrollView {
                    VStack(alignment: .leading, spacing: 6) {
                        ForEach(Array(bootstrap.lines.enumerated()), id: \.offset) { _, line in
                            Text(line).font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                    }.frame(maxWidth: .infinity, alignment: .leading).padding(12)
                }
                .frame(minHeight: 120)
                .background(Color(nsColor: .textBackgroundColor)).clipShape(RoundedRectangle(cornerRadius: 8))
            }
            Spacer(minLength: 0)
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
        .padding(20).frame(minWidth: 520, minHeight: 460)
        .onAppear {
            applyInstalledIcon()
            bootstrap.start()
        }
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
