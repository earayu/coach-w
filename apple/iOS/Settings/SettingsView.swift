import CoachKit
import SwiftUI
import UIKit

/// Settings as a plain iOS form. Everything technical (server, models, keys) is managed on the
/// server: release builds show only the account, running sync, the coach and diagnostics. The
/// account section signs out and deletes the account (App Store Guideline 5.1.1(v), COCH-41), or
/// binds Apple for an athlete still on an invite code.
struct SettingsView: View {
    @Bindable var settings: AppSettings
    @Environment(\.dismiss) private var dismiss

    @State private var showInviteCode = false
    @State private var copiedAthleteID = false
    @State private var isSigningIn = false
    @State private var accountError: String?
    @State private var confirmSignOut = false
    @State private var confirmDelete = false
    @State private var accountBusy: String?
    @State private var showPaywall = false
    /// This account agreed to AI voice coaching (COCH-54); read from `AIConsentRecord`.
    @State private var aiConsent = false
    @State private var showConsentSheet = false
    @State private var confirmRevoke = false
    private let billing = Billing.shared
    private let voice = VoiceSession.shared
    private let runningPage = RunningPageSync.shared

    var body: some View {
        NavigationStack {
            Form {
                accountSection

                Section {
                    Toggle("自动同步跑步", isOn: Binding(
                        get: { runningPage.isEnabled },
                        set: { on in
                            if on {
                                Task { await runningPage.connectHealth() }
                            } else {
                                runningPage.setEnabled(false)
                            }
                        }
                    ))
                    .disabled(!settings.isConfigured)
                    LabeledContent("上次同步", value: runningPage.lastSyncAt.map {
                        $0.formatted(date: .abbreviated, time: .shortened)
                    } ?? "还没有")
                    LabeledContent("已同步", value: "\(runningPage.syncedCount) 次跑步")
                    Button {
                        Task { await runningPage.syncAllHistory() }
                    } label: {
                        HStack {
                            Label(runningPage.historyStatus ?? "重新同步全部跑步", systemImage: "clock.arrow.circlepath")
                            Spacer()
                            if runningPage.isSyncing { ProgressView() }
                        }
                    }
                    .disabled(!settings.isConfigured || runningPage.isSyncing)
                } header: {
                    Text("跑步数据")
                } footer: {
                    Text(runningFooter)
                        .foregroundStyle(runningPage.lastError == nil ? Theme.secondaryText : Theme.red)
                }

                Section {
                    Toggle("开始跑步时叫上教练", isOn: $settings.coachJoinsWorkouts)
                } header: {
                    Text("AI 教练")
                } footer: {
                    Text("在手机或手表上开始跑步，教练就自动陪你；跑完陪你聊几句，安静 2 分钟后自己离开。关掉后只由手表记录和震动。换教练在「AI 教练」页左上角的「换教练」，下次接通时生效。")
                }

                privacySection

                membershipSection

                Section {
                    Button {
                        UIPasteboard.general.string = settings.athleteID
                        copiedAthleteID = true
                        Task {
                            try? await Task.sleep(for: .seconds(1.8))
                            copiedAthleteID = false
                        }
                    } label: {
                        LabeledContent {
                            Image(systemName: copiedAthleteID ? "checkmark" : "doc.on.doc")
                                .foregroundStyle(copiedAthleteID ? Theme.green : Theme.secondaryText)
                        } label: {
                            Text(settings.athleteID)
                                .font(.footnote.monospaced())
                                .foregroundStyle(.white)
                                .lineLimit(1)
                                .truncationMode(.middle)
                        }
                    }
                    ShareLink(item: Diagnostics.shared.contents(), preview: SharePreview("coach-w 诊断日志")) {
                        Label("分享诊断日志", systemImage: "square.and.arrow.up")
                    }
                } header: {
                    Text("客服与诊断")
                } footer: {
                    Text("上面是这台手机的随机编号，不含姓名，联系客服时点按复制。诊断日志只记录按钮和连接状态，不含心率、位置和聊天内容。")
                }

                // App Store Guideline 3.1.2 / 5.1.1: support, privacy and terms in one place (COCH-50)
                Section {
                    Link(destination: LegalLinks.support) {
                        Label("帮助与支持", systemImage: "questionmark.circle")
                    }
                    Link(destination: LegalLinks.privacyPolicy) {
                        Label("隐私政策", systemImage: "hand.raised")
                    }
                    Link(destination: LegalLinks.termsOfUse) {
                        Label("服务条款", systemImage: "doc.text")
                    }
                } header: {
                    Text("关于与帮助")
                }

                #if DEBUG
                developerSection
                #endif
            }
            .scrollContentBackground(.hidden)
            .background(Theme.canvas)
            .navigationTitle("设置")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("完成") {
                        settings.normalize()
                        dismiss()
                    }
                    .fontWeight(.semibold)
                }
            }
        }
        .tint(Theme.accent)
        .preferredColorScheme(.dark)
        .disabled(accountBusy != nil)
        .overlay {
            if let accountBusy {
                ProgressView(accountBusy)
                    .padding(24)
                    .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
            }
        }
        .sheet(isPresented: $showPaywall) {
            ProPaywallView(settings: settings)
        }
        .sheet(isPresented: $showConsentSheet) {
            AIConsentSheet(agreeTitle: AIConsentCopy.agreeOnly) {
                if settings.isConfigured { AIConsentRecord.grant(settings.accountKey) }
                refreshConsent()
                showConsentSheet = false
            } onDecline: {
                showConsentSheet = false
            }
        }
        .confirmationDialog(AIConsentCopy.revokeTitle, isPresented: $confirmRevoke, titleVisibility: .visible) {
            Button(AIConsentCopy.revokeConfirm, role: .destructive) { revokeConsent() }
            Button(AIConsentCopy.revokeCancel, role: .cancel) {}
        } message: {
            Text(AIConsentCopy.revokeWhileActive)
        }
        .onAppear { refreshConsent() }
        .onChange(of: settings.accountKey) { _, _ in refreshConsent() }
        .task { await billing.refreshEntitlement() }
        .confirmationDialog("退出登录？", isPresented: $confirmSignOut, titleVisibility: .visible) {
            Button("退出登录", role: .destructive) { Task { await signOut() } }
            Button("取消", role: .cancel) {}
        } message: {
            Text("这台手机上的数据缓存会被清除。你的跑步记录仍安全保存在账号里，重新登录就能看到。")
        }
        .alert("永久注销账号？", isPresented: $confirmDelete) {
            Button("永久注销", role: .destructive) { Task { await deleteAccount() } }
            Button("取消", role: .cancel) {}
        } message: {
            Text("将永久删除你的账号，以及全部跑步数据、教练记忆和公开主页，无法恢复。Apple 健康里的记录不受影响。")
        }
    }

    // MARK: Privacy (Guideline 5.1.2(i), COCH-54)

    private var privacySection: some View {
        Section {
            Toggle(AIConsentCopy.settingsToggle, isOn: Binding(
                get: { aiConsent },
                set: { on in
                    if on {
                        // turning it on shows the same explanation before anything is agreed
                        showConsentSheet = true
                    } else if voice.isActive {
                        confirmRevoke = true
                    } else {
                        revokeConsent()
                    }
                }
            ))
            .disabled(!settings.isConfigured)
            Link(destination: LegalLinks.privacyPolicy) {
                Label(AIConsentCopy.privacyLink, systemImage: "doc.text.magnifyingglass")
            }
        } header: {
            Text(AIConsentCopy.settingsSection)
        } footer: {
            Text(!settings.isConfigured ? AIConsentCopy.settingsSignedOut
                : aiConsent ? AIConsentCopy.settingsGranted : AIConsentCopy.settingsNotGranted)
        }
    }

    private func refreshConsent() {
        aiConsent = settings.isConfigured && AIConsentRecord.isGranted(settings.accountKey)
    }

    /// Takes effect at once: a coach on the line goes, and the next voice session asks again.
    private func revokeConsent() {
        AIConsentRecord.revoke(settings.accountKey)
        refreshConsent()
        guard voice.isActive else {
            // nothing said offline before the revoke is transcribed later
            OfflineVoiceRecorder.shared.discard(releaseEngine: true)
            return
        }
        diag("phone-ui", "ai voice consent revoked during a voice session: stopping the coach")
        Task { await voice.stop(discardOfflineSpeech: true) }
    }

    // MARK: Membership

    private var membershipSection: some View {
        Section {
            Button {
                diag("phone-ui", "membership opened from settings")
                showPaywall = true
            } label: {
                HStack {
                    Label(billing.isPro ? "Pro 会员" : "免费体验", systemImage: billing.isPro ? "crown.fill" : "waveform")
                        .foregroundStyle(billing.isPro ? Theme.accent : .white)
                    Spacer()
                    if let entitlement = billing.entitlement {
                        Text("今日还剩 \(entitlement.remainingWholeMinutes) 分钟")
                            .font(.footnote)
                            .foregroundStyle(Theme.secondaryText)
                    }
                    Image(systemName: "chevron.right")
                        .font(.footnote.weight(.semibold))
                        .foregroundStyle(Theme.tertiaryText)
                }
            }
        } header: {
            Text("会员与语音额度")
        } footer: {
            Text("跑步数据、地图轨迹、年度热力图与高清海报永久免费；AI 语音陪跑每天可免费体验，Pro 解锁每日长时陪跑。")
        }
    }

    // MARK: Account

    @ViewBuilder
    private var accountSection: some View {
        if settings.isSignedIn {
            Section {
                Label("已通过 Apple 登录", systemImage: "checkmark.seal.fill")
                    .foregroundStyle(.white)
                Button("退出登录") { confirmSignOut = true }
                Button("注销账号", role: .destructive) { confirmDelete = true }
            } header: {
                Text("账号")
            } footer: {
                Text(accountError ?? "跑步数据跟着你的 Apple 账号走，换手机登录也不会丢。注销账号会永久删除全部数据。")
                    .foregroundStyle(accountError == nil ? Theme.secondaryText : Theme.red)
            }
        } else {
            Section {
                AppleSignInButton(settings: settings, label: settings.isLegacyOnly ? .continue : .signIn, isWorking: $isSigningIn) {
                    accountError = $0
                } onSignedIn: { response in
                    diag("phone-ui", "apple bound in settings, claimed=\(response.claimed ?? false)")
                }
                .listRowInsets(EdgeInsets(top: 8, leading: 16, bottom: 8, trailing: 16))
                .listRowBackground(Color.clear)
            } header: {
                Text(settings.isLegacyOnly ? "绑定 Apple 账号以永久同步数据" : "账号")
            } footer: {
                Text(accountError ?? (settings.isLegacyOnly
                    ? "绑定后，这台手机上的全部跑步记录和公开主页都会归到你的 Apple 账号，换手机也不丢。现在的数据不受影响。"
                    : "用 Apple 账号登录，同步你的跑步数据，和 AI 教练一起跑。"))
                    .foregroundStyle(accountError == nil ? Theme.secondaryText : Theme.red)
            }
        }
    }

    private func signOut() async {
        diag("phone-ui", "sign out confirmed")
        accountBusy = "正在退出…"
        await AccountService.signOut(settings: settings)
        accountBusy = nil
        dismiss()
    }

    private func deleteAccount() async {
        diag("phone-ui", "delete account confirmed")
        accountError = nil
        accountBusy = "正在注销…"
        defer { accountBusy = nil }
        do {
            try await AccountService.deleteAccount(settings: settings)
            dismiss()
        } catch let error as AuthError {
            accountError = error == .signedOut ? "登录已过期，请重新登录后再注销。" : "注销没有完成：\(error.message)"
        } catch {
            accountError = "网络好像不太通，连上后再注销。"
        }
    }

    private var runningFooter: String {
        if let error = runningPage.lastError { return "同步失败：\(error)" }
        if !settings.isConfigured { return "先登录。" }
        return "Apple 健康里的跑步（包括手表自带「体能训练」记的）会自动同步，跑完几分钟就能在「数据」里看到，不用开着 App。公开主页时，每条轨迹的起点和终点附近会自动隐藏，保护住址隐私。已同步的跑步不会重复。"
    }

    #if DEBUG
    /// Developer builds only: point the app at a development server, use an invite code and try
    /// cue writers.
    @ViewBuilder
    private var developerSection: some View {
        Section {
            HStack(spacing: 8) {
                Group {
                    if showInviteCode {
                        TextField("", text: $settings.inviteCode, prompt: Text(verbatim: "invite code"))
                    } else {
                        SecureField("", text: $settings.inviteCode, prompt: Text(verbatim: "invite code"))
                    }
                }
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                Button {
                    showInviteCode.toggle()
                } label: {
                    Image(systemName: showInviteCode ? "eye.slash" : "eye")
                        .foregroundStyle(Theme.secondaryText)
                }
                .buttonStyle(.borderless)
            }
            TextField("", text: $settings.apiBaseURL, prompt: Text(verbatim: CoachSite.defaultBase.absoluteString))
                .keyboardType(.URL)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            Picker("主动播报", selection: $settings.cueWriter) {
                ForEach(AppSettings.cueWriters, id: \.id) { option in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(option.title)
                        Text(option.detail)
                            .font(.caption)
                            .foregroundStyle(Theme.secondaryText)
                    }
                    .tag(option.id)
                }
            }
            .pickerStyle(.inline)
        } header: {
            Text("开发者（仅调试版）")
        } footer: {
            Text(ServerAddress.parse(settings.apiBaseURL) == nil ? "地址应以 https:// 或 http:// 开头。" : "调试版可连局域网开发服务；正式版固定连官方服务。")
                .foregroundStyle(ServerAddress.parse(settings.apiBaseURL) == nil ? Theme.red : Theme.secondaryText)
        }
    }
    #endif
}
