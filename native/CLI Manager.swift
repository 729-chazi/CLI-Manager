//
//  CLI Manager — 本机命令行工具管理面板
//  Native SwiftUI client for the local Python backend.
//

import SwiftUI
import AppKit

// MARK: - Model

struct LatestInfo: Decodable {
    let latest: String?
}

struct Summary: Decodable {
    let total: Int
    let shadowed: Int
    let byManager: [String: Int]
    let byGroup: [String: Int]
    let packages: [String: Int]
    let offPath: Int
    /// false until the first update check has finished
    let checked: Bool?

    enum CodingKeys: String, CodingKey {
        case total, shadowed, packages
        case byManager = "by_manager"
        case byGroup = "by_group"
        case offPath = "off_path"
        case checked
    }
}

struct StateResponse: Decodable {
    /// the flat command list is no longer sent — the groups describe it fully
    let groups: [PackageGroup]?
    let latest: [String: LatestInfo]
    let summary: Summary
    let generatedAt: Double
    let favorites: [String]?

    enum CodingKeys: String, CodingKey {
        case groups, latest, summary, favorites
        case generatedAt = "generated_at"
    }
}

struct FavoritesResponse: Decodable {
    let ok: Bool?
    let favorites: [String]
}

struct JobPayload: Decodable {
    let id: String
    /// the kind of job ("check", "detect", "update", "uninstall") — kept so
    /// the payload stays self-describing even though the UI keys off the title
    let kind: String
    let title: String
    let status: String
    let progress: Int
    let progressTotal: Int
    /// the job *list* endpoint omits the log — only a single job carries it
    let log: [String]?
    let error: String?

    enum CodingKeys: String, CodingKey {
        case id, kind, title, status, progress, log, error
        case progressTotal = "progress_total"
    }
}

struct JobStart: Decodable {
    let jobId: String
    enum CodingKeys: String, CodingKey {
        case jobId = "job_id"
    }
}

struct VersionPayload: Decodable {
    let version: String?
}

/// A plain success answer.
struct OKResponse: Decodable {
    let ok: Bool
}

/// The result of "make this tool callable by name".
struct LinkResponse: Decodable {
    let ok: Bool
    let link: String
    let target: String
    let name: String
    let created: Bool
}

/// The error the backend explains in Chinese.
struct ErrorPayload: Decodable {
    let error: String
}

/// A package — the unit you actually install, upgrade and uninstall.
struct PackageGroup: Decodable, Identifiable, Hashable {
    let id: String
    let name: String
    let manager: String
    let package: String?
    let version: String?
    let description: String?
    let latest: String?
    let upgradable: Bool
    let commandCount: Int
    let usedCount: Int
    let effective: Bool
    let shadowed: Bool
    let offPath: Bool
    let effectiveCount: Int
    /// every command of this package is a dead symlink — nothing it ships runs
    let broken: Bool
    /// the owning package manager still knows this package
    let present: Bool
    /// a shortcut was created for it, so it is callable by name
    let linked: Bool
    /// on-disk footprint of the commands the package ships
    let size: Int
    let installed: Bool
    let used: Bool
    let group: String
    let commands: [GroupCommand]

    enum CodingKeys: String, CodingKey {
        case id, name, manager, package, version, description, latest
        case upgradable, effective, shadowed, used, installed
        case commandCount = "command_count"
        case usedCount = "used_count"
        case offPath = "off_path"
        case effectiveCount = "effective_count"
        case broken, present, linked, size
        case group, commands
    }
}

/// One command shipped by a package.
struct GroupCommand: Decodable, Identifiable, Hashable {
    let name: String
    let path: String
    let version: String?
    let usage: Int
    let description: String?
    let group: String
    let manager: String
    let effective: Bool
    let shadowed: Bool
    let offPath: Bool
    /// the symlink points at a file that no longer exists
    let broken: Bool
    let size: Int
    let mtime: Double

    var id: String { path }

    enum CodingKeys: String, CodingKey {
        case name, path, version, usage, description, group, manager
        case effective, shadowed, broken, size, mtime
        case offPath = "off_path"
    }
}

struct RescanResponse: Decodable {
    let ok: Bool
}

/// The version to show in the "可升级至" column.
///
/// A formula can be newer than the registry's "stable" build — openssl@3
/// ships 3.6.3 while brew's stable is 3.5.9 — so an older "latest" is
/// hidden instead of being shown like a downgrade.
func latestDisplay(_ group: PackageGroup) -> String {
    guard let latest = group.latest else { return "—" }
    if let version = group.version, Version.isNewer(version, than: latest) {
        return "—"
    }
    return latest
}

/// Text comparison like the Finder does it: case- and diacritic-insensitive,
/// and numbers inside the text count as numbers ("工具2" < "工具10").
///
/// The web client compares with the same rules (localeCompare with
/// numeric + sensitivity "base"), so both interfaces order the same data
/// the same way.
func compareText(_ lhs: String?, _ rhs: String?) -> Int {
    let a = lhs ?? "", b = rhs ?? ""
    if a == b { return 0 }
    let result = a.compare(b, options: [.caseInsensitive, .diacriticInsensitive, .numeric],
                           locale: Locale.current)
    return result == .orderedAscending ? -1 : (result == .orderedDescending ? 1 : 0)
}

/// Human readable byte count for the inspector.
func byteText(_ bytes: Int) -> String {
    guard bytes > 0 else { return "—" }
    let units = ["B", "KB", "MB", "GB"]
    var value = Double(bytes)
    var index = 0
    while value >= 1024 && index < units.count - 1 {
        value /= 1024
        index += 1
    }
    let number = index == 0 ? String(Int(value)) : String(format: "%.1f", value)
    return number + " " + units[index]
}

// MARK: - Presentation helpers

enum ManagerStyle {
    static func label(_ m: String) -> String {
        switch m {
        case "brew": return "Homebrew"
        case "npm": return "npm"
        case "pip": return "pip"
        case "uv": return "uv"
        case "cargo": return "Cargo (Rust)"
        case "go": return "Go"
        case "gem": return "Ruby Gem"
        case "manual": return "手工"
        case "system": return "系统"
        case "backup": return "备份"
        default: return m
        }
    }

    static func symbol(_ m: String) -> String {
        switch m {
        case "brew": return "mug.fill"
        case "npm": return "cube.box.fill"
        case "pip": return "chevron.left.forwardslash.chevron.right"
        case "uv": return "sun.max.fill"
        case "cargo": return "shippingbox.fill"
        case "go": return "bolt.horizontal.fill"
        case "gem": return "diamond.fill"
        case "manual": return "wrench.and.screwdriver.fill"
        case "system": return "gearshape.fill"
        case "backup": return "clock.badge.checkmark"
        default: return "terminal.fill"
        }
    }

    static func color(_ m: String) -> Color {
        switch m {
        case "brew": return .orange
        case "npm": return Color(red: 0.92, green: 0.30, blue: 0.32)
        case "pip": return Color(red: 0.22, green: 0.67, blue: 0.92)
        case "uv": return .purple
        case "cargo": return Color(red: 0.88, green: 0.44, blue: 0.20)
        case "go": return Color(red: 0.00, green: 0.72, blue: 0.84)
        case "gem": return Color(red: 0.88, green: 0.24, blue: 0.42)
        case "manual": return .secondary
        case "system": return .secondary.opacity(0.6)
        case "backup": return .secondary.opacity(0.45)
        default: return .secondary
        }
    }
}

/// Gives well-known CLI tools recognizable Launchpad-style icons & tints,
/// falling back cleanly to their package manager's icon and color.
enum ToolIconStyle {
    static func visual(for group: PackageGroup) -> (symbol: String, tint: Color) {
        let lower = group.name.lowercased()
        // AI & Agents
        if lower.contains("claude") || lower.contains("codex") || lower.contains("gemini")
            || lower.contains("kimi") || lower.contains("minimax") || lower.contains("ollama")
            || lower.contains("openai") || lower.contains("anthropic") {
            return ("sparkles", Color(red: 0.56, green: 0.36, blue: 0.96))
        }
        // Cloud & Deploy
        if lower.contains("vercel") || lower.contains("netlify") || lower.contains("wrangler")
            || lower.contains("aws") || lower.contains("gcloud") || lower.contains("fly")
            || lower.contains("supabase") || lower.contains("firebase") {
            return ("cloud.fill", Color(red: 0.20, green: 0.56, blue: 0.98))
        }
        // Git & GitHub
        if lower == "git" || lower == "gh" || lower.hasPrefix("git-") || lower.contains("lazygit") {
            return ("arrow.triangle.branch", Color(red: 0.94, green: 0.42, blue: 0.24))
        }
        // Media (FFmpeg, ImageMagick, yt-dlp, etc.)
        if lower.contains("ffmpeg") || lower.contains("yt-dlp") || lower.contains("imagemagick")
            || lower.contains("sox") || lower.contains("vlc") || lower.contains("mpv") {
            return ("film.fill", Color(red: 0.92, green: 0.32, blue: 0.52))
        }
        // Mobile / Apple / Android / HarmonyOS
        if lower.contains("asc") || lower.contains("xcode") || lower.contains("swift")
            || lower.contains("simctl") || lower.contains("ios") || lower.contains("cocoapods") {
            return ("iphone", Color(red: 0.16, green: 0.52, blue: 0.96))
        }
        if lower.contains("adb") || lower.contains("android") || lower.contains("gradle")
            || lower.contains("deveco") {
            return ("cpu.fill", Color(red: 0.24, green: 0.74, blue: 0.44))
        }
        // Containers & Infra
        if lower.contains("docker") || lower.contains("kubectl") || lower.contains("helm")
            || lower.contains("terraform") || lower.contains("podman") {
            return ("shippingbox.fill", Color(red: 0.14, green: 0.62, blue: 0.92))
        }
        // Databases
        if lower.contains("sql") || lower.contains("postgres") || lower.contains("redis")
            || lower.contains("mongo") || lower.contains("duckdb") {
            return ("cylinder.split.1x2.fill", Color(red: 0.26, green: 0.68, blue: 0.78))
        }
        // Network & HTTP
        if lower.contains("curl") || lower.contains("wget") || lower.contains("http")
            || lower.contains("ssh") || lower.contains("ngrok") || lower.contains("cloudflared")
            || lower.contains("tailscale") || lower.contains("nmap") {
            return ("network", Color(red: 0.18, green: 0.70, blue: 0.62))
        }
        // Languages & Runtimes
        if lower.contains("python") || lower.contains("pip") || lower.contains("pytest") {
            return ("chevron.left.forwardslash.chevron.right", Color(red: 0.22, green: 0.64, blue: 0.92))
        }
        if lower.contains("node") || lower.contains("pnpm") || lower.contains("yarn")
            || lower.contains("bun") || lower.contains("deno") || lower.contains("tsx")
            || lower.contains("typescript") || lower.contains("vite") {
            return ("cube.fill", Color(red: 0.28, green: 0.74, blue: 0.42))
        }
        // Search / Text / Productivity
        if lower == "jq" || lower == "rg" || lower == "ripgrep" || lower == "fd"
            || lower == "fzf" || lower == "bat" || lower == "tree" || lower == "tmux" {
            return ("magnifyingglass.circle.fill", Color(red: 0.88, green: 0.56, blue: 0.18))
        }
        // Lark / Feishu
        if lower.contains("lark") || lower.contains("feishu") {
            return ("paperplane.fill", Color(red: 0.18, green: 0.62, blue: 0.96))
        }
        return (ManagerStyle.symbol(group.manager), ManagerStyle.color(group.manager))
    }
}

/// Semver-ish comparison, kept in step with the Python backend and the web
/// client so all three agree on what "newer" means.
///
/// Rules:
///  * a leading "v" is ignored, "+build" metadata is ignored
///  * missing numeric segments count as zero, so 1.0 == 1.0.0
///  * a release outranks its own prerelease (1.2.0 > 1.2.0-stable)
///  * prerelease identifiers compare per semver (numeric < alphanumeric)
///  * non-numeric segments fall back to their text, so brew's r3223 > r3222
/// How much a command matters to this user.
enum Importance: String, CaseIterable, Identifiable {
    case all, favorite, used, installed, system

    var id: String { rawValue }

    var title: String {
        switch self {
        case .all: return "全部"
        case .favorite: return "收藏"
        case .used: return "常用"
        case .installed: return "我安装的"
        case .system: return "系统自带"
        }
    }

    var hint: String {
        switch self {
        case .all: return "清单里的所有命令"
        case .favorite: return "你手动标星的工具"
        case .used: return "你在 shell 历史里实际敲过的命令"
        case .installed: return "你自己安装的（非 macOS 自带）"
        case .system: return "macOS 自带的命令，一般不用管"
        }
    }

    var symbol: String {
        switch self {
        case .all: return "square.grid.2x2"
        case .favorite: return "star.fill"
        case .used: return "flame.fill"
        case .installed: return "shippingbox.fill"
        case .system: return "gearshape.fill"
        }
    }

    var tint: Color {
        switch self {
        case .all: return .accentColor
        case .favorite: return .yellow
        case .used: return .orange
        case .installed: return .accentColor
        case .system: return .secondary
        }
    }
}

enum Version {
    private struct Segment {
        let number: Int
        let raw: String
    }

    static func isNewer(_ candidate: String, than current: String) -> Bool {
        compare(candidate, current) == .orderedDescending
    }

    static func compare(_ a: String, _ b: String) -> ComparisonResult {
        let left = parse(a), right = parse(b)
        let count = max(left.core.count, right.core.count)
        for index in 0..<count {
            let x = index < left.core.count ? left.core[index] : Segment(number: 0, raw: "0")
            let y = index < right.core.count ? right.core[index] : Segment(number: 0, raw: "0")
            if x.number != y.number { return x.number > y.number ? .orderedDescending : .orderedAscending }
            if x.raw != y.raw { return x.raw > y.raw ? .orderedDescending : .orderedAscending }
        }
        if left.pre.isEmpty != right.pre.isEmpty {
            return left.pre.isEmpty ? .orderedDescending : .orderedAscending
        }
        return comparePrerelease(left.pre, right.pre)
    }

