import AppKit
import ServiceManagement
import SwiftUI
import UniformTypeIdentifiers

@main
struct QueuetieManager: App {
    @NSApplicationDelegateAdaptor(ManagerDelegate.self) private var manager

    var body: some Scene {
        Window("queuetie", id: "manager") {
            ManagerView(manager: manager)
        }
        .defaultSize(width: 520, height: 245)
        .windowResizability(.contentSize)
        MenuBarExtra("queuetie", systemImage: "square.stack.3d.up") {
            ManagerMenu(manager: manager)
        }
    }
}

private struct ManagerMenu: View {
    @ObservedObject var manager: ManagerDelegate
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        Text(manager.status)
        Button("Show Queuetie") {
            NSApp.setActivationPolicy(.regular)
            openWindow(id: "manager")
            NSApp.activate(ignoringOtherApps: true)
        }
        Button("Open Dashboard") { manager.openDashboard() }
            .disabled(!manager.online)
        Divider()
        Button("Quit Queuetie") { NSApp.terminate(nil) }
    }
}

private struct ManagerView: View {
    @ObservedObject var manager: ManagerDelegate
    @State private var showSetup = false

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack(alignment: .center) {
                Text("queuetie").font(.system(size: 42, weight: .semibold)).tracking(-3)
                Spacer()
                Label(manager.status, systemImage: "circle.fill")
                    .labelStyle(.titleAndIcon)
                    .font(.subheadline)
                    .foregroundStyle(manager.online ? Color.green : Color.primary)
            }
            if let error = manager.error {
                Text(error).font(.callout).foregroundStyle(.secondary).textSelection(.enabled)
            }
            VStack(alignment: .leading, spacing: 9) {
                HStack {
                    if manager.online {
                        Button("Open Dashboard") { manager.openDashboard() }
                            .buttonStyle(.borderedProminent)
                        Button("Open Workers") { manager.openWorkers() }
                            .help("See paired computers and add a worker")
                    }
                    if manager.online || manager.ownsProcess {
                        Button("Stop queuetie") { manager.stop() }
                            .disabled(!manager.ownsProcess || manager.starting)
                    } else if manager.blender == nil {
                        Button("Choose Blender…") { manager.chooseBlender() }
                            .buttonStyle(.borderedProminent)
                    } else {
                        Button("Start queuetie") { manager.start() }
                            .disabled(manager.copyingQueue)
                            .buttonStyle(.borderedProminent)
                            .disabled(manager.starting)
                    }
                }
                if manager.online {
                    Text("Open Workers to pair another computer or manage this one.")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                }
            }
            Divider()
            DisclosureGroup("Setup and diagnostics", isExpanded: $showSetup) { setupControls }
        }
        .padding(24)
        .frame(width: 520)
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            manager.refreshLoginStatus()
        }
    }

    private var setupControls: some View {
        VStack(alignment: .leading, spacing: 9) {
            VStack(alignment: .leading, spacing: 5) {
                LabeledContent("Blender", value: manager.blender?.path ?? "Choose Blender.app")
                LabeledContent("Queue folder", value: manager.queue.path)
            }
            .font(.caption)
            .foregroundStyle(.secondary)
            .lineLimit(1)
            .truncationMode(.middle)
            HStack {
                Group {
                    Button("Choose Blender…") { manager.chooseBlender() }
                    Button("Choose Queue Folder…") { manager.chooseQueue() }
                }
                .disabled(manager.ownsProcess || manager.starting || manager.copyingQueue)
            }
            HStack {
                Button("Back Up Queue…") { manager.copyQueue(restoring: false) }
                Button("Restore Queue to New Folder…") { manager.copyQueue(restoring: true) }
            }
            .disabled(!manager.canCopyQueue)
            if let message = manager.queueCopyStatus {
                Text(message).foregroundStyle(.secondary)
            } else if manager.online || manager.ownsProcess || manager.starting {
                Text("Stop the manager before backing up or restoring the queue.")
                    .foregroundStyle(.secondary)
            }
            Toggle("Start at login", isOn: Binding(
                get: { manager.startsAtLogin }, set: { manager.setStartAtLogin($0) }
            ))
            if manager.loginNeedsApproval {
                Button("Open Login Items Settings") { SMAppService.openSystemSettingsLoginItems() }
            }
            HStack {
                Button("Show Blender Extension") { manager.showExtension() }
                Button("Open Log") { manager.openLog() }
                    .disabled(!FileManager.default.fileExists(atPath: manager.log.path))
            }
        }
        .font(.callout)
        .padding(.top, 8)
    }
}

