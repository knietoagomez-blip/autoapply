import AppKit
import SwiftUI

@MainActor
final class Bootstrap: ObservableObject {
    @Published var lines: [String] = ["HandsOff is ready to start."]
    @Published var running = false
    private var process: Process?
    private var buffer = ""

    func start() {
        guard !running else { return }
        let p = Process()
        let pipe = Pipe()
        let resources = Bundle.main.resourceURL!.path
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("HandsOff", isDirectory: true).path
        p.executableURL = URL(fileURLWithPath: "/bin/bash")
        p.arguments = ["\(resources)/bootstrap.sh"]
        p.environment = ProcessInfo.processInfo.environment.merging([
            "HANDSOFF_APP_RESOURCES": resources,
            "HANDSOFF_SUPPORT_DIR": support,
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"
        ]) { _, new in new }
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
            Task { @MainActor in
                self?.running = false
                if ended.terminationStatus != 0 {
                    self?.append("\nHandsOff stopped with an error. You can try again.")
                }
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

    func stop() {
        process?.terminate()
    }

    private func append(_ text: String) {
        buffer += text
        let parts = buffer.components(separatedBy: .newlines)
        buffer = parts.last ?? ""
        lines.append(contentsOf: parts.dropLast().filter { !$0.isEmpty })
        if lines.count > 250 { lines.removeFirst(lines.count - 250) }
    }
}

struct ContentView: View {
    @StateObject private var bootstrap = Bootstrap()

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
            Text("Your profiles, resumes, trackers and browser logins stay in your Mac user account. HandsOff checks GitHub for beta updates when it opens.")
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
                Text("Close HandsOff to stop its local server.").font(.caption).foregroundStyle(.secondary)
                Spacer()
                if bootstrap.running {
                    Button("Stop") { bootstrap.stop() }
                } else {
                    Button("Open HandsOff") { bootstrap.start() }.keyboardShortcut(.defaultAction)
                }
            }
        }
        .padding(20).frame(minWidth: 520, minHeight: 400)
        .onAppear { bootstrap.start() }
        .onDisappear { bootstrap.stop() }
    }
}

@main
struct HandsOffApp: App {
    var body: some Scene {
        WindowGroup { ContentView() }
            .windowResizability(.contentMinSize)
    }
}