    private static func parse(_ version: String) -> (core: [Segment], pre: [String]) {
        var text = version.trimmingCharacters(in: .whitespacesAndNewlines)
        if let first = text.first, first == "v" || first == "V" { text.removeFirst() }
        if let plus = text.firstIndex(of: "+") { text = String(text[..<plus]) }

        var coreText = text
        var pre: [String] = []
        if let dash = text.firstIndex(of: "-") {
            coreText = String(text[..<dash])
            pre = String(text[text.index(after: dash)...]).split(separator: ".").map(String.init)
        }
        let core = coreText.split(separator: ".").map { raw -> Segment in
            let digits = raw.prefix(while: { $0.isNumber })
            return Segment(number: Int(digits) ?? 0, raw: String(raw))
        }
        return (core, pre)
    }

    private static func comparePrerelease(_ a: [String], _ b: [String]) -> ComparisonResult {
        for index in 0..<max(a.count, b.count) {
            guard index < a.count else { return .orderedAscending }
            guard index < b.count else { return .orderedDescending }
            let x = a[index], y = b[index]
            switch (Int(x), Int(y)) {
            case let (lx?, ly?):
                if lx != ly { return lx > ly ? .orderedDescending : .orderedAscending }
            case (_?, nil):
                // SemVer 2.0.0 §11.4.3: numeric identifiers always have lower precedence
                return .orderedAscending
            case (nil, _?):
                return .orderedDescending
            default:
                if x != y { return x > y ? .orderedDescending : .orderedAscending }
            }
        }
        return .orderedSame
    }
}

enum Fmt {
    static func size(_ bytes: Int) -> String {
        guard bytes > 0 else { return "—" }
        let units = ["B", "KB", "MB", "GB"]
        var value = Double(bytes)
        var index = 0
        while value >= 1024 && index < units.count - 1 {
            value /= 1024
            index += 1
        }
        return index == 0 ? "\(bytes) B" : String(format: "%.1f %@", value, units[index])
    }

    static func date(_ stamp: Double) -> String {
        guard stamp > 0 else { return "—" }
        let formatter = DateFormatter()
        formatter.dateFormat = "yyyy-MM-dd HH:mm"
        return formatter.string(from: Date(timeIntervalSince1970: stamp))
    }
}

// MARK: - Backend process

// MARK: - Backend process

final class BackendProcess {
    private let lock = NSLock()
    private var _port: Int?
    private var process: Process?
    private var outPipe: Pipe?
    private var errPipe: Pipe?
    private var stdoutCarry = ""
    /// Backend log lines. The closure runs on the main actor, so the app
    /// can append them to a @Published log without hopping threads itself.
    var onLog: (@MainActor (String) -> Void)?

    var port: Int? {
        lock.lock()
        defer { lock.unlock() }
        return _port
    }

    var isRunning: Bool {
        lock.lock()
        defer { lock.unlock() }
        return process?.isRunning ?? false
    }

    /// /usr/bin/python3 is only the Xcode Command Line Tools stub; without the
    /// CLT it cannot run at all. Try the usual interpreters in order.
    static func pythonCandidates() -> [String] {
        let home = NSHomeDirectory()
        return [
            "/usr/bin/python3",
            "/usr/local/bin/python3",
            "/opt/homebrew/bin/python3",
            "/usr/bin/python3.13", "/usr/bin/python3.12",
            "/usr/bin/python3.11", "/usr/bin/python3.10", "/usr/bin/python3.9",
            home + "/.local/bin/python3",
            home + "/opt/anaconda3/bin/python3",
        ]
    }

    func start(python: String) {
        stop()
        let resources = Bundle.main.resourceURL ?? URL(fileURLWithPath: NSTemporaryDirectory())
        let backend = resources.appendingPathComponent("backend")
        let task = Process()
        task.executableURL = URL(fileURLWithPath: python)
        task.arguments = ["cli_manager.py", "--port", "0", "--no-browser"]
        task.currentDirectoryURL = backend
        task.standardInput = FileHandle.nullDevice

        let out = Pipe()
        let err = Pipe()
        outPipe = out
        errPipe = err
        task.standardOutput = out
        task.standardError = err

        out.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            guard let self, let text = String(data: data, encoding: .utf8), !text.isEmpty else { return }
            self.consume(text)
        }
        err.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            guard let self, let text = String(data: data, encoding: .utf8), !text.isEmpty else { return }
            for line in text.split(separator: "\n") {
                let trimmed = line.trimmingCharacters(in: .whitespaces)
                Task { @MainActor in self.onLog?(trimmed) }
            }
        }
        task.terminationHandler = { [weak self] finished in
            Task { @MainActor in
                self?.onLog?("后端进程已退出（状态 \(finished.terminationStatus)）")
            }
        }

        do {
            try task.run()
            process = task
        } catch {
            Task { @MainActor in self.onLog?("无法启动后端: \(error.localizedDescription)") }
        }
    }

    /// stdout arrives in arbitrary chunks: hold the tail back until a newline
    /// completes the line, otherwise a split port line is missed.
    private func consume(_ text: String) {
        lock.lock()
        stdoutCarry += text
        let pieces = stdoutCarry.split(separator: "\n", omittingEmptySubsequences: false)
        stdoutCarry = pieces.last.map(String.init) ?? ""
        let complete = pieces.dropLast()
        lock.unlock()

        for piece in complete {
            let trimmed = piece.trimmingCharacters(in: .whitespaces)
            if trimmed.hasPrefix("CLI_MANAGER_PORT=") {
                let value = trimmed.split(separator: "=", maxSplits: 1).last.map(String.init) ?? ""
                if let parsed = Int(value), parsed > 0 {
                    lock.lock(); _port = parsed; lock.unlock()
                }
            } else if !trimmed.isEmpty {
                Task { @MainActor in self.onLog?(trimmed) }
            }
        }
    }

    func stop() {
        outPipe?.fileHandleForReading.readabilityHandler = nil
        errPipe?.fileHandleForReading.readabilityHandler = nil
        outPipe = nil
        errPipe = nil
        process?.terminate()
        process = nil
        lock.lock(); _port = nil; lock.unlock()
    }

    deinit { stop() }
}

// MARK: - App model

@MainActor
final class AppModel: ObservableObject {
    /// lets the app delegate shut the backend down on terminate
    static weak var shared: AppModel?

    @Published var groups: [PackageGroup] = []
    /// packages whose member commands are shown expanded
    @Published var expanded: Set<String> = []
    @Published var summary: Summary?
    @Published var generatedAt: Double = 0

    @Published var query = ""
    @Published var managerFilter: String?
    @Published var groupFilter: String?
    @Published var hideSystem = false
    /// Which slice of the inventory the table shows.
    ///
    /// "all" really means all: a package that no longer works (its commands
    /// are dead links) or that is installed outside the PATH is still a
    /// package the user has — and it is exactly the one they cannot find
    /// when they search for it.
    enum TableMode: String, Hashable {
        case all, outdated, shadowed, offPath
    }
    @Published var tableMode: TableMode = .all
    /// has the first update check finished?
    @Published var versionsChecked = false
    /// the last update check failed — the tile offers a retry instead of
    /// pretending it is still loading
    @Published var versionCheckFailed = false

    @Published var selectedID: String?
    @Published var selectedCommand: GroupCommand?
    @Published var showInspector = true
    @Published var job: JobPayload?
    @Published var toastMessage: String?
    @Published var banner: String?
    /// the button the banner offers — "重试" and friends
    @Published var bannerRetryTitle: String?
    var bannerRetry: (() -> Void)?
    @Published var backendLog: [String] = []
    enum ViewMode: String, CaseIterable, Identifiable {
        case cards, table
        var id: String { rawValue }
        var title: String {
            switch self {
            case .cards: return "启动台卡片"
            case .table: return "专业列表"
            }
        }
        var symbol: String {
            switch self {
            case .cards: return "square.grid.2x2"
            case .table: return "list.bullet"
            }
        }
    }
    @Published var viewMode: ViewMode = .cards
    @Published var confirmUninstall: PackageGroup?
    @Published var confirmUpdateAll = false
    /// the package the running job acts on — used to offer a retry
    var jobTarget: PackageGroup?
    /// How the package table is sorted. Every column of the table can be
    /// sorted by clicking its header — these are exactly those columns.
    enum SortKey: String, CaseIterable, Identifiable {
        case name, description, version, latest, size, usage, manager, path
        var id: String { rawValue }
        var title: String {
            switch self {
            case .name: return "名称"
            case .description: return "说明"
            case .version: return "版本"
            case .latest: return "可升级至"
            case .size: return "占用空间"
            case .usage: return "用过"
            case .manager: return "来源"
            case .path: return "路径"
            }
        }
        /// what the table sorts this column by
        var keyPath: KeyPath<TableRow, RowSortValue> {
            switch self {
            case .name: return \.sortName
            case .description: return \.sortDescription
            case .version: return \.sortVersion
            case .latest: return \.sortLatest
            case .size: return \.sortSize
            case .usage: return \.sortUsage
            case .manager: return \.sortManager
            case .path: return \.sortPath
            }
        }
    }
    /// The sort state of the table. Clicking a column header writes into it,
    /// the toolbar menu reads from it — one source of truth.
    @Published var sortOrder: [KeyPathComparator<TableRow>] = [
        KeyPathComparator(\.sortName, order: .forward)
    ]

    /// Which column the table is sorted by.
    var sortColumn: SortKey {
        get {
            guard let comparator = sortOrder.first else { return .name }
            let path = comparator.keyPath as AnyKeyPath
            return SortKey.allCases.first { $0.keyPath as AnyKeyPath == path } ?? .name
        }
        set {
            sortOrder = [KeyPathComparator(newValue.keyPath, order: sortAscending ? .forward : .reverse)]
        }
    }

    var sortAscending: Bool {
        get { (sortOrder.first?.order ?? .forward) == .forward }
        set {
            guard var comparator = sortOrder.first else {
                sortOrder = [KeyPathComparator(\.sortName, order: newValue ? .forward : .reverse)]
                return
            }
            comparator.order = newValue ? .forward : .reverse
            sortOrder = [comparator]
        }
    }
    /// which slice of the inventory the table shows
    @Published var importance: Importance = .installed
    @Published var favorites: Set<String> = []

    private let backend = BackendProcess()
    private var pollTask: Task<Void, Never>?
    private var baseURL: URL { URL(string: "http://127.0.0.1:\(backend.port ?? 0)")! }

    init() {
        AppModel.shared = self
    }

    /// Quick check that an interpreter can import everything the backend needs.
    private func pythonWorks(_ path: String) -> Bool {
        let task = Process()
        task.executableURL = URL(fileURLWithPath: path)
        task.arguments = ["-c", "import json, http.server, urllib.request, subprocess, concurrent.futures"]
        task.standardOutput = FileHandle.nullDevice
        task.standardError = FileHandle.nullDevice
        do {
            try task.run()
            task.waitUntilExit()
            return task.terminationStatus == 0
        } catch {
            return false
        }
    }

    // MARK: lifecycle

