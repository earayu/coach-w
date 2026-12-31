import CoachKit
import SwiftUI
import UIKit

/// 「我的跑步主页」: turn the public page on or off, pick its short name and nickname, and copy
/// or share the link (`GET / PATCH /v1/me/profile`, spec 11.2).
struct PublicProfileSheet: View {
    let settings: AppSettings
    @Environment(\.dismiss) private var dismiss

    private enum Phase: Equatable {
        case loading
        case ready
        case failed(String)
    }

    @State private var phase: Phase = .loading
    /// What the server has.
    @State private var saved: AthleteProfile = .new
    @State private var isPublic = false
    @State private var handle = ""
    @State private var displayName = ""
    @State private var trimM = 200
    @State private var isSaving = false
    @State private var saveError: String?
    @State private var copied = false
    @State private var shareItem: ShareItem?

    static let trimOptions = [200, 500, 1000]

    var body: some View {
        NavigationStack {
            Group {
                switch phase {
                case .loading:
                    ProgressView("正在读取…")
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                case .failed(let message):
                    ContentUnavailableView {
                        Label("没能读取主页设置", systemImage: "wifi.exclamationmark")
                    } description: {
                        Text(message)
                    } actions: {
                        Button("重试") { Task { await load() } }
                            .buttonStyle(.borderedProminent)
                    }
                case .ready:
                    form
                }
            }
            .background(Theme.canvas)
            .navigationTitle("我的跑步主页")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    if isSaving {
                        ProgressView()
                    } else {
                        Button("保存") { Task { await save() } }
                            .fontWeight(.semibold)
                            .disabled(!canSave)
                    }
                }
            }
        }
        .tint(Theme.accent)
        .preferredColorScheme(.dark)
        .task { await load() }
        .shareSheet($shareItem)
    }

    private var form: some View {
        Form {
            Section {
                Toggle("公开我的跑步主页", isOn: $isPublic)
            } footer: {
                Text("打开后，别人可以通过你的专属链接看到跑步统计和轨迹。每条轨迹的起点和终点附近 \(trimM) 米会自动隐藏，保护住址隐私。随时可以关掉。")
            }

            Section {
                LabeledContent("短名") {
                    TextField("", text: $handle, prompt: Text(verbatim: "my-run"))
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .keyboardType(.asciiCapable)
                        .multilineTextAlignment(.trailing)
                        .onChange(of: handle) { _, new in
                            let lower = new.lowercased()
                            if lower != new { handle = lower }
                            saveError = nil
                        }
                }
                LabeledContent("昵称") {
                    TextField("", text: $displayName, prompt: Text("选填"))
                        .multilineTextAlignment(.trailing)
                        .onChange(of: displayName) { _, new in
                            if new.count > 40 { displayName = String(new.prefix(40)) }
                        }
                }
                Picker("起终点隐藏范围", selection: $trimM) {
                    // keep a value set elsewhere selectable too
                    ForEach(Array(Set(Self.trimOptions + [trimM])).sorted(), id: \.self) { Text("\($0) 米").tag($0) }
                }
            } header: {
                Text("主页信息")
            } footer: {
                if let message = handleMessage {
                    Text(message).foregroundStyle(Theme.red)
                } else {
                    Text("短名会出现在链接里：2–30 个小写字母、数字、下划线或短横线。")
                }
            }

            Section {
                Text(previewLink?.absoluteString ?? "填好短名后生成专属链接")
                    .font(.callout.monospaced())
                    .foregroundStyle(previewLink == nil ? Theme.secondaryText : .white)
                    .textSelection(.enabled)
                Button {
                    guard let link = liveLink else { return }
                    UIPasteboard.general.url = link
                    copied = true
                    Task {
                        try? await Task.sleep(for: .seconds(1.8))
                        copied = false
                    }
                } label: {
                    Label(copied ? "已复制" : "复制链接", systemImage: copied ? "checkmark" : "doc.on.doc")
                }
                .disabled(liveLink == nil)
                Button {
                    if let link = liveLink { shareItem = ShareItem(url: link) }
                } label: {
                    Label("分享给朋友", systemImage: "square.and.arrow.up")
                }
                .disabled(liveLink == nil)
            } header: {
                Text("专属链接")
            } footer: {
                Text(linkFooter)
            }
        }
        .scrollContentBackground(.hidden)
        // a slow save would otherwise overwrite edits made meanwhile when its answer arrives
        .disabled(isSaving)
    }

    // MARK: State

    private var normalizedHandle: String { ProfileHandle.normalize(handle) }

    private var handleProblem: ProfileHandle.Problem? {
        normalizedHandle.isEmpty ? nil : ProfileHandle.problem(normalizedHandle)
    }

    /// Typing errors first, then what the server said about the last save.
    private var handleMessage: String? {
        if let problem = handleProblem { return problem.message }
        if isPublic, normalizedHandle.isEmpty { return "公开主页需要先起一个短名" }
        return saveError
    }

    private var draft: AthleteProfile {
        AthleteProfile(
            handle: normalizedHandle.isEmpty ? nil : normalizedHandle,
            displayName: displayName,
            isPublic: isPublic,
            privacyTrimM: trimM
        )
    }

    private var changes: ProfileChanges { ProfileChanges(from: saved, to: draft) }

    private var canSave: Bool {
        phase == .ready && !isSaving && !changes.isEmpty && handleProblem == nil && !(isPublic && normalizedHandle.isEmpty)
    }

    private var previewLink: URL? {
        normalizedHandle.isEmpty ? nil : CoachSite.publicPage(base: settings.siteURL, handle: normalizedHandle)
    }

    /// Only a link that works right now: saved, public, and not being edited.
    private var liveLink: URL? {
        guard saved.isPublic, let handle = saved.handle, handle == normalizedHandle, isPublic else { return nil }
        return CoachSite.publicPage(base: settings.siteURL, handle: handle)
    }

    private var linkFooter: String {
        if liveLink != nil { return "链接已生效，可以发到微信、朋友圈或任何地方。" }
        if !changes.isEmpty { return "保存后链接才会生效。" }
        return "打开「公开我的跑步主页」并保存后，就能复制和分享链接。"
    }

    // MARK: Server

    private func apply(_ profile: AthleteProfile) {
        saved = profile
        isPublic = profile.isPublic
        handle = profile.handle ?? ""
        displayName = profile.displayName
        trimM = profile.privacyTrimM
    }

    private func load() async {
        guard settings.isConfigured else {
            phase = .failed("先在设置里填好邀请码")
            return
        }
        phase = .loading
        do {
            apply(try await ProfileClient.load(settings))
            phase = .ready
        } catch {
            phase = .failed(ProfileClient.message(for: error))
        }
    }

    private func save() async {
        let changes = changes
        guard !changes.isEmpty else { return }
        isSaving = true
        saveError = nil
        defer { isSaving = false }
        do {
            apply(try await ProfileClient.save(changes, settings))
            diag("profile", "profile saved")
        } catch {
            saveError = ProfileClient.message(for: error)
        }
    }
}
