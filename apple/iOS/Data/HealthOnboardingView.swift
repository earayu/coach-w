import CoachKit
import SwiftUI

/// The one screen between a brand-new sign-in and the 「数据」 tab (COCH-50): connect Apple
/// Health, watch the runs come in, land on a filled dashboard. `FirstRunGuide` decides when it
/// shows; this only draws the phase it is in.
struct HealthOnboardingView: View {
    let phase: FirstRunGuide.Phase
    let onConnect: () -> Void
    let onSkip: () -> Void

    @State private var appeared = false

    var body: some View {
        ZStack {
            Theme.canvas.ignoresSafeArea()
            RadialGradient(
                colors: [Theme.accent.opacity(0.2), .clear],
                center: .init(x: 0.5, y: 0.3), startRadius: 10, endRadius: 380
            )
            .ignoresSafeArea()

            // while HealthKit answers (milliseconds) only the backdrop shows: no flash of either
            // the dashboard or a card that is about to go away
            if phase != .checking {
                content
                    .opacity(appeared ? 1 : 0)
                    .offset(y: appeared ? 0 : 12)
                    .onAppear { withAnimation(.spring(duration: 0.7)) { appeared = true } }
            }
        }
        .preferredColorScheme(.dark)
    }

    /// Centred and roomy at normal sizes. At the largest accessibility sizes (iPhone SE, AX5)
    /// the words scroll while the buttons stay pinned at the bottom, so 「开启 Apple 健康同步」
    /// and 「先逛逛」 are always on screen.
    private var content: some View {
        VStack(spacing: 0) {
            GeometryReader { proxy in
                ScrollView {
                    column
                        .frame(maxWidth: .infinity, minHeight: proxy.size.height)
                }
                .scrollBounceBehavior(.basedOnSize)
            }
            footer
                // still large, but never so large the buttons push each other off screen
                .dynamicTypeSize(...DynamicTypeSize.accessibility2)
                .padding(.horizontal, 28)
                .padding(.top, 12)
                .padding(.bottom, 16)
        }
    }

    private var column: some View {
        VStack(spacing: 0) {
            Spacer(minLength: 24)
            emblem
                .padding(.bottom, 32)
            Text(FirstRunCopy.title)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(Theme.accent)
                .padding(.bottom, 8)
            Text(headline)
                .font(.system(size: 28, weight: .bold))
                .multilineTextAlignment(.center)
                .contentTransition(.numericText())
                .padding(.bottom, 14)
            Text(detail)
                .font(.subheadline)
                .foregroundStyle(Theme.secondaryText)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 24)
        }
        .padding(.horizontal, 28)
        .animation(.easeInOut(duration: 0.3), value: phase)
    }

    private var headline: String {
        switch phase {
        case .celebrating(let runs): FirstRunCopy.celebration(runs: runs)
        case .noRunsYet: FirstRunCopy.noRunsYet
        default: FirstRunCopy.headline
        }
    }

    private var detail: String {
        phase == .noRunsYet ? FirstRunCopy.noRunsYetDetail : FirstRunCopy.detail
    }

    private var emblem: some View {
        ZStack {
            Circle()
                .fill(.white.opacity(0.06))
            Circle()
                .strokeBorder(Theme.accent.opacity(0.35), lineWidth: 1)
            if let fraction = ringFraction {
                Circle()
                    .trim(from: 0, to: fraction)
                    .stroke(Theme.accent, style: StrokeStyle(lineWidth: 4, lineCap: .round))
                    .rotationEffect(.degrees(-90))
                    .padding(2)
                    .animation(.easeOut(duration: 0.4), value: fraction)
            }
            Image(systemName: emblemSymbol)
                .font(.system(size: 54, weight: .semibold))
                .foregroundStyle(emblemSymbol == "heart.fill" ? Theme.pink : Theme.accent)
                .symbolEffect(.pulse, isActive: isWorking)
                .contentTransition(.symbolEffect(.replace))
        }
        .frame(width: 128, height: 128)
        .scaleEffect(appeared ? 1 : 0.85)
    }

    private var emblemSymbol: String {
        switch phase {
        case .celebrating: "checkmark"
        case .syncing, .noRunsYet: "figure.run"
        default: "heart.fill"
        }
    }

    private var ringFraction: Double? {
        switch phase {
        case .syncing(let progress): max(0.04, progress.fraction)
        case .celebrating: 1
        default: nil
        }
    }

    private var isWorking: Bool {
        switch phase {
        case .connecting, .syncing: true
        default: false
        }
    }

    @ViewBuilder
    private var footer: some View {
        switch phase {
        case .prompt:
            VStack(spacing: 14) {
                Button(action: onConnect) {
                    Label(FirstRunCopy.connect, systemImage: "heart.fill")
                        .font(.headline)
                        .foregroundStyle(.black)
                        .frame(maxWidth: .infinity, minHeight: 54)
                        .background(Theme.accent, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                }
                .buttonStyle(.plain)
                Button(FirstRunCopy.skip, action: onSkip)
                    .font(.footnote)
                    .foregroundStyle(Theme.secondaryText)
                    .frame(minHeight: 44)
            }
        case .connecting, .syncing:
            VStack(spacing: 14) {
                Text(progressText)
                    .font(.subheadline.weight(.semibold))
                    .monospacedDigit()
                    .contentTransition(.numericText())
                    .multilineTextAlignment(.center)
                    .padding(.vertical, 12)
                    .frame(maxWidth: .infinity, minHeight: 54)
                    .background(Theme.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .accessibilityAddTraits(.updatesFrequently)
                Button(FirstRunCopy.skipWhileSyncing, action: onSkip)
                    .font(.footnote)
                    .foregroundStyle(Theme.secondaryText)
                    .frame(minHeight: 44)
            }
        case .celebrating, .noRunsYet:
            Text("正在打开你的数据…")
                .font(.footnote)
                .foregroundStyle(Theme.secondaryText)
                .frame(minHeight: 112)
                .frame(maxWidth: .infinity)
        case .signedOut, .checking, .hidden:
            EmptyView()
        }
    }

    private var progressText: String {
        if case .syncing(let progress) = phase { return FirstRunCopy.progress(progress) }
        return FirstRunCopy.connecting
    }
}

/// Which accounts are done with the guide on this phone (COCH-50), in `UserDefaults`.
@MainActor
enum FirstRunRecord {
    static func isCompleted(_ accountKey: String) -> Bool { load().contains(accountKey) }

    static func mark(_ accountKey: String) {
        var record = load()
        record.mark(accountKey)
        save(record)
    }

    /// Account deletion: an account signed up again later is a new runner.
    static func forget(_ accountKey: String) {
        var record = load()
        record.forget(accountKey)
        save(record)
    }

    private static func load() -> FirstRunCompletions {
        FirstRunCompletions(stored: UserDefaults.standard.stringArray(forKey: FirstRunCompletions.defaultsKey) ?? [])
    }

    private static func save(_ record: FirstRunCompletions) {
        UserDefaults.standard.set(record.stored, forKey: FirstRunCompletions.defaultsKey)
    }
}