    func bootstrap() async {
        backend.onLog = { [weak self] line in
            guard let self else { return }
            self.backendLog.append(line)
            if self.backendLog.count > 400 { self.backendLog.removeFirst() }
        }
        guard let python = BackendProcess.pythonCandidates().first(where: {
            FileManager.default.isExecutableFile(atPath: $0) && self.pythonWorks($0)
        }) else {
            fail("后端启动失败：找不到可用的 Python 3 解释器",
                 advice: "装一个 Python 3（终端里执行 brew install python），再重启这个应用。")
            return
        }
        backend.start(python: python)

        // the backend prints its port only after the first full scan, which can
        // be slow on a cold cache (or right after a rebuild) — allow a
        // generous window before giving up, but fail fast if the process exits
        for attempt in 0..<400 {
            if backend.port != nil { break }
            if attempt >= 5 && !backend.isRunning { break }
            try? await Task.sleep(nanoseconds: 100_000_000)
        }
        guard backend.port != nil else {
            // the backend writes its own errors to stdout — show the tail so
            // the cause is visible instead of a bare timeout
            let tail = backendLog.suffix(6).joined(separator: "\n")
            fail(tail.isEmpty
                 ? "后端启动超时：首次扫描耗时过长"
                 : "后端启动失败：\n" + tail,
                 advice: "通常是第一次扫描太慢或后端被中断了，点重试再试一次。",
                 retry: { [weak self] in Task { await self?.bootstrap() } })
            return
        }
        await refresh()
        // the whole point of the app: know what is out of date right away
        await checkUpdates()
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 700_000_000)
                guard let self else { return }
                await self.pollJob()
            }
        }
    }

    func shutdown() {
        pollTask?.cancel()
        backend.stop()
    }

    // MARK: networking

    private func get<T: Decodable>(_ path: String) async throws -> T {
        let target = path.hasPrefix("http") ? path : baseURL.absoluteString + path
        var request = URLRequest(url: URL(string: target)!)
        request.timeoutInterval = 60
        request.setValue("1", forHTTPHeaderField: "X-CLI-Manager")
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
            throw NSError(domain: "cli-manager", code: -1, userInfo: [NSLocalizedDescriptionKey: "HTTP 请求失败: \(path)"])
        }
        return try JSONDecoder().decode(T.self, from: data)
    }

    /// The body is typed as [String: Any] because one field ("favorite")
    /// has to be a real JSON boolean — the server used to receive the
    /// *string* "false", which it read as true.
    private func post<T: Decodable>(_ path: String, body: [String: Any]? = nil) async throws -> T {
        var request = URLRequest(url: URL(string: baseURL.absoluteString + path)!)
        request.httpMethod = "POST"
        request.timeoutInterval = 60
        request.setValue("1", forHTTPHeaderField: "X-CLI-Manager")
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
            // the backend explains what went wrong in Chinese — show that
            // instead of a bare status code
            var message = "HTTP 请求失败: \(path)"
            if let payload = try? JSONDecoder().decode(ErrorPayload.self, from: data) {
                message = payload.error
            }
            throw NSError(domain: "cli-manager", code: -1, userInfo: [NSLocalizedDescriptionKey: message])
        }
        return try JSONDecoder().decode(T.self, from: data)
    }

    // MARK: data

    func refresh() async {
        do {
            let state: StateResponse = try await get("/api/state")
            groups = state.groups ?? []
            summary = state.summary
            generatedAt = state.generatedAt
            favorites = Set(state.favorites ?? [])
            versionsChecked = state.summary.checked ?? false
            // land on something instead of an empty inspector
            if selectedID == nil, let first = filteredGroups.first {
                selectedID = first.id
            }
        } catch {
            fail("读取数据失败：\(error.localizedDescription)",
                 advice: "后端可能还没起来或已经断开，点重试再读一次。",
                 retry: { [weak self] in Task { await self?.refresh() } })
        }
    }

    func rescan() async {
        clearBanner()
        do {
            let _: RescanResponse = try await post("/api/rescan")
            await refresh()
            toast("扫描完成")
        } catch {
            fail("扫描失败：\(error.localizedDescription)",
                 advice: "扫描要读各个包管理器的元数据，失败多半是权限或后端没响应。",
                 retry: { [weak self] in Task { await self?.rescan() } })
        }
    }

    func checkUpdates() async {
        if let active = job, active.status == "running" || active.status == "pending" {
            toast("当前有任务正在执行（\(active.title)），请稍候")
            return
        }
        clearBanner()
        versionCheckFailed = false
        do {
            let start: JobStart = try await post("/api/check-updates")
            job = JobPayload(id: start.jobId, kind: "check", title: "检查可升级项", status: "running",
                             progress: 0, progressTotal: 0, log: [], error: nil)
            await pollJob()
        } catch {
            versionCheckFailed = true
            fail("版本检查失败：\(error.localizedDescription)",
                 advice: "这通常是网络问题（GitHub / npm 查不到），网络恢复后点重试。",
                 retry: { [weak self] in Task { await self?.checkUpdates() } })
        }
    }



    /// Ask the binaries that no package manager owns for their version.
    /// They have no metadata to read, so the binary itself is the only
    /// source — running it is an explicit action, never a background one.
    func detectVersions() async {
        if let active = job, active.status == "running" || active.status == "pending" {
            toast("当前有任务正在执行（\(active.title)），请稍候")
            return
        }
        clearBanner()
        do {
            let start: JobStart = try await post("/api/detect-versions")
            job = JobPayload(id: start.jobId, kind: "detect", title: "探测缺失版本",
                             status: "running", progress: 0, progressTotal: 0, log: [], error: nil)
            await pollJob()
        } catch {
            fail("探测版本失败：\(error.localizedDescription)",
                 advice: "有些二进制不支持 --version，这不是错误；其它原因可以点重试。",
                 retry: { [weak self] in Task { await self?.detectVersions() } })
        }
    }


    /// Make a tool that is installed but not on the PATH callable by name.
    ///
    /// The backend drops a symlink into ~/.local/bin, which is already on the
    /// PATH — the user never has to touch a shell profile.
    func linkOnPath(_ group: PackageGroup) async {
        clearBanner()
        guard let path = group.commands.first?.path else { return }
        do {
            let body: [String: Any] = ["path": path]
            let response: LinkResponse = try await post("/api/link-on-path", body: body)
            await refresh()
            toast(response.created
                  ? "\(group.name) 已可用，现在可以直接敲 \(response.name)"
                  : "快捷方式已经存在")
        } catch {
            fail(error.localizedDescription,
                 advice: "快捷方式没有建成，原因见上面。改完可以再点一次。",
                 retry: { [weak self] in Task { await self?.linkOnPath(group) } })
        }
    }


    /// Delete a dead symlink left behind by an uninstalled package.
    ///
    /// Only the link goes — whatever it pointed at is left alone.
    func removeBroken(_ group: PackageGroup) async {
        guard let path = group.commands.first(where: { $0.broken })?.path
                ?? group.commands.first?.path else { return }
        do {
            let body: [String: Any] = ["path": path]
            let _: OKResponse = try await post("/api/remove-broken", body: body)
            await refresh()
            toast("已删除失效链接")
        } catch {
            fail(error.localizedDescription,
                 advice: "只有失效的符号链接才能这样清理；普通文件请自己决定。",
                 retry: { [weak self] in Task { await self?.removeBroken(group) } })
        }
    }


    var upgradableGroups: [PackageGroup] {
        baseGroups.filter { $0.upgradable && !$0.broken }
    }

    func updateAll() async {
        let targets = upgradableGroups
        guard !targets.isEmpty else {
            toast("当前没有可升级的工具")
            return
        }
        if let active = job, active.status == "running" || active.status == "pending" {
            toast("当前有任务正在执行（\(active.title)），请稍候")
            return
        }
        clearBanner()
        do {
            let items: [[String: Any]] = targets.map { group in
                var entry: [String: Any] = ["manager": group.manager, "name": group.name]
                if let pkg = group.package { entry["package"] = pkg }
                return entry
            }
            jobTarget = nil
            let start: JobStart = try await post("/api/update-all", body: ["items": items])
            job = JobPayload(id: start.jobId, kind: "update-all",
                             title: "全部升级（\(targets.count) 个工具）",
                             status: "running", progress: 0, progressTotal: targets.count,
                             log: [], error: nil)
            await pollJob()
        } catch {
            fail("全部升级启动失败：\(error.localizedDescription)",
                 advice: Self.failureAdvice(for: error.localizedDescription),
                 retry: { [weak self] in Task { await self?.updateAll() } })
        }
    }

    private func runUpdate(manager: String, package: String?, name: String) async {
        if let active = job, active.status == "running" || active.status == "pending" {
            toast("当前有任务正在执行（\(active.title)），请稍候")
            return
        }
        clearBanner()
        do {
            var body: [String: Any] = ["manager": manager]
            if let package { body["package"] = package }
            body["name"] = name
            jobTarget = groups.first { $0.id == "\(manager):\(package ?? name)" }
            let start: JobStart = try await post("/api/update", body: body)
            job = JobPayload(id: start.jobId, kind: "update", title: "升级 \(package ?? name)",
                             status: "running", progress: 0, progressTotal: 0, log: [], error: nil)
            await pollJob()
        } catch {
            fail("升级失败：\(error.localizedDescription)",
                 advice: Self.failureAdvice(for: error.localizedDescription),
                 retry: jobTarget.map { g in
                     { [weak self] in Task { await self?.update(g) } } })
        }
    }

    private func runUninstall(manager: String, package: String, name: String) async {
        if let active = job, active.status == "running" || active.status == "pending" {
            toast("当前有任务正在执行（\(active.title)），请稍候")
            return
        }
        clearBanner()
        do {
            let body: [String: Any] = ["manager": manager, "package": package, "name": name]
            jobTarget = groups.first { $0.id == "\(manager):\(package)" }
            let start: JobStart = try await post("/api/uninstall", body: body)
            job = JobPayload(id: start.jobId, kind: "uninstall", title: "卸载 \(package)",
                             status: "running", progress: 0, progressTotal: 0, log: [], error: nil)
            await pollJob()
        } catch {
            fail("卸载失败：\(error.localizedDescription)",
                 advice: Self.failureAdvice(for: error.localizedDescription),
                 retry: jobTarget.map { g in
                     { [weak self] in Task { await self?.uninstall(g) } } })
        }
    }

    private static func failureAdvice(for reason: String) -> String {
        let lower = reason.lowercased()
        if lower.contains("找不到命令") || lower.contains("errno 2") || lower.contains("no such file") {
            return "未在 PATH 中找到对应的包管理器，请确认它已正确安装，或展开任务日志查看具体命令。"
        }
        if lower.contains("permission denied") || lower.contains("eacces") || lower.contains("eperm") {
            return "权限不足，请检查目标目录权限，或复制任务日志中的命令在终端里执行。"
        }
        return "包管理器可能遇到网络或限流问题，可以稍后重试，或展开任务日志查看详细输出。"
    }

    private func setFavorite(name: String, favorite: Bool, group: PackageGroup? = nil) async {
        do {
            // a real JSON boolean — the string "false" was read as true
            let body: [String: Any] = ["name": name, "favorite": favorite]
            let response: FavoritesResponse = try await post("/api/favorites", body: body)
            favorites = Set(response.favorites)
        } catch {
            fail("收藏失败：\(error.localizedDescription)",
                 advice: "写收藏文件失败，检查一下磁盘空间和权限。",
                 retry: group.map { g in
                     { [weak self] in Task { await self?.toggleFavorite(g) } } })
        }
    }


    private func detectVersion(path: String, name: String) async {
        do {
            // build the query properly: paths like /usr/bin/g++ break naive
            // percent encoding because "+" and "&" survive urlQueryAllowed
            var components = URLComponents(string: baseURL.absoluteString + "/api/version")!
            components.queryItems = [URLQueryItem(name: "path", value: path)]
            let payload: VersionPayload = try await get(components.url!.absoluteString)
            if let value = payload.version {
                await refresh()
                toast("\(name) → \(value)")
            } else {
                toast("\(name) 未返回版本号")
            }
        } catch {
            fail("探测失败：\(error.localizedDescription)",
                 advice: "这个二进制可能不接受 --version，换个工具再试。")
        }
    }


    func revealPath(_ path: String) {
        let task = Process()
        task.executableURL = URL(fileURLWithPath: "/usr/bin/open")
        task.arguments = ["-R", path]
        task.terminationHandler = { [weak self] finished in
            Task { @MainActor in
                guard let self else { return }
                if finished.terminationStatus != 0 {
                    self.fail("无法在访达中显示：路径可能已失效",
                              advice: "文件已经不在原来的位置了，重新扫描一次看看新路径。",
                              retry: { [weak self] in Task { await self?.rescan() } })
                }
            }
        }
        do {
            try task.run()
        } catch {
            fail("无法在访达中显示：\(error.localizedDescription)",
                 advice: "路径可能已经失效，重新扫描一次看看新位置。",
                 retry: { [weak self] in Task { await self?.rescan() } })
        }
    }



    private func pollJob() async {
        // the backend creates a job as "pending" and the worker thread
        // flips it to "running" — polling must survive that first moment
        guard let current = job,
              current.status == "running" || current.status == "pending" else { return }
        do {
            let payload: JobPayload = try await get("/api/jobs/" + current.id)
            // a newer job may have replaced this one while the request was in flight
            guard job?.id == current.id else { return }
            job = payload
            if payload.status == "done" {
                await refresh()
                if payload.kind == "update-all",
                   let summaryLine = (payload.log ?? []).last(where: { $0.contains("全部升级结束") }) {
                    let clean = summaryLine.replacingOccurrences(of: #"^\[\d\d:\d\d:\d\d\]\s*"#,
                                                                 with: "", options: .regularExpression)
                    if clean.contains("失败 0 个") {
                        toast(clean)
                    } else {
                        fail(clean, advice: "部分工具未能升级，可点击上方任务栏展开查看详细日志。")
                    }
                } else {
                    toast(payload.title + " 完成")
                }
                try? await Task.sleep(nanoseconds: 1_800_000_000)
                if job?.id == payload.id && banner == nil { job = nil }
            } else if payload.status == "failed" {
                let reason = payload.error ?? "未知错误"
                switch payload.kind {
                case "check":
                    versionCheckFailed = true
                    fail(payload.title + " 失败：" + reason,
                         advice: "这通常是网络问题（GitHub / npm 查不到），网络恢复后点重试。",
                         retry: { [weak self] in Task { await self?.checkUpdates() } })
                case "detect":
                    fail(payload.title + " 失败：" + reason,
                         advice: "探测过程被打断了，点重试再跑一次。",
                         retry: { [weak self] in Task { await self?.detectVersions() } })
                case "update-all":
                    fail(payload.title + " 失败：" + reason,
                         advice: Self.failureAdvice(for: reason),
                         retry: { [weak self] in Task { await self?.updateAll() } })
                default:
                    let target = jobTarget
                    fail(payload.title + " 失败：" + reason,
                         advice: Self.failureAdvice(for: reason),
                         retry: target.map { group in
                            { [weak self] in
                                Task {
                                    if payload.kind == "uninstall" {
                                        await self?.uninstall(group)
                                    } else {
                                        await self?.update(group)
                                    }
                                }
                            }
                         })
                }
            }
        } catch {
            // the job id disappears when the backend restarts — stop polling
            guard job?.id == current.id else { return }
            job = nil
            fail("任务状态丢失（后端可能已重启）",
                 advice: "重新扫描一次就能重新拿到数据。",
                 retry: { [weak self] in Task { await self?.rescan() } })
        }
    }

    func toast(_ text: String) {
        toastMessage = text
    }

    /// Every failure goes through here: what went wrong, what to do about
    /// it, and — when it makes sense — a button that tries again.
    func fail(_ message: String, advice: String = "",
              retryTitle: String? = "重试", retry: (() -> Void)? = nil) {
        var text = message
        if !advice.isEmpty { text += "\n" + advice }
        banner = text
        bannerRetryTitle = retry == nil ? nil : retryTitle
        bannerRetry = retry
    }

    func clearBanner() {
        banner = nil
        bannerRetryTitle = nil
        bannerRetry = nil
    }

    func dismissJob() {
        guard let current = job, current.status != "running" && current.status != "pending" else { return }
        job = nil
    }

    var hasActiveFilters: Bool {
        tableMode != .all || managerFilter != nil || groupFilter != nil || hideSystem
            || !query.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    func clearFilters() {
        tableMode = .all
        managerFilter = nil
        groupFilter = nil
        hideSystem = false
        query = ""
    }

    func canUninstall(_ group: PackageGroup) -> Bool {
        guard group.package != nil else { return false }
        return !["go", "manual", "system", "backup"].contains(group.manager)
    }

    func copyString(_ text: String, message: String = "已复制") {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
        toast(message)
    }

    // MARK: derived


    /// The value a table row is sorted by.
    ///
    /// A package and the commands it ships carry the *same* value, so the
    /// table keeps them in one block: sorting is stable and the rows
    /// already arrive with the package in front of its own commands.
    enum RowSortValue: Comparable {
        case text(String)
        case number(Int)
        case version(String)

        static func compare(_ lhs: RowSortValue, _ rhs: RowSortValue) -> Int {
            switch (lhs, rhs) {
            case let (.text(a), .text(b)):
                // the table sorts with this comparator, so it has to use the
                // same rules as the model — otherwise the order the user
                // sees is not the order the model computed
                return compareText(a, b)
            case let (.number(a), .number(b)):
                return a < b ? -1 : (a > b ? 1 : 0)
            case let (.version(a), .version(b)):
                // the same comparison the rest of the app uses
                if Version.isNewer(a, than: b) { return 1 }
                if Version.isNewer(b, than: a) { return -1 }
                return 0
            default:
                return 0
            }
        }

        static func < (lhs: RowSortValue, rhs: RowSortValue) -> Bool {
            compare(lhs, rhs) < 0
        }
    }

    /// One line in the table: a package, or one of its commands when the
    /// package is expanded.
    struct TableRow: Identifiable {
        let id: String
        let group: PackageGroup
        let command: GroupCommand?
        /// position of the owning package in the unsorted list
        let parentIndex: Int

        var isChild: Bool { command != nil }
        var nameText: String { group.name }
        var descriptionText: String { group.description ?? "" }
        var versionText: String { group.version ?? "—" }
        var latestText: String { latestDisplay(group) }
        var managerText: String { ManagerStyle.label(group.manager) }
        var usageCount: Int { group.usedCount }
        /// the package on disk; a child row shows its own command
        var sizeBytes: Int { command?.size ?? group.size }
        var pathText: String {
            command?.path ?? group.commands.first?.path ?? ""
        }

        // A command row inherits the package's values, so the two never
        // drift apart when the table is sorted.
        var sortName: RowSortValue { .text(group.name.lowercased()) }
        var sortDescription: RowSortValue { .text(group.description ?? "") }
        var sortVersion: RowSortValue { .version(group.version ?? "") }
        var sortLatest: RowSortValue {
            let display = latestDisplay(group)
            return .version(display == "—" ? "" : display)
        }
        var sortSize: RowSortValue { .number(group.size) }
        var sortUsage: RowSortValue { .number(group.usedCount) }
        var sortManager: RowSortValue { .text(group.manager) }
        var sortPath: RowSortValue { .text(group.commands.first?.path ?? "") }
    }

    /// Packages the table shows, after the mode and importance filters.
    var filteredGroups: [PackageGroup] {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let filtered = groups.filter {
            matchesBase($0, needle: needle) && matchesMode($0)
        }
        // The header of the table owns the sort: clicking it writes the
        // column into sortOrder, and the rows are ordered here. The sort
        // is stable, so a package stays in front of its own commands.
        return filtered.sorted { lhs, rhs in
            let order = compareGroups(lhs, rhs)
            return sortAscending ? order < 0 : order > 0
        }
    }

    /// Compares two packages by the column the table is sorted by.
    private func compareGroups(_ lhs: PackageGroup, _ rhs: PackageGroup) -> Int {
        switch sortColumn {
        case .name:
            return compareText(lhs.name, rhs.name)
        case .description:
            return compareText(lhs.description, rhs.description)
        case .version:
            return compareVersionStrings(lhs.version, rhs.version)
        case .latest:
            return compareVersionStrings(lhs.latest, rhs.latest)
        case .size:
            return lhs.size == rhs.size ? 0 : (lhs.size < rhs.size ? -1 : 1)
        case .usage:
            return lhs.usedCount == rhs.usedCount ? 0 : (lhs.usedCount < rhs.usedCount ? -1 : 1)
        case .manager:
            return compareText(lhs.manager, rhs.manager)
        case .path:
            return compareText(lhs.commands.first?.path, rhs.commands.first?.path)
        }
    }

    /// Version comparison with the same semantics as the rest of the app.
    private func compareVersionStrings(_ lhs: String?, _ rhs: String?) -> Int {
        switch (lhs, rhs) {
        case (nil, nil): return 0
        case (nil, _): return -1
        case (_, nil): return 1
        case let (l?, r?):
            // "4.2.0" and "4.2" are the same version — a comparator that
            // answers -1 in both directions breaks the sort order
            switch Version.compare(l, r) {
            case .orderedAscending: return -1
            case .orderedDescending: return 1
            case .orderedSame: return 0
            }
        }
    }

    /// Filters that do not depend on which overview tile is active.
    private func matchesBase(_ group: PackageGroup, needle: String) -> Bool {
        switch importance {
        case .all: break
        case .favorite: if !isFavorite(group) { return false }
        case .used: if !group.used { return false }
        case .installed: if !group.installed { return false }
        case .system: if group.installed { return false }
        }
        if let managerFilter, group.manager != managerFilter { return false }
        if let groupFilter, group.group != groupFilter { return false }
        if hideSystem && group.manager == "system" { return false }
        guard !needle.isEmpty else { return true }
        var haystack = group.name + " "
        haystack += (group.description ?? "") + " "
        haystack += group.manager + " " + group.group + " "
        haystack += group.commands.map { $0.name + " " + $0.path }.joined(separator: " ")
        return haystack.lowercased().contains(needle)
    }

    /// The overview tile currently in force.
    private func matchesMode(_ group: PackageGroup) -> Bool {
        switch tableMode {
        case .all: return true
        case .outdated: return group.upgradable
        case .shadowed: return group.shadowed
        case .offPath: return group.offPath
        }
    }

    /// Packages matching every filter except the overview tile, so the tile
    /// counts can say how many rows each tile would show.
    var baseGroups: [PackageGroup] {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return groups.filter { matchesBase($0, needle: needle) }
    }

    /// Flat rows for the table: each package, followed by its commands when
    /// it is expanded (or when the search matched one of them).
    var tableRows: [TableRow] {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        var rows: [TableRow] = []
        for (index, group) in filteredGroups.enumerated() {
            rows.append(TableRow(id: group.id, group: group, command: nil, parentIndex: index))
            let matched = !needle.isEmpty && group.commands.contains {
                $0.name.lowercased().contains(needle)
                    || $0.path.lowercased().contains(needle)
            }
            if expanded.contains(group.id) || matched {
                for command in group.commands {
                    // a separator that cannot occur in a path or a package
                    // name, so the group can be recovered from the row id
                    rows.append(TableRow(id: group.id + "\u{1}" + command.id,
                                         group: group, command: command, parentIndex: index))
                }
            }
        }
        return rows
    }

    func toggleExpanded(_ id: String) {
        if expanded.contains(id) { expanded.remove(id) } else { expanded.insert(id) }
    }

    var selectedGroup: PackageGroup? {
        guard let selectedID else { return nil }
        // a child row carries "<group id>\u{1}<command path>"; the selection
        // is about the package, so keep only the group part
        let groupId = selectedID.split(separator: "\u{1}", maxSplits: 1,
                                          omittingEmptySubsequences: false).first
            .map(String.init) ?? selectedID
        return groups.first { $0.id == groupId }
    }

    func isFavorite(_ group: PackageGroup) -> Bool {
        group.commands.contains { favorites.contains($0.name) }
    }



    /// Counts for the overview tiles. Each number is exactly how many rows
    /// the table shows when that tile is clicked, given the current filters.
    var overviewCounts: (total: Int, upgradable: Int, shadowed: Int, offPath: Int) {
        let base = baseGroups
        return (
            base.count,
            base.filter { $0.upgradable }.count,
            base.filter { $0.shadowed }.count,
            base.filter { $0.offPath }.count
        )
    }

    /// Packages per source — counted from the groups so the numbers match
    /// the table (the flat command list counted binaries).
    var managerCounts: [(String, Int)] {
        var counts: [String: Int] = [:]
        for group in groups {
            counts[group.manager, default: 0] += 1
        }
        return counts.sorted { $0.value > $1.value }
    }

    var groupCounts: [(String, Int)] {
        var counts: [String: Int] = [:]
        for group in groups {
            counts[group.group, default: 0] += 1
        }
        return counts.sorted { $0.value > $1.value }
    }

    /// How many packages fall into each importance bucket.
    var importanceCounts: [String: Int] {
        var counts: [String: Int] = [:]
        for group in groups {
            counts["all", default: 0] += 1
            if isFavorite(group) { counts["favorite", default: 0] += 1 }
            if group.used { counts["used", default: 0] += 1 }
            if group.installed { counts["installed", default: 0] += 1 }
            else { counts["system", default: 0] += 1 }
        }
        return counts
    }

    // MARK: package level actions

    /// The command that represents a package — the one a package manager
    /// would name.
    private func primaryName(_ group: PackageGroup) -> String? {
        group.commands.first(where: { $0.effective })?.name
            ?? group.commands.first?.name
            ?? group.name
    }

    func toggleFavorite(_ group: PackageGroup) async {
        // The star shows whether *any* command of the package is starred, so
        // un-starring has to clear every one of them — otherwise the star
        // comes straight back.
        let commands = group.commands
        guard !commands.isEmpty else { return }
        if isFavorite(group) {
            for command in commands where favorites.contains(command.name) {
                await setFavorite(name: command.name, favorite: false, group: group)
            }
        } else if let name = primaryName(group) {
            await setFavorite(name: name, favorite: true, group: group)
        }
    }

    func update(_ group: PackageGroup) async {
        await runUpdate(manager: group.manager, package: group.package, name: group.name)
    }

    func uninstall(_ group: PackageGroup) async {
        guard let package = group.package else {
            fail("\(group.name) 没有包管理器可用的卸载通道",
                 advice: "它不属于任何包管理器，要清理的话得自己删掉那个文件。")
            return
        }
        await runUninstall(manager: group.manager, package: package, name: group.name)
    }

    func reveal(_ group: PackageGroup) {
        guard let path = group.commands.first?.path else { return }
        revealPath(path)
    }

    func copyPath(_ group: PackageGroup) {
        guard let path = group.commands.first?.path else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(path, forType: .string)
        toast("路径已复制")
    }

    func detectVersion(_ group: PackageGroup) async {
        guard let path = group.commands.first?.path else { return }
        await detectVersion(path: path, name: group.name)
    }


    // (managerCounts / groupCounts live below — they count packages, not
    // binaries, so they line up with the table)
}

