import CoachKit
import SwiftUI
import UIKit

/// Settings as a plain iOS form. Everything technical (server, models, keys) is managed on the
/// server: release builds show only the invite code, running sync, the coach and diagnostics.
struct SettingsView: View {
    @Bindable var settings: AppSettings
    @Environment(\.dismiss) private var dismiss

    @State private var showInviteCode = false
    @State private var copiedAthleteID = false
    @State private var coachChoices: [CoachChoice] = [.recommended]
    private let runningPage = RunningPageSync.shared

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    LabeledContent("邀请码") {
                        HStack(spacing: 8) {
                            Group {
                                if showInviteCode {
                                    TextField("", text: $settings.inviteCode, prompt: Text("必填"))
                                } else {
                                    SecureField("", text: $settings.inviteCode, prompt: Text("必填"))
                                }
                            }
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .multilineTextAlignment(.trailing)
                            Button {
                                showInviteCode.toggle()
                            } label: {
                                Image(systemName: showInviteCode ? "eye.slash" : "eye")
                                    .foregroundStyle(Theme.secondaryText)
                            }
                            .buttonStyle(.borderless)
                            .accessibilityLabel(showInviteCode ? "隐藏邀请码" : "显示邀请码")
                        }
                    }
                } header: {
                    Text("账户")
                } footer: {
                    Text("邀请码只保存在这台手机上。")
                }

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
                    Picker("教练", selection: $settings.voiceProvider) {
                        ForEach(coachChoices) { choice in
                            VStack(alignment: .leading, spacing: 2) {
                                Text(choice.title)
                                Text(choice.detail)
                                    .font(.caption)
                                    .foregroundStyle(Theme.secondaryText)
                            }
                            .tag(choice.id)
                        }
                    }
                    .pickerStyle(.inline)
                } header: {
                    Text("AI 教练")
                } footer: {
                    Text("在手机或手表上开始跑步，教练就自动陪你；跑完陪你聊几句，安静 2 分钟后自己离开。关掉后只由手表记录和震动，需要时在「AI 教练」页点「和教练聊聊」。换教练后，下次接通时生效。")
                }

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
                    Text("帮助")
                } footer: {
                    Text("上面是这台手机的随机编号，不含姓名，联系客服时点按复制。诊断日志只记录按钮和连接状态，不含心率、位置和聊天内容。")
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
        .task(id: "\(settings.apiBaseURL.trimmedForSettings)|\(settings.trimmedInviteCode)") {
            guard settings.isConfigured,
                  let catalog = try? await TokenClient.fetchProviders(
                      baseURL: settings.apiBaseURL, inviteCode: settings.trimmedInviteCode
                  )
            else {
                coachChoices = [.recommended]
                return
            }
            coachChoices = catalog.coachChoices
            // a coach the server no longer offers would only fail to connect
            let effective = CoachChoice.effectiveID(saved: settings.voiceProvider, in: coachChoices)
            if effective != settings.voiceProvider { settings.voiceProvider = effective }
        }
    }

    private var runningFooter: String {
        if let error = runningPage.lastError { return "同步失败：\(error)" }
        if !settings.isConfigured { return "先填好邀请码。" }
        return "Apple 健康里的跑步（包括手表自带「体能训练」记的）会自动同步，跑完几分钟就能在「数据」里看到，不用开着 App。公开主页时，每条轨迹的起点和终点附近会自动隐藏，保护住址隐私。已同步的跑步不会重复。"
    }

    #if DEBUG
    /// Developer builds only: point the app at a development server and try cue writers.
    @ViewBuilder
    private var developerSection: some View {
        Section {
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