@MainActor
final class ManagerDelegate: NSObject, NSApplicationDelegate, ObservableObject {
    @Published private(set) var blender: URL?
    @Published private(set) var queue: URL
    @Published private(set) var online = false
    @Published private(set) var starting = false
    @Published private(set) var ownsProcess = false
    @Published private(set) var error: String?
    @Published private(set) var copyingQueue = false
    @Published private(set) var queueCopyStatus: String?

    var canCopyQueue: Bool { !online && !ownsProcess && !starting && !copyingQueue }
    @Published private(set) var startsAtLogin = false
    @Published private(set) var loginNeedsApproval = false

    private var child: Process?
    private var probe: Task<Void, Never>?
    private var deferredTermination = false
    private let defaults = UserDefaults.standard
    private let dashboard: URL
    private let support: URL
    private let startupCheck: Bool
    var log: URL { support.appendingPathComponent("manager.log") }
    var status: String { online ? "Manager online" : starting ? "Starting…" : ownsProcess ? "Stopping…" : "Manager stopped" }

    override init() {
        let home = FileManager.default.homeDirectoryForCurrentUser
        let process = ProcessInfo.processInfo
        let checking = process.arguments.contains("--startup-check")
        let queueOverride = process.environment["QUEUETIE_DATA"].map {
            URL(fileURLWithPath: $0, isDirectory: true)
        }
        let port = process.environment["QUEUETIE_PORT"].flatMap(Int.init)
        if checking && (process.environment["QUEUETIE_DATA"]?.hasPrefix("/") != true ||
                        !(port.map { (1024...65535).contains($0) && $0 != 8765 } ?? false)) {
            fputs("Startup check requires an isolated QUEUETIE_DATA and QUEUETIE_PORT.\n", stderr)
            exit(2)
        }
        startupCheck = checking
        dashboard = URL(string: "http://127.0.0.1:\(checking ? port! : 8765)")!
        support = checking ? queueOverride! : home.appendingPathComponent("Library/Application Support/queuetie", isDirectory: true)
        let defaults = UserDefaults.standard
        queue = checking ? queueOverride! : defaults.url(forKey: "queueFolder") ?? support.appendingPathComponent("Queue", isDirectory: true)
        blender = defaults.url(forKey: "blenderApp") ??
            [URL(fileURLWithPath: "/Applications/Blender.app"), home.appendingPathComponent("Applications/Blender.app")]
            .first { FileManager.default.isExecutableFile(atPath: $0.appendingPathComponent("Contents/MacOS/Blender").path) }
        super.init()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        if startupCheck {
            Task { await runStartupCheck() }
            return
        }
        refreshLoginStatus()
        start()
    }

    private func runStartupCheck() async {
        guard !(await detectManager()) else {
            fputs("Startup check port already hosts a manager.\n", stderr)
            exit(1)
        }
        do {
            try launch()
        } catch {
            fputs("Startup check failed: \(error.localizedDescription)\n", stderr)
            exit(1)
        }
        let launched = child
        let clock = ContinuousClock()
        let deadline = clock.now + .seconds(25)
        var ready = false
        while launched?.isRunning == true && clock.now < deadline {
            if await detectManager(), launched?.isRunning == true {
                ready = true
                break
            }
            try? await Task.sleep(for: .milliseconds(200))
        }
        stop()
        let stopped = clock.now + .seconds(8)
        while launched?.isRunning == true && clock.now < stopped {
            try? await Task.sleep(for: .milliseconds(100))
        }
        if launched?.isRunning == true {
            launched?.terminate()
            exit(1)
        }
        exit(ready && launched?.terminationStatus == 0 ? 0 : 1)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        sender.setActivationPolicy(.accessory)
        return false
    }

    func refreshLoginStatus() {
        let status = SMAppService.mainApp.status
        startsAtLogin = status == .enabled || status == .requiresApproval
        loginNeedsApproval = status == .requiresApproval
    }