// MARK: - App entry

@main
struct CLIManagerApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @StateObject private var model = AppModel()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(model)
                .frame(minWidth: 980, minHeight: 620)
                .task { await model.bootstrap() }
                .onDisappear { model.shutdown() }
        }
        .windowToolbarStyle(.unified)
        .defaultSize(width: 1450, height: 860)
        .commands {
            CommandGroup(replacing: .newItem) {}
            CommandMenu("工具") {
                Button("重新扫描") { Task { await model.rescan() } }
                    .keyboardShortcut("r", modifiers: .command)
                Button("检查更新") { Task { await model.checkUpdates() } }
                    .keyboardShortcut("u", modifiers: .command)
                Button("全部升级") {
                    if !model.upgradableGroups.isEmpty {
                        model.confirmUpdateAll = true
                    } else {
                        model.toast("当前没有可升级的工具")
                    }
                }
                    .keyboardShortcut("u", modifiers: [.command, .shift])
                Button("探测缺失版本") { Task { await model.detectVersions() } }
                    .keyboardShortcut("d", modifiers: [.command, .shift])
                Divider()
                Button("启动台卡片视图") { model.viewMode = .cards }
                    .keyboardShortcut("1", modifiers: .command)
                Button("专业列表视图") { model.viewMode = .table }
                    .keyboardShortcut("2", modifiers: .command)
                Divider()
                Button("在访达中显示") {
                    if let group = model.selectedGroup { model.reveal(group) }
                }
                Button("复制路径") {
                    if let group = model.selectedGroup { model.copyPath(group) }
                }
            }
        }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    /// .onDisappear covers a normal quit; this covers the rest
    func applicationWillTerminate(_ notification: Notification) {
        MainActor.assumeIsolated {
            AppModel.shared?.shutdown()
        }
    }
}

// MARK: - Root view

struct RootView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        NavigationSplitView {
            SidebarView()
                .navigationSplitViewColumnWidth(min: 210, ideal: 236, max: 300)
        } detail: {
            ContentView()
        }
        .overlay(alignment: .top) {
            if let banner = model.banner {
                BannerView(text: banner,
                           retryTitle: model.bannerRetryTitle,
                           onRetry: model.bannerRetry) { model.clearBanner() }
                    .padding(.top, 10)
            }
        }
        .overlay(alignment: .bottom) {
            if let toast = model.toastMessage {
                ToastView(text: toast)
                    .padding(.bottom, 18)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
        }
        .task(id: model.toastMessage) {
            guard model.toastMessage != nil else { return }
            do {
                try await Task.sleep(nanoseconds: 2_600_000_000)
            } catch {
                return // a newer toast took over; let it run its own timer
            }
            withAnimation { model.toastMessage = nil }
        }
        .background(WindowSizer())
    }
}

/// macOS restores the previous window frame on relaunch; make sure the app
/// opens wide enough to show every column. Only a minimum is enforced — a
/// window the user deliberately made bigger is left alone, and its position
/// is never reset.
struct WindowSizer: NSViewRepresentable {
    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> NSView {
        let view = NSView(frame: .zero)
        let coordinator = context.coordinator
        coordinator.view = view
        // the view may not be attached to a window yet — retry for a moment
        for attempt in 0..<20 {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.05 * Double(attempt + 1)) {
                coordinator.applyIfPossible()
            }
        }
        return view
    }

    func updateNSView(_ nsView: NSView, context: Context) {
        context.coordinator.applyIfPossible()
    }

    final class Coordinator: NSObject {
        weak var view: NSView?
        private var applied = false

        func applyIfPossible() {
            guard !applied, let window = view?.window else { return }
            let current = window.contentView?.frame.size ?? .zero
            let target = NSSize(width: max(current.width, 1430), height: max(current.height, 820))
            if target != current {
                window.setContentSize(target)
            }
            applied = true
        }
    }
}

struct BannerView: View {
    let text: String
    var retryTitle: String? = nil
    var onRetry: (() -> Void)? = nil
    let onClose: () -> Void

    private var lines: (title: String, detail: String?) {
        let parts = text.split(separator: "\n", maxSplits: 1, omittingEmptySubsequences: false)
        let title = parts.first.map(String.init) ?? text
        let detail = parts.count > 1 ? String(parts[1]) : nil
        return (title, detail)
    }

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            ZStack {
                Circle()
                    .fill(Color.orange.opacity(0.18))
                    .frame(width: 28, height: 28)
                Image(systemName: "exclamationmark.triangle.fill")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(.orange)
            }
            .padding(.top, 1)

