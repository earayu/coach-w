import CoachKit
import SwiftUI

/// The 「数据」 tab, the app's home: connect Apple Health once, then the web dashboard with every
/// run, plus sync, the public page and settings in the top bar.
///
/// Opens instantly (COCH-35): the page boots from the dashboard cached on disk and refreshes
/// behind it; once shown it is never hidden again for a reload, and nothing here runs again just
/// because the tab came back into view.
struct DataHomeView: View {
    @Bindable var settings: AppSettings
    let runningPage: RunningPageSync
    var dataStore: DashboardDataStore = .shared

    @State private var loadState: DashboardLoadState = .loading
    @State private var retryCount = 0
    @State private var showProfile = false
    @State private var showSettings = false
    @State private var shareItem: ShareItem?
    /// The page has been on screen once: from then on it stays visible through reloads.
    @State private var hasShown = false
    @State private var checkedHealthAccess = false
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        NavigationStack {
            ZStack {
                Theme.canvas.ignoresSafeArea()
                VStack(spacing: 0) {
                    if let card = topCard {
                        card
                            .padding(.horizontal, 16)
                            .padding(.vertical, 10)
                            .transition(.move(edge: .top).combined(with: .opacity))
                    }
                    dashboard
                }
                .animation(.easeInOut(duration: 0.25), value: topCardID)
            }
            .navigationTitle("数据")
            .navigationBarTitleDisplayMode(.inline)
            .toolbarBackground(Theme.canvas, for: .navigationBar)
            .toolbarBackground(.visible, for: .navigationBar)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button {
                        diag("phone-ui", "sync now tapped")
                        Task { await runningPage.syncNow() }
                    } label: {
                        if runningPage.isSyncing {
                            ProgressView()
                        } else {
                            Image(systemName: "arrow.triangle.2.circlepath")
                        }
                    }
                    .disabled(!settings.isConfigured || runningPage.isSyncing)
                    .accessibilityLabel("立即同步")
                }
                ToolbarItemGroup(placement: .topBarTrailing) {
                    Button {
                        showProfile = true
                    } label: {
                        Image(systemName: "square.and.arrow.up")
                    }
                    .disabled(!settings.isConfigured)
                    .accessibilityLabel("分享主页")
                    Button {
                        showSettings = true
                    } label: {
                        Image(systemName: "gearshape")
                    }
                    .accessibilityLabel("设置")
                }
            }
            .sheet(isPresented: $showProfile) {
                PublicProfileSheet(settings: settings)
            }
            .sheet(isPresented: $showSettings, onDismiss: { settings.normalize() }) {
                SettingsView(settings: settings)
            }
            .shareSheet($shareItem)
        }
        .tint(Theme.accent)
        .preferredColorScheme(.dark)
        // `.task` runs each time the tab reappears: do the HealthKit check once, then only when
        // the app comes back to the foreground (access may have changed in Settings meanwhile)
        .task {
            guard !checkedHealthAccess else { return }
            checkedHealthAccess = true
            await runningPage.refreshHealthAccess()
        }
        .onChange(of: scenePhase) { _, phase in
            guard phase == .active else { return }
            dataStore.refresh(settings)
            Task { await runningPage.refreshHealthAccess() }
        }
        .onChange(of: runningPage.syncGeneration) { _, _ in
            // new runs went up: fetch the new numbers for the cache too
            dataStore.refresh(settings, force: true)
        }
    }

    // MARK: Dashboard

    @ViewBuilder
    private var dashboard: some View {
        if settings.isConfigured {
            ZStack {
                // only once the store holds this account and has read its cache (milliseconds):
                // never boot empty, and never with the previous account's data
                if dataStore.isReady(for: settings) {
                    DashboardWebView(
                        site: settings.siteURL,
                        credentials: settings.credentials,
                        reloadKey: runningPage.syncGeneration + retryCount,
                        boot: dataStore.boot,
                        bootGeneration: dataStore.generation,
                        onState: { state in
                            loadState = state
                            if state == .loaded { hasShown = true }
                        },
                        onShare: { shareItem = $0 }
                    )
                    // new sign-in details need a fresh page and fresh user scripts
                    .id(accountKey)
                    .opacity(loadState == .loaded || hasShown ? 1 : 0)
                }
                overlay
            }
            .onChange(of: accountKey) { _, _ in
                hasShown = false
                loadState = .loading
            }
        } else {
            welcomeArt
        }
    }

    /// Site and account (not its token): changing either is another account.
    private var accountKey: String { settings.accountKey }

    @ViewBuilder
    private var overlay: some View {
        switch loadState {
        case .loaded:
            EmptyView()
        case .loading where hasShown:
            EmptyView()
        case .loading:
            ProgressView("正在打开你的跑步数据…")
                .tint(Theme.accent)
                .foregroundStyle(Theme.secondaryText)
        case .failed(let message):
            ContentUnavailableView {
                Label("暂时看不到数据主页", systemImage: "chart.line.downtrend.xyaxis")
            } description: {
                Text("\(message)。你的跑步记录都安全保存在手机和服务里。")
            } actions: {
                Button("重试") {
                    diag("phone-ui", "dashboard retry tapped")
                    retryCount += 1
                }
                .buttonStyle(.borderedProminent)
                .foregroundStyle(.black)
            }
        }
    }

    private var welcomeArt: some View {
        VStack(spacing: 14) {
            Spacer()
            Image(systemName: "figure.run.circle.fill")
                .font(.system(size: 72))
                .foregroundStyle(Theme.accent)
            Text("你的每一次奔跑，都值得被看见")
                .font(.headline)
            Text("年度里程、配速进步、轨迹地图，一页看完")
                .font(.subheadline)
                .foregroundStyle(Theme.secondaryText)
            Spacer()
            Spacer()
        }
        .multilineTextAlignment(.center)
        .padding(.horizontal, 32)
    }

    // MARK: Top card

    private enum TopCard: Equatable {
        case connectHealth
        case syncing
        case syncFailed(String)
        /// A seed athlete still on an invite code (COCH-41): bind Apple to keep the runs for good.
        case bindApple
    }

    private var topCardKind: TopCard? {
        guard settings.isConfigured else { return nil }
        if runningPage.isSyncing, runningPage.progress != nil { return .syncing }
        if runningPage.needsHealthAccess || !runningPage.isEnabled { return .connectHealth }
        if let error = runningPage.lastError { return .syncFailed(error) }
        if settings.isLegacyOnly { return .bindApple }
        return nil
    }

    private var topCardID: String { topCardKind.map { "\($0)" } ?? "none" }

    private var topCard: AnyView? {
        guard let kind = topCardKind else { return nil }
        switch kind {
        case .bindApple:
            return AnyView(card(
                icon: "apple.logo",
                title: "绑定 Apple 账号，永久同步数据",
                detail: "换手机也不丢，你的跑步记录一条不少。",
                button: "去绑定"
            ) {
                diag("phone-ui", "bind apple banner tapped")
                showSettings = true
            })
        case .connectHealth:
            return AnyView(card(
                icon: "heart.fill",
                title: "一键同步你的跑步轨迹与年度数据",
                detail: "从 Apple 健康读取跑步记录，以后跑完会自动更新。",
                button: "连接 Apple 健康"
            ) {
                diag("phone-ui", "connect health tapped")
                Task { await runningPage.connectHealth() }
            })
        case .syncing:
            return AnyView(syncingCard)
        case .syncFailed(let message):
            return AnyView(card(
                icon: "exclamationmark.triangle.fill",
                title: "同步没有完成",
                detail: message,
                button: "再试一次"
            ) { Task { await runningPage.syncNow() } })
        }
    }

    private func card(
        icon: String, title: String, detail: String, button: String, action: @escaping () -> Void
    ) -> some View {
        HStack(alignment: .center, spacing: 14) {
            Image(systemName: icon)
                .font(.title2)
                .foregroundStyle(Theme.accent)
                .frame(width: 36)
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(.subheadline.weight(.semibold))
                Text(detail).font(.caption).foregroundStyle(Theme.secondaryText)
            }
            Spacer(minLength: 8)
            Button(button, action: action)
                .buttonStyle(.borderedProminent)
                .foregroundStyle(.black)
                .font(.caption.weight(.semibold))
        }
        .padding(14)
        .background(Theme.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }

    private var syncingCard: some View {
        let progress = runningPage.progress
        let text: String = switch progress?.stage {
        case .reading: "正在读取跑步记录 \(progress?.done ?? 0)/\(progress?.total ?? 0)"
        case .uploading: "已同步 \(progress?.done ?? 0)/\(progress?.total ?? 0) 次跑步"
        case nil: "正在同步…"
        }
        return VStack(alignment: .leading, spacing: 8) {
            HStack {
                Image(systemName: "arrow.triangle.2.circlepath")
                    .foregroundStyle(Theme.accent)
                Text(text).font(.subheadline.weight(.semibold))
                Spacer()
            }
            ProgressView(value: progress?.fraction ?? 0)
                .tint(Theme.accent)
            Text("可以先去别处看看，同步完成后这里会自动刷新。")
                .font(.caption)
                .foregroundStyle(Theme.secondaryText)
        }
        .padding(14)
        .background(Theme.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }
}