    func setStartAtLogin(_ enabled: Bool) {
        do {
            if enabled { try SMAppService.mainApp.register() }
            else { try SMAppService.mainApp.unregister() }
            error = nil
        } catch {
            self.error = "Could not change Start at login: \(error.localizedDescription)"
        }
        refreshLoginStatus()
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if copyingQueue { return .terminateCancel }
        guard let child, child.isRunning else { return .terminateNow }
        deferredTermination = true
        stop()
        return .terminateLater
    }

    private func detectManager() async -> Bool {
        var request = URLRequest(url: dashboard.appendingPathComponent("health"))
        request.timeoutInterval = 1
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let code = (response as? HTTPURLResponse)?.statusCode,
              code == 200 || code == 503,
              let info = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return false }
        return info["ready"] is Bool
    }

    private func bundledPython(in app: URL) -> URL? {
        let root = app.appendingPathComponent("Contents/Resources")
        let versions = (try? FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: nil)) ?? []
        for version in versions.sorted(by: { $0.lastPathComponent.compare($1.lastPathComponent, options: .numeric) == .orderedDescending }) {
            let bin = version.appendingPathComponent("python/bin")
            let executables = (try? FileManager.default.contentsOfDirectory(at: bin, includingPropertiesForKeys: nil)) ?? []
            if let python = executables.first(where: { $0.lastPathComponent.range(of: #"^python3\.\d+$"#, options: .regularExpression) != nil
                && FileManager.default.isExecutableFile(atPath: $0.path) }) { return python }
        }
        return nil
    }

    func start() {
        guard !starting, !copyingQueue, child == nil else { return }
        starting = true
        error = nil
        queueCopyStatus = nil
        probe = Task {
            if await detectManager() {
                online = true
                starting = false
                return
            }
            do {
                try launch()
            } catch {
                starting = false
                self.error = error.localizedDescription
                return
            }
            for _ in 0..<65 {
                guard !Task.isCancelled, child?.isRunning == true else { return }
                if await detectManager() {
                    guard !Task.isCancelled, child?.isRunning == true else { return }
                    online = true
                    starting = false
                    return
                }
                try? await Task.sleep(for: .milliseconds(300))
            }
            starting = false
            error = "The manager did not respond. Open the log for details."
        }
    }

    private func launch() throws {
        guard let blender, let python = bundledPython(in: blender) else {
            throw LaunchIssue.blender
        }
        guard let program = Bundle.main.url(forResource: "desktop_update", withExtension: "py") else { throw LaunchIssue.resources }
        try FileManager.default.createDirectory(at: support, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: queue, withIntermediateDirectories: true)
        if !FileManager.default.fileExists(atPath: log.path) {
            FileManager.default.createFile(atPath: log.path, contents: nil)
        }
        let output = try FileHandle(forWritingTo: log)
        try output.truncate(atOffset: 0)
        let process = Process()
        process.executableURL = python
        process.arguments = ["-u", program.path, "--blender", blender.appendingPathComponent("Contents/MacOS/Blender").path,
                             "--port", String(dashboard.port ?? 8765)]
        if startupCheck {
            process.arguments?.append(contentsOf: ["--worker-bind", "127.0.0.1", "--worker-port", "0"])
        }
        process.environment = ProcessInfo.processInfo.environment.merging([
            "QUEUETIE_DATA": queue.path,
            "PYTHONDONTWRITEBYTECODE": "1"
        ]) { _, value in value }
        process.standardOutput = output
        process.standardError = output
        process.terminationHandler = { [weak self] task in
            try? output.close()
            // AppKit runs a modal loop while waiting for an application termination reply.
            RunLoop.main.perform(inModes: [.common, .modalPanel]) { [weak self] in
                MainActor.assumeIsolated {
                    guard let self, self.child === task else { return }
                    self.child = nil
                    self.ownsProcess = false
                    self.online = false
                    self.starting = false
                    if task.terminationStatus != 0 { self.error = "The manager stopped. Open the log for details." }
                    if self.deferredTermination { NSApp.reply(toApplicationShouldTerminate: true) }
                }
            }
        }
        try process.run()
        child = process
        ownsProcess = true
    }

    func stop() {
        probe?.cancel()
        starting = false
        child?.interrupt()
    }

    func chooseBlender() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.applicationBundle]
        panel.directoryURL = URL(fileURLWithPath: "/Applications", isDirectory: true)
        guard panel.runModal() == .OK, let selected = panel.url else { return }
        blender = selected
        defaults.set(selected, forKey: "blenderApp")
    }

    func chooseQueue() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.directoryURL = queue.deletingLastPathComponent()
        guard panel.runModal() == .OK, let selected = panel.url else { return }
        queue = selected
        defaults.set(selected, forKey: "queueFolder")
    }

    func copyQueue(restoring: Bool) {
        guard canCopyQueue else { return }
        guard let blender, let python = bundledPython(in: blender) else {
            queueCopyStatus = "Choose Blender before copying a queue."
            return
        }
        guard let program = Bundle.main.url(forResource: "queuetie", withExtension: "py") else {
            queueCopyStatus = LaunchIssue.resources.errorDescription
            return
        }

        let source: URL
        if restoring {
            let backup = NSOpenPanel()
            backup.title = "Choose a queue backup"
            backup.canChooseFiles = false
            backup.canChooseDirectories = true
            guard backup.runModal() == .OK, let selected = backup.url else { return }
            source = selected
        } else {
            source = queue
        }

        let target = NSSavePanel()
        target.title = restoring ? "Restore queue to a new folder" : "Back up queue to a new folder"
        target.message = restoring
            ? "A verified copy becomes the selected queue. The original queue and backup are kept."
            : "Keep the copy private. The queue includes worker pairing information. Back up external render folders separately."
        target.directoryURL = source.deletingLastPathComponent()
        target.nameFieldStringValue = source.lastPathComponent + (restoring ? " Restored" : " Backup")
        guard target.runModal() == .OK, let destination = target.url else { return }
        guard !FileManager.default.fileExists(atPath: destination.path) else {
            queueCopyStatus = "Choose a new folder name. Existing folders are kept."
            return
        }

        let process = Process()
        let errors = Pipe()
        process.executableURL = python
        process.arguments = ["-u", program.path, "--copy-queue-to", destination.path]
        process.environment = ProcessInfo.processInfo.environment.merging([
            "QUEUETIE_DATA": source.path,
            "PYTHONDONTWRITEBYTECODE": "1"
        ]) { _, value in value }
        process.standardOutput = FileHandle.nullDevice
        process.standardError = errors
        process.terminationHandler = { [weak self] task in
            let detail = String(decoding: errors.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
                .trimmingCharacters(in: .whitespacesAndNewlines)
            Task { @MainActor in
                guard let self else { return }
                self.copyingQueue = false
                guard task.terminationStatus == 0 else {
                    self.queueCopyStatus = detail.isEmpty ? "The queue copy failed." : detail
                    return
                }
                if restoring {
                    self.queue = destination
                    self.defaults.set(destination, forKey: "queueFolder")
                    self.queueCopyStatus = "Restored queue selected. Start queuetie to open it."
                } else {
                    self.queueCopyStatus = "Backup saved to \(destination.lastPathComponent)."
                }
                NSWorkspace.shared.activateFileViewerSelecting([destination])
            }
        }
        copyingQueue = true
        queueCopyStatus = restoring ? "Restoring queue…" : "Backing up queue…"
        do {
            try process.run()
        } catch {
            copyingQueue = false
            queueCopyStatus = error.localizedDescription
        }
    }

    func openWorkers() {
        var components = URLComponents(url: dashboard, resolvingAgainstBaseURL: false)
        components?.fragment = "workers"
        if let workers = components?.url { NSWorkspace.shared.open(workers) }
    }

    func showExtension() {
        if let extensionZip = Bundle.main.url(forResource: "Install in Blender", withExtension: "zip") {
            NSWorkspace.shared.activateFileViewerSelecting([extensionZip])
        }
    }

    func openDashboard() { NSWorkspace.shared.open(dashboard) }
    func openLog() { NSWorkspace.shared.open(log) }
}

private enum LaunchIssue: LocalizedError {
    case blender, resources

    var errorDescription: String? {
        switch self {
        case .blender: "Choose an installed Blender 4.5 or later app and start the manager."
        case .resources: "The manager files are missing from this copy of queuetie."
        }
    }
}