            VStack(alignment: .leading, spacing: 3) {
                Text(lines.title)
                    .font(.system(size: 12.5, weight: .semibold))
                    .foregroundStyle(.primary)
                    .textSelection(.enabled)
                if let detail = lines.detail, !detail.isEmpty {
                    Text(detail)
                        .font(.system(size: 11.5))
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }

            Spacer(minLength: 8)

            HStack(spacing: 8) {
                if let retryTitle, let onRetry {
                    Button {
                        onClose()
                        onRetry()
                    } label: {
                        Text(retryTitle)
                            .font(.system(size: 11.5, weight: .medium))
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(.orange)
                    .controlSize(.small)
                }
                Button {
                    onClose()
                } label: {
                    Image(systemName: "xmark")
                        .font(.system(size: 10, weight: .bold))
                        .frame(width: 20, height: 20)
                        .background(.quaternary.opacity(0.5), in: Circle())
                }
                .buttonStyle(.plain)
                .foregroundStyle(.secondary)
                .help("关闭提示")
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .background(.ultraThickMaterial, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .strokeBorder(
                    LinearGradient(
                        colors: [.orange.opacity(0.55), .orange.opacity(0.18)],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    ),
                    lineWidth: 1
                )
        )
        .shadow(color: .black.opacity(0.26), radius: 18, y: 8)
        .frame(maxWidth: 620)
        .transition(.move(edge: .top).combined(with: .opacity))
    }
}

struct ToastView: View {
    let text: String
    var body: some View {
        HStack(spacing: 7) {
            Image(systemName: "checkmark.circle.fill")
                .font(.system(size: 12.5, weight: .semibold))
                .foregroundStyle(.green)
            Text(text)
                .font(.system(size: 12.5, weight: .medium))
                .foregroundStyle(.primary)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 9)
        .background(.ultraThickMaterial, in: Capsule())
        .overlay(Capsule().strokeBorder(.primary.opacity(0.12), lineWidth: 0.8))
        .shadow(color: .black.opacity(0.24), radius: 14, y: 6)
    }
}

// MARK: - Sidebar

struct SidebarView: View {
    @EnvironmentObject private var model: AppModel

    private let gridColumns = [
        GridItem(.flexible(), spacing: 8),
        GridItem(.flexible(), spacing: 8),
    ]

    var body: some View {
        List {
            Section("概览") {
                let counts = model.overviewCounts
                LazyVGrid(columns: gridColumns, spacing: 8) {
                    StatTile(title: "全部工具", value: counts.total,
                             tint: .accentColor, symbol: "square.grid.2x2.fill",
                             active: model.tableMode == .all,
                             hint: "查看所有已扫描到的命令行工具（含未启用与版本冲突）") {
                        model.tableMode = .all
                    }
                    StatTile(title: "可升级", value: counts.upgradable,
                             tint: .green, symbol: "arrow.up.circle.fill",
                             active: model.tableMode == .outdated,
                             pending: !model.versionsChecked && !model.versionCheckFailed,
                             failed: model.versionCheckFailed,
                             hint: model.versionsChecked
                                ? "只看有新版本可升级的工具"
                                : "还没有检查过版本，点这里开始检查") {
                        if !model.versionsChecked {
                            Task { await model.checkUpdates() }
                            return
                        }
                        model.tableMode = model.tableMode == .outdated ? .all : .outdated
                    }
                    StatTile(title: "版本冲突", value: counts.shadowed,
                             tint: .orange, symbol: "square.on.square.fill",
                             active: model.tableMode == .shadowed,
                             hint: "同名遮挡：系统里装了多个同名版本，靠后的被挡住了") {
                        model.tableMode = model.tableMode == .shadowed ? .all : .shadowed
                    }
                    StatTile(title: "未启用", value: counts.offPath,
                             tint: .yellow, symbol: "exclamationmark.triangle.fill",
                             active: model.tableMode == .offPath,
                             hint: "不在 PATH 中：已安装但在终端里直接敲名字调不出来，可一键启用") {
                        model.tableMode = model.tableMode == .offPath ? .all : .offPath
                    }
                }
                .padding(.vertical, 4)
                .listRowInsets(EdgeInsets(top: 2, leading: 6, bottom: 2, trailing: 6))
                .listRowBackground(Color.clear)
            }

            Section("重要度") {
                ForEach(Importance.allCases) { level in
                    FilterRow(
                        title: level.title,
                        count: model.importanceCounts[level.rawValue] ?? 0,
                        symbol: level.symbol,
                        tint: level.tint,
                        active: model.importance == level
                    ) {
                        model.importance = level
                    }
                }
                Text(model.importance.hint)
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .padding(.horizontal, 8)
                    .padding(.top, 2)
                    .padding(.bottom, 4)
            }

            Section("安装来源") {
                FilterRow(
                    title: "全部来源",
                    count: model.importanceCounts["all"] ?? 0,
                    symbol: "square.grid.2x2",
                    tint: .accentColor,
                    active: model.managerFilter == nil
                ) {
                    model.managerFilter = nil
                }
                ForEach(model.managerCounts, id: \.0) { name, count in
                    FilterRow(
                        title: ManagerStyle.label(name),
                        count: count,
                        symbol: ManagerStyle.symbol(name),
                        tint: ManagerStyle.color(name),
                        active: model.managerFilter == name
                    ) {
                        model.managerFilter = model.managerFilter == name ? nil : name
                    }
                }
            }

            Section("目录分组") {
                FilterRow(
                    title: "全部分组",
                    count: model.importanceCounts["all"] ?? 0,
                    symbol: "folder",
                    tint: .accentColor,
                    active: model.groupFilter == nil
                ) {
                    model.groupFilter = nil
                }
                ForEach(model.groupCounts, id: \.0) { name, count in
                    FilterRow(
                        title: name,
                        count: count,
                        symbol: "folder.fill",
                        tint: .accentColor,
                        active: model.groupFilter == name
                    ) {
                        model.groupFilter = model.groupFilter == name ? nil : name
                    }
                }
            }

            Section("显示") {
                Toggle("隐藏系统命令", isOn: $model.hideSystem)
                    .font(.system(size: 12.5))
            }
        }
        .listStyle(.sidebar)
        .safeAreaInset(edge: .bottom) {
            HStack(spacing: 7) {
                Circle()
                    .fill(model.generatedAt > 0 ? Color.green : Color.orange)
                    .frame(width: 6, height: 6)
                Text(model.generatedAt > 0 ? "扫描于 " + Fmt.date(model.generatedAt) : "正在初始化…")
                    .font(.system(size: 10.5))
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                Spacer(minLength: 4)
                Button {
                    Task { await model.detectVersions() }
                } label: {
                    Image(systemName: "wand.and.stars")
                        .font(.system(size: 11))
                        .foregroundStyle(.secondary)
                }
                .buttonStyle(.plain)
                .help("批量探测手工安装工具的缺失版本 (⇧⌘D)")
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(.bar)
            .overlay(alignment: .top) { Divider() }
        }
    }
}

/// A compact 2×2 Bento summary card that doubles as a filter switch.
struct StatTile: View {
    let title: String
    let value: Int
    let tint: Color
    let symbol: String
    var active: Bool = false
    var pending: Bool = false
    /// the check failed — the tile becomes a retry button
    var failed: Bool = false
    var hint: String = ""
    var action: () -> Void = {}

    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            VStack(alignment: .leading, spacing: 7) {
                HStack(alignment: .center) {
                    Image(systemName: symbol)
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(active ? .white : tint)
                        .frame(width: 24, height: 24)
                        .background(
                            active ? AnyShapeStyle(tint.gradient) : AnyShapeStyle(tint.opacity(0.16)),
                            in: RoundedRectangle(cornerRadius: 7, style: .continuous)
                        )
                    Spacer(minLength: 0)
                    if pending {
                        ProgressView()
                            .controlSize(.small)
                            .scaleEffect(0.65)
                    } else {
                        Text(failed ? "重试" : "\(value)")
                            .font(.system(size: 18, weight: .bold, design: .rounded))
                            .monospacedDigit()
                            .foregroundStyle(failed ? Color.orange : (active ? tint : Color.primary))
                    }
                }
                Text(title)
                    .font(.system(size: 11, weight: active ? .semibold : .medium))
                    .foregroundStyle(active ? Color.primary : .secondary)
                    .lineLimit(1)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 9)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .fill(
                        active
                            ? tint.opacity(0.16)
                            : (hovering ? Color.primary.opacity(0.07) : Color.primary.opacity(0.04))
                    )
            )
            .overlay(
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .strokeBorder(
                        active ? tint.opacity(0.55) : Color.primary.opacity(hovering ? 0.12 : 0.06),
                        lineWidth: active ? 1.2 : 0.8
                    )
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .animation(.easeOut(duration: 0.14), value: hovering)
        .animation(.easeOut(duration: 0.16), value: active)
        .help(hint)
    }
}

struct FilterRow: View {
    let title: String
    let count: Int
    let symbol: String
    let tint: Color
    let active: Bool
    let action: () -> Void

    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 8) {
                Image(systemName: symbol)
                    .font(.system(size: 11, weight: active ? .semibold : .medium))
                    .foregroundStyle(active ? tint : tint.opacity(0.75))
                    .frame(width: 16)
                Text(title)
                    .font(.system(size: 12.5, weight: active ? .semibold : .regular))
                    .foregroundStyle(active ? Color.primary : Color.primary.opacity(0.8))
                    .lineLimit(1)
                Spacer(minLength: 4)
                Text("\(count)")
                    .font(.system(size: 10.5, weight: active ? .semibold : .medium).monospacedDigit())
                    .foregroundStyle(active ? tint : Color.secondary)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 1.5)
                    .background(
                        Capsule()
                            .fill(active ? tint.opacity(0.18) : Color.primary.opacity(0.06))
                    )
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 4.5)
            .background(
                RoundedRectangle(cornerRadius: 7, style: .continuous)
                    .fill(
                        active
                            ? tint.opacity(0.15)
                            : (hovering ? Color.primary.opacity(0.05) : Color.clear)
                    )
            )
            .overlay(
                RoundedRectangle(cornerRadius: 7, style: .continuous)
                    .strokeBorder(active ? tint.opacity(0.42) : Color.clear, lineWidth: 0.8)
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
    }
}

// MARK: - Content

struct ContentView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        VStack(spacing: 0) {
            if model.job != nil {
                JobBar()
                Divider()
            }
            if model.hasActiveFilters {
                ActiveFilterBar()
                Divider()
            }
            if model.filteredGroups.isEmpty {
                ContentUnavailableView {
                    Label("没有找到匹配的工具", systemImage: "magnifyingglass")
                } description: {
                    Text("换个关键词试试，或清掉左侧的筛选条件。")
                } actions: {
                    if model.hasActiveFilters {
                        Button("清除所有筛选") {
                            model.clearFilters()
                        }
                        .buttonStyle(.bordered)
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if model.viewMode == .cards {
                CLIGridView()
            } else {
                CLITable()
            }
        }
        .navigationTitle("CLI Manager")
        .navigationSubtitle(subtitleText)
        .searchable(text: $model.query, placement: .toolbar, prompt: "搜索工具名 / 用途 / 路径")
        .toolbar {
            ToolbarItemGroup {
                Picker("视图模式", selection: $model.viewMode) {
                    ForEach(AppModel.ViewMode.allCases) { mode in
                        Label(mode.title, systemImage: mode.symbol).tag(mode)
                    }
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .help("在「启动台卡片」与「专业列表」之间切换（⌘1 / ⌘2）")

                Button {
                    Task { await model.rescan() }
                } label: {
                    Label("重新扫描", systemImage: "arrow.clockwise")
                }
                .help("重新扫描本机 CLI（⌘R）")

                Picker("", selection: $model.importance) {
                    ForEach(Importance.allCases) { level in
                        Text(level.title).tag(level)
                    }
                }
                .pickerStyle(.menu)
                .labelsHidden()
                .frame(width: 108)
                .help(model.importance.hint)

                Menu {
                    Picker("排序", selection: Binding(
                        get: { model.sortColumn },
                        set: { model.sortColumn = $0 })) {
                        ForEach(AppModel.SortKey.allCases) { key in
                            Text(key.title).tag(key)
                        }
                    }
                    Divider()
                    Button {
                        model.sortAscending.toggle()
                    } label: {
                        Label(model.sortAscending ? "升序" : "降序",
                              systemImage: model.sortAscending ? "arrow.up" : "arrow.down")
                    }
                } label: {
                    Label("排序", systemImage: "arrow.up.arrow.down")
                }
                .help("排序方式")

                Button {
                    Task { await model.checkUpdates() }
                } label: {
                    Label("检查更新", systemImage: "arrow.down.circle")
                }
                .help("检查 npm / PyPI / Homebrew / GitHub 上的最新版本（⌘U）")

                if !model.upgradableGroups.isEmpty {
                    Button {
                        model.confirmUpdateAll = true
                    } label: {
                        Label("全部升级 (\(model.upgradableGroups.count))",
                              systemImage: "arrow.up.circle.fill")
                    }
                    .tint(.green)
                    .help("一键依次升级当前可升级的 \(model.upgradableGroups.count) 个工具（⇧⌘U）")
                }

                Button {
                    model.showInspector.toggle()
                } label: {
                    Label("详情", systemImage: "sidebar.right")
                }
                .help("显示 / 隐藏右侧详情面板")
            }
        }
        .inspector(isPresented: $model.showInspector) {
            InspectorView()
                .inspectorColumnWidth(min: 270, ideal: 320, max: 420)
        }
        .alert("确认卸载", isPresented: Binding(
            get: { model.confirmUninstall != nil },
            set: { if !$0 { model.confirmUninstall = nil } }
        )) {
            Button("取消", role: .cancel) { model.confirmUninstall = nil }
            Button("卸载", role: .destructive) {
                if let group = model.confirmUninstall {
                    Task { await model.uninstall(group) }
                }
                model.confirmUninstall = nil
            }
        } message: {
            Text("将移除整个工具包 \(model.confirmUninstall?.package ?? model.confirmUninstall?.name ?? "")，此操作不可撤销。")
        }
        .alert("确认全部升级", isPresented: $model.confirmUpdateAll) {
            Button("取消", role: .cancel) {}
            Button("开始升级") {
                Task { await model.updateAll() }
            }
        } message: {
            let count = model.upgradableGroups.count
            let preview = model.upgradableGroups.prefix(6).map(\.name).joined(separator: "、")
            let suffix = count > 6 ? " 等 \(count) 个工具" : "（共 \(count) 个工具）"
            Text("将依次升级 \(preview)\(suffix)。升级过程互不干扰，即使个别工具失败也会继续升级其余工具。")
        }
    }

    private var subtitleText: String {
        guard model.summary != nil else { return "正在载入…" }
        let groups = model.filteredGroups
        // the commands the visible packages ship — the same number the
        // row chips show, not only the ones that happen to be on the PATH
        let commands = groups.reduce(0) { $0 + $1.commandCount }
        if model.versionCheckFailed {
            return "\(groups.count) 个包 · 版本检查失败，点「可升级」重试"
        }
        if !model.versionsChecked {
            return "\(groups.count) 个包 · 正在检查版本…"
        }
        // the subtitle describes the rows that are on screen, so the
        // upgradable count has to come from the same set as the package
        // count — the overview tiles count from the wider base set
        let upgradable = groups.filter { $0.upgradable }.count
        let footprint = groups.reduce(0) { $0 + $1.size }
        return "\(groups.count) 个包 · \(commands) 个命令 · \(upgradable) 个可升级 · 共 \(byteText(footprint))"
    }
}

/// Active filter chips above the table for instant visibility & one-click reset.
struct ActiveFilterBar: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 7) {
                Image(systemName: "line.3.horizontal.decrease.circle")
                    .font(.system(size: 11.5))
                    .foregroundStyle(.secondary)

