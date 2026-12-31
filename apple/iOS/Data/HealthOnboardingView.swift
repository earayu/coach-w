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

    private var content: some View {
        VStack(spacing: 0) {
            Spacer()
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
            Text(FirstRunCopy.detail)
                .font(.subheadline)
                .foregroundStyle(Theme.secondaryText)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
            Spacer()
            Spacer()
            footer
                .padding(.bottom, 24)
        }
        .padding(.horizontal, 28)
        .animation(.easeInOut(duration: 0.3), value: phase)
    }

    private var headline: String {
        if case .celebrating(let runs) = phase { return FirstRunCopy.celebration(runs: runs) }
        return FirstRunCopy.headline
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
        case .syncing: "figure.run"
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
                    .frame(maxWidth: .infinity, minHeight: 54)
                    .background(Theme.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .accessibilityAddTraits(.updatesFrequently)
                Button("先去看看，同步在后台继续", action: onSkip)
                    .font(.footnote)
                    .foregroundStyle(Theme.secondaryText)
                    .frame(minHeight: 44)
            }
        case .celebrating:
            Text("正在打开你的数据…")
                .font(.footnote)
                .foregroundStyle(Theme.secondaryText)
                .frame(minHeight: 112)
        case .signedOut, .checking, .hidden:
            EmptyView()
        }
    }

    private var progressText: String {
        if case .syncing(let progress) = phase { return FirstRunCopy.progress(progress) }
        return FirstRunCopy.connecting
    }
}
