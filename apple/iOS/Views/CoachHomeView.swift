import CoachKit
import SwiftUI

/// The 「AI 教练」 tab before a run (COCH-35), in the spirit of minimal running apps: one big
/// breathing 「开始跑步」 button in the middle and a single quiet status line under it. Choosing a
/// coach, past runs and settings sit as small buttons in the corners; the voice controls only
/// appear while the coach is actually on the line.
struct CoachHomeView<Records: View>: View {
    let voice: VoiceVisualState
    let isConfigured: Bool
    /// What the coach is called, e.g. 「推荐教练」 or 「深度教练」; never a model name.
    let coachTitle: String
    /// Starting a run also brings the coach (spec 7.6).
    var coachJoinsWorkouts = true
    let lastError: String?
    var isStartingWatch = false
    var isWatchSlowToStart = false
    let onStart: () -> Void
    var onCancelStart: () -> Void = {}
    let onToggleMute: () -> Void
    let onStopVoice: () -> Void
    let onChooseCoach: () -> Void
    let onOpenSettings: () -> Void
    @ViewBuilder let records: () -> Records

    var body: some View {
        ZStack {
            backdrop
            VStack(spacing: 0) {
                cornerBar
                Spacer(minLength: 24)
                StartRunButton(isStarting: isStartingWatch, action: onStart)
                statusLine
                    .padding(.top, 28)
                    .padding(.horizontal, 32)
                Spacer(minLength: 24)
                voicePill
                    .padding(.bottom, 20)
            }
        }
        .toolbar(.hidden, for: .navigationBar)
        .animation(.easeInOut(duration: 0.25), value: voice.isActive)
        .animation(.easeInOut(duration: 0.25), value: isStartingWatch)
    }

    // MARK: Backdrop

    /// The 「数据」 tab's black, with the faintest glow behind the button.
    private var backdrop: some View {
        ZStack {
            Theme.canvas
            RadialGradient(
                colors: [Theme.accent.opacity(0.10), .clear],
                center: .center, startRadius: 40, endRadius: 320
            )
        }
        .ignoresSafeArea()
    }

    // MARK: Corners

    private var cornerBar: some View {
        HStack(spacing: 10) {
            Button(action: onChooseCoach) {
                HStack(spacing: 6) {
                    Image(systemName: "person.wave.2.fill")
                        .font(.caption.weight(.semibold))
                    Text("切换教练")
                        .font(.footnote.weight(.semibold))
                }
                .foregroundStyle(.white.opacity(0.9))
                .padding(.horizontal, 12)
                .frame(height: 34)
                .background(.white.opacity(0.10), in: Capsule())
                .overlay(Capsule().stroke(.white.opacity(0.08), lineWidth: 0.5))
            }
            .buttonStyle(.plain)
            .accessibilityHint("当前是\(coachTitle)")

            Spacer()

            NavigationLink {
                records()
            } label: {
                cornerIcon("list.bullet")
            }
            .buttonStyle(.plain)
            .accessibilityLabel("运动记录")

            Button(action: onOpenSettings) {
                cornerIcon("gearshape")
                    .overlay(alignment: .topTrailing) {
                        if !isConfigured {
                            Circle().fill(Theme.orange).frame(width: 8, height: 8).offset(x: -4, y: 4)
                        }
                    }
            }
            .buttonStyle(.plain)
            .accessibilityLabel("设置")
        }
        .padding(.horizontal, 20)
        .padding(.top, 8)
    }

    private func cornerIcon(_ symbol: String) -> some View {
        Image(systemName: symbol)
            .font(.system(size: 15, weight: .semibold))
            .foregroundStyle(.white.opacity(0.85))
            .frame(width: 34, height: 34)
            .background(.white.opacity(0.10), in: Circle())
    }

    // MARK: Status

    /// One light line: who runs with you, or what is happening right now.
    @ViewBuilder
    private var statusLine: some View {
        VStack(spacing: 10) {
            if isStartingWatch {
                Text(isWatchSlowToStart ? "抬腕点亮手表，或直接在手表上点「开始」" : "正在唤起手表…")
                    .foregroundStyle(isWatchSlowToStart ? Theme.orange : Theme.secondaryText)
                Button("取消", action: onCancelStart)
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(Theme.secondaryText)
            } else if let lastError {
                Text(lastError).foregroundStyle(Theme.red)
            } else if !isConfigured {
                Text("手表照常记录 · 填好邀请码后教练陪跑")
                    .foregroundStyle(Theme.secondaryText)
            } else if voice.isActive {
                HStack(spacing: 6) {
                    Circle().fill(voice.color).frame(width: 6, height: 6)
                    Text("\(coachTitle) · \(voice.label)")
                }
                .foregroundStyle(Theme.secondaryText)
            } else {
                Text(coachJoinsWorkouts ? "\(coachTitle) · 随时陪跑" : "\(coachTitle) · 按需呼叫")
                    .foregroundStyle(Theme.secondaryText)
            }
        }
        .font(.subheadline)
        .multilineTextAlignment(.center)
        .lineLimit(2)
    }

    // MARK: Voice

    /// Only while the coach is on the line (e.g. chatting after a run): mute and hang up.
    @ViewBuilder
    private var voicePill: some View {
        if voice.isActive {
            HStack(spacing: 14) {
                VoiceStatusLabel(voice: voice)
                Button(action: onToggleMute) {
                    Image(systemName: voice.isMuted ? "mic.slash.fill" : "mic.fill")
                        .foregroundStyle(voice.isMuted ? Theme.teal : .white)
                        .frame(width: 32, height: 32)
                        .background(.white.opacity(0.12), in: Circle())
                }
                .disabled(!voice.isConnected)
                .accessibilityLabel(voice.isMuted ? "取消静音" : "静音")
                Button(action: onStopVoice) {
                    Image(systemName: "phone.down.fill")
                        .foregroundStyle(Theme.red)
                        .frame(width: 32, height: 32)
                        .background(Theme.red.opacity(0.16), in: Circle())
                }
                .accessibilityLabel("让教练下线")
            }
            .buttonStyle(.plain)
            .padding(.leading, 16)
            .padding(.trailing, 8)
            .frame(height: 48)
            .background(Theme.surface.opacity(0.9), in: Capsule())
            .transition(.move(edge: .bottom).combined(with: .opacity))
        }
    }
}