                if model.tableMode != .all {
                    let info: (String, Color) = {
                        switch model.tableMode {
                        case .outdated: return ("仅看可升级", .green)
                        case .shadowed: return ("仅看同名遮挡", .orange)
                        case .offPath: return ("仅看不在 PATH", .yellow)
                        case .all: return ("", .accentColor)
                        }
                    }()
                    FilterChip(label: info.0, tint: info.1) {
                        model.tableMode = .all
                    }
                }

                if let mgr = model.managerFilter {
                    FilterChip(label: "来源: " + ManagerStyle.label(mgr),
                               tint: ManagerStyle.color(mgr)) {
                        model.managerFilter = nil
                    }
                }

                if let grp = model.groupFilter {
                    FilterChip(label: "分组: " + grp, tint: .accentColor) {
                        model.groupFilter = nil
                    }
                }

                if model.hideSystem {
                    FilterChip(label: "已隐藏系统命令", tint: .secondary) {
                        model.hideSystem = false
                    }
                }

                if !model.query.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    FilterChip(label: "搜索: \"\(model.query)\"", tint: .accentColor) {
                        model.query = ""
                    }
                }

                Spacer(minLength: 8)

                Button("清除全部") {
                    model.clearFilters()
                }
                .font(.system(size: 11, weight: .medium))
                .buttonStyle(.plain)
                .foregroundStyle(.secondary)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 6)
        }
        .background(.bar.opacity(0.6))
    }
}

struct FilterChip: View {
    let label: String
    let tint: Color
    let onRemove: () -> Void

    var body: some View {
        HStack(spacing: 5) {
            Text(label)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(tint == .secondary ? Color.primary : tint)
            Button(action: onRemove) {
                Image(systemName: "xmark")
                    .font(.system(size: 8.5, weight: .bold))
                    .foregroundStyle(.secondary)
            }
            .buttonStyle(.plain)
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 3)
        .background(tint.opacity(0.14), in: Capsule())
        .overlay(Capsule().strokeBorder(tint.opacity(0.32), lineWidth: 0.7))
    }
}

// MARK: - Launchpad Card Grid

struct CLIGridView: View {
    @EnvironmentObject private var model: AppModel

    private let columns = [
        GridItem(.adaptive(minimum: 220, maximum: 290), spacing: 14)
    ]

    var body: some View {
        let currentSelectedID = model.selectedGroup?.id
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                LaunchpadHeroStrip()

                LazyVGrid(columns: columns, spacing: 14) {
                    ForEach(model.filteredGroups) { group in
                        CLIToolCard(
                            group: group,
                            selected: currentSelectedID == group.id
                        )
                    }
                }
            }
            .padding(18)
        }
    }
}

/// A friendly App Store / Launchpad-style status banner at the top of Card View.
struct LaunchpadHeroStrip: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        let upgradable = model.upgradableGroups
        let counts = model.overviewCounts

        HStack(spacing: 14) {
            if !model.versionsChecked && !model.versionCheckFailed {
                ZStack {
                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                        .fill(Color.accentColor.opacity(0.14))
                        .frame(width: 38, height: 38)
                    ProgressView()
                        .controlSize(.small)
                }
                VStack(alignment: .leading, spacing: 2) {
                    Text("正在为你检查工具更新…")
                        .font(.system(size: 13.5, weight: .semibold))
                    Text("已扫描到 \(counts.total) 个命令行工具，稍等片刻即可查看哪些有新版本。")
                        .font(.system(size: 11.5))
                        .foregroundStyle(.secondary)
                }
                Spacer(minLength: 0)
            } else if model.versionCheckFailed && upgradable.isEmpty {
                ZStack {
                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                        .fill(Color.orange.opacity(0.16))
                        .frame(width: 38, height: 38)
                    Image(systemName: "wifi.exclamationmark")
                        .font(.system(size: 17, weight: .semibold))
                        .foregroundStyle(.orange)
                }
                VStack(alignment: .leading, spacing: 2) {
                    Text("版本检查未能完成")
                        .font(.system(size: 13.5, weight: .semibold))
                    Text("网络波动或源站限流导致无法获取最新版本号，恢复后点击右侧重新检查。")
                        .font(.system(size: 11.5))
                        .foregroundStyle(.secondary)
                }
                Spacer(minLength: 8)
                Button {
                    Task { await model.checkUpdates() }
                } label: {
                    Label("重新检查", systemImage: "arrow.clockwise")
                        .font(.system(size: 12, weight: .semibold))
                }
                .buttonStyle(.borderedProminent)
                .tint(.orange)
                .controlSize(.regular)
            } else if !upgradable.isEmpty {
                ZStack {
                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                        .fill(Color.green.gradient)
                        .frame(width: 38, height: 38)
                    Image(systemName: "arrow.up.circle.fill")
                        .font(.system(size: 18, weight: .semibold))
                        .foregroundStyle(.white)
                }
                VStack(alignment: .leading, spacing: 2) {
                    Text("有 \(upgradable.count) 个工具可以升级")
                        .font(.system(size: 14, weight: .semibold))
                    Text("点击右侧按钮可一键依次升级全部工具，就像 Mac App Store 一样省心。")
                        .font(.system(size: 11.5))
                        .foregroundStyle(.secondary)
                }
                Spacer(minLength: 8)
                HStack(spacing: 8) {
                    if model.tableMode != .outdated {
                        Button("只看可升级") {
                            model.tableMode = .outdated
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.regular)
                    }
                    Button {
                        model.confirmUpdateAll = true
                    } label: {
                        Label("一键全部升级 (\(upgradable.count))", systemImage: "arrow.up.circle.fill")
                            .font(.system(size: 12, weight: .semibold))
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(.green)
                    .controlSize(.regular)
                }
            } else {
                ZStack {
                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                        .fill(Color.green.opacity(0.16))
                        .frame(width: 38, height: 38)
                    Image(systemName: "checkmark.seal.fill")
                        .font(.system(size: 18, weight: .semibold))
                        .foregroundStyle(.green)
                }
                VStack(alignment: .leading, spacing: 2) {
                    Text("当前 \(counts.total) 个工具全部都是最新版本")
                        .font(.system(size: 13.5, weight: .semibold))
                    Text(counts.offPath > 0
                         ? "另外有 \(counts.offPath) 个已安装的工具尚未启用，可点击右侧查看并一键启用。"
                         : "所有工具状态良好，随时可以点击任意卡片查看用法或技术详情。")
                        .font(.system(size: 11.5))
                        .foregroundStyle(.secondary)
                }
                Spacer(minLength: 8)
                if counts.offPath > 0 && model.tableMode != .offPath {
                    Button {
                        model.tableMode = .offPath
                    } label: {
                        Label("查看未启用 (\(counts.offPath))", systemImage: "exclamationmark.triangle")
                            .font(.system(size: 11.5, weight: .medium))
                    }
                    .buttonStyle(.bordered)
                    .tint(.orange)
                    .controlSize(.regular)
                }
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .background(
            RoundedRectangle(cornerRadius: 13, style: .continuous)
                .fill(upgradable.isEmpty ? Color.primary.opacity(0.035) : Color.green.opacity(0.08))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 13, style: .continuous)
                .strokeBorder(
                    upgradable.isEmpty ? Color.primary.opacity(0.07) : Color.green.opacity(0.28),
                    lineWidth: 0.9
                )
        )
    }
}

/// A Launchpad / App Store-inspired card for a single CLI package.
struct CLIToolCard: View {
    let group: PackageGroup
    let selected: Bool
    @EnvironmentObject private var model: AppModel
    @State private var hovering = false

    private var iconVisual: (symbol: String, tint: Color) {
        ToolIconStyle.visual(for: group)
    }

    private var friendlyDescription: String {
        if let desc = group.description, !desc.isEmpty {
            return desc
        }
        if group.commandCount > 1 {
            return "\(ManagerStyle.label(group.manager)) 工具包，内置 \(group.commandCount) 个命令"
        }
        return "\(ManagerStyle.label(group.manager)) 命令行工具"
    }

    var body: some View {
        let visual = iconVisual
        let favorite = model.isFavorite(group)

        VStack(alignment: .leading, spacing: 11) {
            // Header: Launchpad Squircle Icon + Name + Manager Tag + Star
            HStack(alignment: .top, spacing: 11) {
                ZStack {
                    RoundedRectangle(cornerRadius: 11, style: .continuous)
                        .fill(visual.tint.gradient)
                        .frame(width: 42, height: 42)
                        .shadow(color: visual.tint.opacity(0.28), radius: 5, y: 2)
                    Image(systemName: visual.symbol)
                        .font(.system(size: 18, weight: .semibold))
                        .foregroundStyle(.white)
                }

                VStack(alignment: .leading, spacing: 3) {
                    Text(group.name)
                        .font(.system(size: 13.5, weight: .semibold, design: .monospaced))
                        .foregroundStyle(.primary)
                        .lineLimit(1)
                        .truncationMode(.middle)

                    HStack(spacing: 5) {
                        Text(ManagerStyle.label(group.manager))
                            .font(.system(size: 10, weight: .medium))
                            .foregroundStyle(ManagerStyle.color(group.manager))
                            .padding(.horizontal, 6)
                            .padding(.vertical, 1.5)
                            .background(ManagerStyle.color(group.manager).opacity(0.12), in: Capsule())

                        if group.commandCount > 1 {
                            Text("\(group.commandCount) 命令")
                                .font(.system(size: 9.5, weight: .medium))
                                .foregroundStyle(.secondary)
                                .padding(.horizontal, 5)
                                .padding(.vertical, 1.5)
                                .background(.quaternary.opacity(0.65), in: Capsule())
                        }
                    }
                }

                Spacer(minLength: 0)

                Button {
                    Task { await model.toggleFavorite(group) }
                } label: {
                    Image(systemName: favorite ? "star.fill" : "star")
                        .font(.system(size: 12))
                        .foregroundStyle(favorite ? Color.yellow : Color.secondary)
                        .opacity(favorite || hovering ? 1 : 0.25)
                }
                .buttonStyle(.plain)
                .help(favorite ? "取消收藏" : "收藏")
            }

            // Plain-language description
            Text(friendlyDescription)
                .font(.system(size: 11.5))
                .foregroundStyle(.secondary)
                .lineLimit(2)
                .frame(maxWidth: .infinity, minHeight: 30, alignment: .topLeading)

            Divider().opacity(0.5)

            // Footer: Version / Status + One-click Action Button
            HStack(spacing: 6) {
                if group.broken {
                    StatusPill(label: "链接损坏", tint: .purple)
                } else if group.offPath {
                    StatusPill(label: "未启用", tint: .orange)
                } else if group.upgradable {
                    HStack(spacing: 3) {
                        Text(group.version ?? "旧版")
                            .font(.system(size: 10.5, design: .monospaced))
                            .foregroundStyle(.secondary)
                        Image(systemName: "arrow.right")
                            .font(.system(size: 8, weight: .bold))
                            .foregroundStyle(.green)
                        Text(latestDisplay(group))
                            .font(.system(size: 10.5, weight: .semibold, design: .monospaced))
                            .foregroundStyle(.green)
                    }
                    .lineLimit(1)
                } else {
                    HStack(spacing: 5) {
                        Text(group.version ?? "版本未知")
                            .font(.system(size: 10.5, design: .monospaced))
                            .foregroundStyle(.secondary)
                        if group.shadowed {
                            StatusPill(label: "冲突", tint: .orange)
                        }
                    }
                    .lineLimit(1)
                }

                Spacer(minLength: 4)

                if group.broken {
                    Button {
                        Task { await model.removeBroken(group) }
                    } label: {
                        Text("清理")
                            .font(.system(size: 11, weight: .semibold))
                    }
                    .buttonStyle(.bordered)
                    .tint(.purple)
                    .controlSize(.small)
                } else if group.offPath {
                    Button {
                        Task { await model.linkOnPath(group) }
                    } label: {
                        Text("一键启用")
                            .font(.system(size: 11, weight: .semibold))
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(.orange)
                    .controlSize(.small)
                } else if group.upgradable {
                    Button {
                        Task { await model.update(group) }
                    } label: {
                        Text("升级")
                            .font(.system(size: 11, weight: .semibold))
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(.green)
                    .controlSize(.small)
                } else if group.usedCount > 0 {
                    HStack(spacing: 2.5) {
                        Image(systemName: "flame.fill")
                            .font(.system(size: 8.5))
                            .foregroundStyle(.orange)
                        Text("\(group.usedCount)")
                            .font(.system(size: 10.5, weight: .medium).monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                    .help("在终端历史中使用过 \(group.usedCount) 次")
                }
            }
        }
        .padding(13)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(
                    selected
                        ? Color.accentColor.opacity(0.11)
                        : (hovering ? Color.primary.opacity(0.065) : Color.primary.opacity(0.035))
                )
        )
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .strokeBorder(
                    selected
                        ? Color.accentColor.opacity(0.75)
                        : (group.upgradable ? Color.green.opacity(hovering ? 0.55 : 0.30) : Color.primary.opacity(hovering ? 0.16 : 0.08)),
                    lineWidth: selected ? 1.5 : 0.9
                )
        )
        .shadow(color: .black.opacity(hovering ? 0.14 : 0.05), radius: hovering ? 10 : 4, y: hovering ? 4 : 2)
        .scaleEffect(hovering ? 1.01 : 1.0)
        .animation(.easeOut(duration: 0.14), value: hovering)
        .animation(.easeOut(duration: 0.14), value: selected)
        .contentShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
        .onHover { hovering = $0 }
        .onTapGesture {
            model.selectedID = group.id
            if !model.showInspector {
                model.showInspector = true
            }
        }
        .contextMenu {
            if group.upgradable && !group.broken {
                Button("升级到 \(latestDisplay(group))") { Task { await model.update(group) } }
            }
            if group.offPath && !group.broken {
                Button("一键启用（建快捷方式）") { Task { await model.linkOnPath(group) } }
            }
            if group.broken {
                Button("删除失效链接") { Task { await model.removeBroken(group) } }
            }
            Button("探测版本") { Task { await model.detectVersion(group) } }
            Button("复制路径") { model.copyPath(group) }
            Button("在访达中显示") { model.reveal(group) }
            if model.canUninstall(group) {
                Divider()
                Button("卸载…", role: .destructive) { model.confirmUninstall = group }
            }
        }
    }
}

/// Star a package to keep it in the "收藏" bucket.
struct StarButton: View {
    let group: PackageGroup
    @ObservedObject var model: AppModel
    @State private var hovering = false

    var body: some View {
        let favorite = model.isFavorite(group)
        Button {
            Task { await model.toggleFavorite(group) }
        } label: {
            Image(systemName: favorite ? "star.fill" : "star")
                .font(.system(size: 10))
                .foregroundStyle(favorite ? Color.yellow : Color.secondary)
                .opacity(favorite || hovering ? 1 : 0.3)
                .frame(width: 14, height: 14)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .help(favorite ? "取消收藏 \(group.name)" : "收藏 \(group.name)")
    }
}

struct CLITable: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        Table(model.tableRows, selection: $model.selectedID, sortOrder: $model.sortOrder) {
            TableColumn("包 / 命令", value: \.sortName) { row in
                if let command = row.command {
                    HStack(spacing: 6) {
                        Image(systemName: "arrow.turn.down.right")
                            .font(.system(size: 9, weight: .medium))
                            .foregroundStyle(.tertiary)
                        Text(command.name)
                            .font(.system(size: 11.5, design: .monospaced))
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                            .help("排序按整个包计算，这一行是包提供的命令")
                        if command.shadowed {
                            StatusPill(label: "遮挡", tint: .red)
                        }
                        if command.offPath {
                            StatusPill(label: "不在 PATH", tint: .orange)
                        }
                        if command.broken {
                            StatusPill(label: "损坏", tint: .purple)
                        }
                    }
                    .padding(.leading, 18)
                } else {
                    HStack(spacing: 7) {
                        StarButton(group: row.group, model: model)
                        Image(systemName: ManagerStyle.symbol(row.group.manager))
                            .font(.system(size: 10.5, weight: .semibold))
                            .foregroundStyle(ManagerStyle.color(row.group.manager))
                            .frame(width: 18, height: 18)
                            .background(
                                ManagerStyle.color(row.group.manager).opacity(0.14),
                                in: RoundedRectangle(cornerRadius: 5, style: .continuous)
                            )
                        Text(row.group.name)
                            .font(.system(size: 12.5, weight: .medium, design: .monospaced))
                            .lineLimit(1)
                            .truncationMode(.middle)
                        if row.group.broken {
                            StatusPill(label: "损坏", tint: .purple)
                                .help("这个包提供的命令都是失效的链接，无法运行")
                        } else if row.group.offPath {
                            StatusPill(label: "不在 PATH", tint: .orange)
                                .help("已安装但不在 PATH 中，可在右侧一键「让它可用」")
                        }
                        if row.group.commandCount > 1 {
                            Button {
                                withAnimation(.easeOut(duration: 0.14)) {
                                    model.toggleExpanded(row.group.id)
                                }
                            } label: {
                                HStack(spacing: 3) {
                                    Image(systemName: model.expanded.contains(row.group.id)
                                          ? "chevron.down" : "chevron.right")
                                        .font(.system(size: 8, weight: .bold))
                                    Text("\(row.group.commandCount)")
                                        .font(.system(size: 9.5, weight: .medium).monospacedDigit())
                                }
                                .foregroundStyle(.secondary)
                                .padding(.horizontal, 6).padding(.vertical, 1.5)
                                .background(.quaternary.opacity(0.75), in: Capsule())
                            }
                            .buttonStyle(.plain)
                            .help("展开查看这个包提供的 \(row.group.commandCount) 个命令")
                        }
                    }
                }
            }
            .width(min: 180, ideal: 245)

            TableColumn("说明", value: \.sortDescription) { row in
                let desc = row.command?.description ?? row.group.description ?? ""
                Text(desc)
                    .font(.system(size: 11.5))
                    .foregroundStyle(row.isChild ? .tertiary : .secondary)
                    .lineLimit(1)
                    .truncationMode(.tail)
                    .help(desc)
            }
            .width(min: 140, ideal: 240)

            TableColumn("当前版本", value: \.sortVersion) { row in
                if row.isChild {
                    Text(row.command?.version ?? "—")
                        .font(.system(size: 11, design: .monospaced))
                        .foregroundStyle(.tertiary)
                } else {
                    Text(row.versionText)
                        .font(.system(size: 11.5, design: .monospaced))
                        .foregroundStyle(row.group.version == nil ? .tertiary : .primary)
                }
            }
            .width(min: 82, ideal: 112)

            TableColumn("可升级至", value: \.sortLatest) { row in
                if row.isChild {
                    Text("—")
                        .font(.system(size: 11, design: .monospaced))
                        .foregroundStyle(.quaternary)
                } else if row.group.upgradable {
                    HStack(spacing: 3.5) {
                        Image(systemName: "arrow.up")
                            .font(.system(size: 8.5, weight: .bold))
                        Text(row.latestText)
                            .font(.system(size: 11, weight: .semibold, design: .monospaced))
                    }
                    .foregroundStyle(.green)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 2)
                    .background(Color.green.opacity(0.14), in: Capsule())
                    .overlay(Capsule().strokeBorder(Color.green.opacity(0.32), lineWidth: 0.7))
                } else {
                    Text(row.latestText)
                        .font(.system(size: 11.5, design: .monospaced))
                        .foregroundStyle(.secondary.opacity(0.55))
                }
            }
            .width(min: 88, ideal: 118)

            TableColumn("占用空间", value: \.sortSize) { row in
                Text(byteText(row.sizeBytes))
                    .font(.system(size: 11.5, design: .monospaced))
                    .foregroundStyle(row.sizeBytes > 0 ? (row.isChild ? .secondary : .primary) : .tertiary)
                    .frame(maxWidth: .infinity, alignment: .trailing)
                    .help(row.command == nil
                          ? "这个包提供的命令文件合计占用 " + byteText(row.sizeBytes)
                          : "该命令文件占用 " + byteText(row.sizeBytes) + "（排序仍按整包算）")
            }
            .width(min: 72, ideal: 92)

            TableColumn("用过", value: \.sortUsage) { row in
                let count = row.command?.usage ?? row.usageCount
                if count > 0 {
                    HStack(spacing: 3) {
                        Image(systemName: "flame.fill")
                            .font(.system(size: 8.5))
                            .foregroundStyle(.orange)
                        Text("\(count)")
                            .font(.system(size: 11, weight: .medium).monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                } else {
                    Text("—")
                        .font(.system(size: 11, design: .monospaced))
                        .foregroundStyle(.tertiary)
                }
            }
            .width(min: 50, ideal: 62)

            TableColumn("来源", value: \.sortManager) { row in
                if row.isChild {
                    Text("—")
                        .font(.system(size: 11))
                        .foregroundStyle(.quaternary)
                } else {
                    let tint = ManagerStyle.color(row.group.manager)
                    Text(row.managerText)
                        .font(.system(size: 10.5, weight: .medium))
                        .foregroundStyle(tint)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 2)
                        .background(tint.opacity(0.12), in: Capsule())
                        .lineLimit(1)
                }
            }
            .width(min: 76, ideal: 96)

            TableColumn("路径", value: \.sortPath) { row in
                Text(row.pathText)
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .truncationMode(.middle)
            }
            .width(min: 130, ideal: 240)
        }
        .tableStyle(.inset(alternatesRowBackgrounds: true))
        .contextMenu(forSelectionType: String.self) { ids in
            // a child row carries "<group id>\u{1}<command path>" — the menu
            // acts on the package, so the group part is what counts
            let groupId = ids.first?.split(separator: "\u{1}", maxSplits: 1,
                                           omittingEmptySubsequences: false).first
                .map(String.init) ?? ids.first
            if let id = groupId, let group = model.groups.first(where: { $0.id == id }) {
                if group.upgradable && !group.broken {
                    Button("升级整个包") { Task { await model.update(group) } }
                }
                if group.offPath && !group.broken {
                    Button("让它可用（建快捷方式）") { Task { await model.linkOnPath(group) } }
                }
                if group.broken {
                    Button("删除失效链接") { Task { await model.removeBroken(group) } }
                }
                Button("探测版本") { Task { await model.detectVersion(group) } }
                Button("复制路径") { model.copyPath(group) }
                Button("在访达中显示") { model.reveal(group) }
                if model.canUninstall(group) {
                    Divider()
                    Button("卸载…", role: .destructive) { model.confirmUninstall = group }
                }
            }
        }
    }
}

struct StatusPill: View {
    let label: String
    let tint: Color

    var body: some View {
        Text(label)
            .font(.system(size: 9, weight: .semibold))
            .padding(.horizontal, 5)
            .padding(.vertical, 1.5)
            .background(tint.opacity(0.16), in: Capsule())
            .overlay(Capsule().strokeBorder(tint.opacity(0.3), lineWidth: 0.5))
            .foregroundStyle(tint)
            .fixedSize()
    }
}

// MARK: - Job bar

struct JobBar: View {
    @EnvironmentObject private var model: AppModel
    @State private var expanded = false

    private var isActive: Bool {
        guard let status = model.job?.status else { return false }
        return status == "running" || status == "pending"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 10) {
                if isActive {
                    ProgressView()
                        .controlSize(.small)
                        .scaleEffect(0.75)
                } else if model.job?.status == "failed" {
                    Image(systemName: "xmark.octagon.fill")
                        .font(.system(size: 13))
                        .foregroundStyle(.red)
                } else {
                    Image(systemName: "checkmark.circle.fill")
                        .font(.system(size: 13))
                        .foregroundStyle(.green)
                }
                Text(model.job?.title ?? "")
                    .font(.system(size: 12, weight: .semibold))
                if let lastLine = (model.job?.log ?? []).last, !expanded {
                    Text(lastLine)
                        .font(.system(size: 10.5, design: .monospaced))
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.tail)
                }
                Spacer(minLength: 8)
                if let job = model.job, job.progressTotal > 0 {
                    Text("\(job.progress) / \(job.progressTotal)")
                        .font(.system(size: 11, weight: .medium).monospacedDigit())
                        .foregroundStyle(.secondary)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 2)
                        .background(.quaternary.opacity(0.6), in: Capsule())
                }
                if expanded, let lines = model.job?.log, !lines.isEmpty {
                    Button {
                        model.copyString(lines.joined(separator: "\n"), message: "日志已复制")
                    } label: {
                        Label("复制日志", systemImage: "doc.on.doc")
                            .font(.system(size: 10.5))
                    }
                    .buttonStyle(.borderless)
                    .foregroundStyle(.secondary)
                }
                Button {
                    withAnimation(.easeInOut(duration: 0.18)) { expanded.toggle() }
                } label: {
                    Image(systemName: expanded ? "chevron.up" : "chevron.down")
                        .font(.system(size: 10, weight: .bold))
                        .frame(width: 22, height: 22)
                        .background(.quaternary.opacity(0.4), in: Circle())
                }
                .buttonStyle(.plain)
                .foregroundStyle(.secondary)
                .help(expanded ? "收起日志" : "展开日志")

                if !isActive {
                    Button {
                        withAnimation(.easeOut(duration: 0.16)) { model.dismissJob() }
                    } label: {
                        Image(systemName: "xmark")
                            .font(.system(size: 9.5, weight: .bold))
                            .frame(width: 22, height: 22)
                            .background(.quaternary.opacity(0.4), in: Circle())
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(.secondary)
                    .help("关闭任务栏")
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 8)

            if let job = model.job, job.progressTotal > 0 {
                ProgressView(value: Double(job.progress), total: Double(job.progressTotal))
                    .progressViewStyle(.linear)
                    .tint(job.status == "failed" ? .red : .accentColor)
                    .padding(.horizontal, 14)
                    .padding(.bottom, 8)
            }

            if expanded {
                ScrollViewReader { proxy in
                    ScrollView {
                        let logText = (model.job?.log ?? model.backendLog).joined(separator: "\n")
                        VStack(alignment: .leading, spacing: 0) {
                            Text(logText.isEmpty ? "（暂无日志输出）" : logText)
                                .font(.system(size: 10.5, design: .monospaced))
                                .foregroundStyle(.secondary)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .textSelection(.enabled)
                            Color.clear.frame(height: 1).id("log-bottom")
                        }
                        .padding(.horizontal, 14)
                        .padding(.vertical, 8)
                    }
                    .onChange(of: model.job?.log?.count ?? 0) { _, _ in
                        proxy.scrollTo("log-bottom", anchor: .bottom)
                    }
                }
                .frame(maxHeight: 200)
                .background(.quaternary.opacity(0.45))
                .overlay(alignment: .top) { Divider() }
            }
        }
        .background(.bar)
    }
}

// MARK: - Inspector

struct InspectorView: View {
    @EnvironmentObject private var model: AppModel
    @AppStorage("inspectorShowTechDetails") private var showTechDetails = false