/// The one thing on the screen: a large, softly breathing 「开始跑步」 button.
private struct StartRunButton: View {
    let isStarting: Bool
    let action: () -> Void

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var breathe = false

    private let size: CGFloat = 208

    var body: some View {
        Button {
            diag("phone-ui", "start run tapped")
            action()
        } label: {
            ZStack {
                // the halo that slowly breathes out from the button
                Circle()
                    .stroke(Theme.accent.opacity(0.35), lineWidth: 2)
                    .frame(width: size, height: size)
                    .scaleEffect(breathe ? 1.22 : 1.0)
                    .opacity(breathe ? 0 : 0.8)
                Circle()
                    .fill(Theme.accent.opacity(0.10))
                    .frame(width: size + 36, height: size + 36)
                    .scaleEffect(breathe ? 1.04 : 0.98)
                Circle()
                    .fill(
                        LinearGradient(
                            colors: [Theme.accent, Color(hex: 0x4BE37A)],
                            startPoint: .topLeading, endPoint: .bottomTrailing
                        )
                    )
                    .frame(width: size, height: size)
                    .shadow(color: Theme.accent.opacity(0.35), radius: breathe ? 34 : 22)
                    .scaleEffect(breathe ? 1.025 : 1.0)
                if isStarting {
                    VStack(spacing: 10) {
                        ProgressView()
                            .tint(.black)
                            .controlSize(.large)
                        Text("准备中")
                            .font(.headline)
                            .foregroundStyle(.black.opacity(0.75))
                    }
                } else {
                    VStack(spacing: 6) {
                        Image(systemName: "figure.run")
                            .font(.system(size: 30, weight: .bold))
                        Text("开始跑步")
                            .font(.system(size: 30, weight: .heavy, design: .rounded))
                    }
                    .foregroundStyle(.black)
                }
            }
            .contentShape(Circle())
        }
        .buttonStyle(PressScaleStyle())
        .disabled(isStarting)
        .accessibilityLabel(isStarting ? "正在唤起手表" : "开始跑步")
        .onAppear { startBreathing() }
        .onChange(of: reduceMotion) { _, _ in startBreathing() }
    }

    private func startBreathing() {
        guard !reduceMotion else {
            breathe = false
            return
        }
        withAnimation(.easeInOut(duration: 2.4).repeatForever(autoreverses: true)) { breathe = true }
    }
}

/// Sinks a little under the finger.
private struct PressScaleStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.95 : 1)
            .animation(.easeOut(duration: 0.15), value: configuration.isPressed)
    }
}

/// 「切换教练」: pick the coach by how it coaches, never by model; and call it for a chat.
struct CoachPickerSheet: View {
    @Bindable var settings: AppSettings
    let catalog: CoachCatalog
    let isVoiceActive: Bool
    let onTalkNow: () -> Void
    let onOpenSettings: () -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List {
                if settings.isConfigured {
                    Section {
                        ForEach(catalog.choices) { choice in
                            Button {
                                diag("phone-ui", "coach chosen")
                                settings.voiceProvider = choice.id
                            } label: {
                                HStack(spacing: 12) {
                                    VStack(alignment: .leading, spacing: 3) {
                                        Text(choice.title)
                                            .font(.body.weight(.semibold))
                                            .foregroundStyle(.white)
                                        Text(choice.detail)
                                            .font(.caption)
                                            .foregroundStyle(Theme.secondaryText)
                                    }
                                    Spacer()
                                    if CoachChoice.effectiveID(saved: settings.voiceProvider, in: catalog.choices) == choice.id {
                                        Image(systemName: "checkmark.circle.fill")
                                            .font(.title3)
                                            .foregroundStyle(Theme.accent)
                                    }
                                }
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                        if catalog.isLoading, catalog.choices.count <= 1 {
                            HStack {
                                ProgressView()
                                Text("正在找可用的教练…")
                                    .font(.footnote)
                                    .foregroundStyle(Theme.secondaryText)
                            }
                        }
                    } footer: {
                        Text("换教练后，下次接通时生效。")
                    }

                    if !isVoiceActive {
                        Section {
                            Button {
                                dismiss()
                                onTalkNow()
                            } label: {
                                Label("现在和教练聊聊", systemImage: "waveform")
                                    .font(.body.weight(.semibold))
                            }
                        } footer: {
                            Text("不跑步也能聊：问问训练安排，或者说说今天的状态。")
                        }
                    }
                } else {
                    Section {
                        Button("去填写邀请码") {
                            // asks for Settings once this sheet has gone (the parent's onDismiss)
                            onOpenSettings()
                            dismiss()
                        }
                        .font(.body.weight(.semibold))
                    } footer: {
                        Text("填好邀请码后，就能选择陪你跑的教练。")
                    }
                }
            }
            .scrollContentBackground(.hidden)
            .background(Theme.canvas)
            .navigationTitle("切换教练")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("完成") { dismiss() }
                        .fontWeight(.semibold)
                }
            }
        }
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
        .tint(Theme.accent)
        .preferredColorScheme(.dark)
        .task { catalog.refresh(settings) }
    }
}