    var body: some View {
        Group {
            if let group = model.selectedGroup {
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        header(group)
                        if let callout = statusCallout(group) {
                            callout
                        }
                        actions(group)
                        if !group.broken {
                            quickUsageCard(group)
                        }

                        DisclosureGroup(isExpanded: $showTechDetails) {
                            VStack(alignment: .leading, spacing: 12) {
                                metadata(group)
                                commandList(group)
                            }
                            .padding(.top, 8)
                        } label: {
                            HStack(spacing: 6) {
                                Image(systemName: "wrench.and.screwdriver")
                                    .font(.system(size: 10.5))
                                Text("开发者技术细节")
                                    .font(.system(size: 11.5, weight: .semibold))
                                Spacer()
                                Text(byteText(group.size))
                                    .font(.system(size: 10.5, design: .monospaced))
                                    .foregroundStyle(.tertiary)
                            }
                            .foregroundStyle(.secondary)
                        }
                        .padding(11)
                        .background(.quaternary.opacity(0.20),
                                    in: RoundedRectangle(cornerRadius: 11, style: .continuous))
                        .overlay(
                            RoundedRectangle(cornerRadius: 11, style: .continuous)
                                .strokeBorder(.primary.opacity(0.06), lineWidth: 0.8)
                        )
                    }
                    .padding(16)
                }
            } else {
                ContentUnavailableView("选择一个工具", systemImage: "shippingbox",
                                       description: Text("点击任意卡片或列表行即可查看用法与详情。"))
            }
        }
        .frame(minWidth: 270)
    }

    private func quickUsageCard(_ group: PackageGroup) -> some View {
        let primaryCmd = group.commands.first(where: { $0.effective })?.name
            ?? group.commands.first?.name
            ?? group.name
        let helpCmd = "\(primaryCmd) --help"
        return VStack(alignment: .leading, spacing: 7) {
            HStack(spacing: 5) {
                Image(systemName: "terminal")
                    .font(.system(size: 10.5, weight: .semibold))
                    .foregroundStyle(.secondary)
                Text("在终端怎么用")
                    .font(.system(size: 10.5, weight: .semibold))
                    .foregroundStyle(.secondary)
                Spacer()
                Button {
                    model.copyString(helpCmd, message: "已复制「\(helpCmd)」")
                } label: {
                    Label("复制", systemImage: "doc.on.doc")
                        .font(.system(size: 10.5))
                }
                .buttonStyle(.borderless)
                .foregroundStyle(.secondary)
            }
            Text(helpCmd)
                .font(.system(size: 12, weight: .medium, design: .monospaced))
                .foregroundStyle(.primary)
                .padding(.horizontal, 10)
                .padding(.vertical, 7)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(.quaternary.opacity(0.45),
                            in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                .textSelection(.enabled)
            Text(group.offPath
                 ? "提示：该工具目前尚未启用，请先点上方「让它可用」，再打开「终端」粘贴上面的命令。"
                 : "打开「终端」粘贴上面的命令，就能看到这个工具的全部使用说明。")
                .font(.system(size: 10.5))
                .foregroundStyle(.secondary)
        }
        .padding(11)
        .background(.quaternary.opacity(0.22), in: RoundedRectangle(cornerRadius: 11, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 11, style: .continuous)
                .strokeBorder(.primary.opacity(0.06), lineWidth: 0.8)
        )
    }

    private func header(_ group: PackageGroup) -> some View {
        let visual = ToolIconStyle.visual(for: group)
        return VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .top, spacing: 11) {
                Image(systemName: visual.symbol)
                    .font(.system(size: 17, weight: .semibold))
                    .foregroundStyle(.white)
                    .frame(width: 40, height: 40)
                    .background(visual.tint.gradient,
                                in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                    .shadow(color: visual.tint.opacity(0.28), radius: 6, y: 3)

                VStack(alignment: .leading, spacing: 3) {
                    HStack(alignment: .center, spacing: 6) {
                        Text(group.name)
                            .font(.system(size: 15.5, weight: .bold, design: .monospaced))
                            .lineLimit(2)
                            .textSelection(.enabled)
                        Spacer(minLength: 4)
                        Button {
                            Task { await model.toggleFavorite(group) }
                        } label: {
                            Image(systemName: model.isFavorite(group) ? "star.fill" : "star")
                                .font(.system(size: 13))
                                .foregroundStyle(model.isFavorite(group) ? Color.yellow : Color.secondary)
                        }
                        .buttonStyle(.plain)
                        .help(model.isFavorite(group) ? "取消收藏" : "收藏")
                    }

                    Text(ManagerStyle.label(group.manager)
                         + (group.package != nil && group.package != group.name
                            ? " · " + group.package! : ""))
                        .font(.system(size: 11, weight: .medium))
                        .foregroundStyle(.secondary)
                }
            }

            // Inline version pill strip
            HStack(spacing: 6) {
                Text(group.version ?? "版本未知")
                    .font(.system(size: 11, weight: .medium, design: .monospaced))
                    .foregroundStyle(group.version == nil ? .secondary : .primary)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(.quaternary.opacity(0.7), in: Capsule())

                if group.upgradable {
                    Image(systemName: "arrow.right")
                        .font(.system(size: 9, weight: .bold))
                        .foregroundStyle(.secondary)
                    HStack(spacing: 3) {
                        Image(systemName: "arrow.up")
                            .font(.system(size: 8.5, weight: .bold))
                        Text(latestDisplay(group))
                            .font(.system(size: 11, weight: .semibold, design: .monospaced))
                    }
                    .foregroundStyle(.green)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(Color.green.opacity(0.15), in: Capsule())
                    .overlay(Capsule().strokeBorder(Color.green.opacity(0.35), lineWidth: 0.7))
                }
                Spacer(minLength: 0)
            }

            if let description = group.description, !description.isEmpty {
                Text(description)
                    .font(.system(size: 12))
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
        }
        .padding(13)
        .background(.quaternary.opacity(0.28), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(.primary.opacity(0.06), lineWidth: 0.8)
        )
    }

    private func statusCallout(_ group: PackageGroup) -> AnyView? {
        if group.broken {
            return AnyView(
                StatusCalloutCard(
                    icon: "link.badge.plus",
                    tint: .purple,
                    title: "命令链接已失效",
                    detail: "这个包提供的命令指向已不存在的文件，无法运行。",
                    buttonTitle: "删除失效链接"
                ) {
                    Task { await model.removeBroken(group) }
                }
            )
        }
        if group.offPath {
            return AnyView(
                StatusCalloutCard(
                    icon: "exclamationmark.triangle.fill",
                    tint: .orange,
                    title: "不在 PATH 中",
                    detail: "已安装但终端直接敲名字调不出来，可一键在 ~/.local/bin 建快捷方式。",
                    buttonTitle: "让它可用"
                ) {
                    Task { await model.linkOnPath(group) }
                }
            )
        }
        if !group.present {
            return AnyView(
                StatusCalloutCard(
                    icon: "questionmark.circle.fill",
                    tint: .orange,
                    title: "幽灵包",
                    detail: "对应包管理器已不再记录此包，可能是残留文件。",
                    buttonTitle: nil,
                    action: {}
                )
            )
        }
        if group.shadowed {
            return AnyView(
                StatusCalloutCard(
                    icon: "square.on.square.fill",
                    tint: .orange,
                    title: "存在同名遮挡",
                    detail: "PATH 中更靠前的目录存在同名命令，展开下方列表查看具体路径。",
                    buttonTitle: nil,
                    action: {}
                )
            )
        }
        return nil
    }

    private func actions(_ group: PackageGroup) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            if group.upgradable {
                Button {
                    Task { await model.update(group) }
                } label: {
                    Label("升级整包至 \(latestDisplay(group))", systemImage: "arrow.up.circle.fill")
                        .font(.system(size: 12, weight: .semibold))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 2)
                }
                .buttonStyle(.borderedProminent)
                .tint(.green)
                .controlSize(.regular)
                .disabled(group.broken)
                .help(group.broken
                      ? "这个包的命令都是失效的链接，先卸载再重装"
                      : "升级这个包提供的所有命令")
            }

            HStack(spacing: 8) {
                Button {
                    model.copyPath(group)
                } label: {
                    Label("复制路径", systemImage: "doc.on.doc")
                        .frame(maxWidth: .infinity)
                }
                Button {
                    model.reveal(group)
                } label: {
                    Label("在访达中显示", systemImage: "folder")
                        .frame(maxWidth: .infinity)
                }
            }
            .buttonStyle(.bordered)
            .controlSize(.small)

            HStack(spacing: 8) {
                Button {
                    Task { await model.detectVersion(group) }
                } label: {
                    Label("探测版本", systemImage: "magnifyingglass")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
                .controlSize(.small)

                if model.canUninstall(group) {
                    Button(role: .destructive) {
                        model.confirmUninstall = group
                    } label: {
                        Label("卸载", systemImage: "trash")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.bordered)
                    .tint(.red)
                    .controlSize(.small)
                }
            }
        }
    }

    private func metadata(_ group: PackageGroup) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("详情")
                .font(.system(size: 10.5, weight: .semibold))
                .foregroundStyle(.secondary)
                .padding(.leading, 2)

            VStack(alignment: .leading, spacing: 0) {
                MetaRow(label: "当前版本", value: group.version ?? "未知", mono: true)
                Divider().padding(.leading, 10)
                MetaRow(label: "最新版本", value: group.latest == nil ? "未检查" : latestDisplay(group), mono: true)
                Divider().padding(.leading, 10)
                MetaRow(label: "安装来源", value: ManagerStyle.label(group.manager))
                Divider().padding(.leading, 10)
                MetaRow(label: "提供命令", value: "\(group.commandCount) 个（\(group.effectiveCount) 个在 PATH 可用）")
                Divider().padding(.leading, 10)
                MetaRow(label: "占用空间", value: byteText(group.size), mono: true)
                Divider().padding(.leading, 10)
                MetaRow(label: "使用次数", value: group.usedCount > 0
                        ? "\(group.usedCount) 次（shell 历史）" : "暂无记录")
                Divider().padding(.leading, 10)
                MetaRow(label: "运行状态", value: statusText(group))
            }
            .padding(.vertical, 2)
            .background(.quaternary.opacity(0.25), in: RoundedRectangle(cornerRadius: 11, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 11, style: .continuous)
                    .strokeBorder(.primary.opacity(0.06), lineWidth: 0.8)
            )
        }
    }

    /// A short sentence about what state this package is in.
    private func statusText(_ group: PackageGroup) -> String {
        if group.broken { return "命令链接失效" }
        if !group.present { return "幽灵包（包管理器已不认识）" }
        if group.linked { return "已建快捷方式，可直接调用" }
        if group.shadowed { return "被同名命令遮挡" }
        if group.offPath { return "不在 PATH" }
        return "生效中"
    }

    private func commandList(_ group: PackageGroup) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("包内命令（\(group.commandCount)）")
                .font(.system(size: 10.5, weight: .semibold))
                .foregroundStyle(.secondary)
                .padding(.leading, 2)

            VStack(alignment: .leading, spacing: 0) {
                ForEach(Array(group.commands.enumerated()), id: \.element.id) { index, command in
                    if index > 0 {
                        Divider().padding(.leading, 10)
                    }
                    InspectorCommandRow(command: command, model: model)
                }
            }
            .background(.quaternary.opacity(0.25),
                        in: RoundedRectangle(cornerRadius: 11, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 11, style: .continuous)
                    .strokeBorder(.primary.opacity(0.06), lineWidth: 0.8)
            )
        }
    }
}

struct StatusCalloutCard: View {
    let icon: String
    let tint: Color
    let title: String
    let detail: String
    let buttonTitle: String?
    let action: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 7) {
                Image(systemName: icon)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(tint)
                Text(title)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(.primary)
            }
            Text(detail)
                .font(.system(size: 11))
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            if let buttonTitle {
                Button(buttonTitle, action: action)
                    .buttonStyle(.borderedProminent)
                    .tint(tint)
                    .controlSize(.small)
            }
        }
        .padding(11)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(tint.opacity(0.11), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .strokeBorder(tint.opacity(0.32), lineWidth: 0.8)
        )
    }
}

struct InspectorCommandRow: View {
    let command: GroupCommand
    @ObservedObject var model: AppModel
    @State private var hovering = false

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 5) {
                Text(command.name)
                    .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                    .lineLimit(1)
                if command.usage > 0 {
                    HStack(spacing: 2) {
                        Image(systemName: "flame.fill")
                            .font(.system(size: 7.5))
                        Text("\(command.usage)")
                            .font(.system(size: 9.5, weight: .medium).monospacedDigit())
                    }
                    .foregroundStyle(.orange)
                }
                Spacer(minLength: 4)
                if hovering {
                    HStack(spacing: 6) {
                        Button {
                            model.copyString(command.path, message: "路径已复制")
                        } label: {
                            Image(systemName: "doc.on.doc")
                                .font(.system(size: 10))
                                .foregroundStyle(.secondary)
                        }
                        .buttonStyle(.plain)
                        .help("复制此命令路径")

                        Button {
                            model.revealPath(command.path)
                        } label: {
                            Image(systemName: "folder")
                                .font(.system(size: 10))
                                .foregroundStyle(.secondary)
                        }
                        .buttonStyle(.plain)
                        .help("在访达中显示")
                    }
                } else {
                    if command.broken {
                        StatusPill(label: "损坏", tint: .purple)
                    } else if command.shadowed {
                        StatusPill(label: "遮挡", tint: .red)
                    } else if command.offPath {
                        StatusPill(label: "不在 PATH", tint: .orange)
                    }
                }
            }
            Text(command.path)
                .font(.system(size: 10, design: .monospaced))
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .truncationMode(.middle)
                .textSelection(.enabled)
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
        .background(hovering ? Color.primary.opacity(0.05) : Color.clear)
        .onHover { hovering = $0 }
    }
}

struct MetaRow: View {
    let label: String
    let value: String
    var mono: Bool = false
    var wrap: Bool = false

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Text(label)
                .font(.system(size: 11))
                .foregroundStyle(.secondary)
                .frame(width: 64, alignment: .leading)
            Text(value)
                .font(.system(size: 11, design: mono ? .monospaced : .default))
                .foregroundStyle(.primary)
                .textSelection(.enabled)
                .lineLimit(wrap ? 4 : 1)
                .truncationMode(.middle)
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
    }
}
