import CoachKit
import SwiftUI

/// The 「AI 教练」 tab before a run (COCH-35), in the spirit of minimal running apps: one big
/// breathing 「开始跑步」 button in the middle and a single quiet status line under it. Choosing a
/// coach, past runs and settings sit as small buttons in the corners; the voice controls only
/// appear while the coach is actually on the line.
struct CoachHomeView<Records: View>: View {
    let voice: VoiceVisualState
    let isConfigured: Bool
    /// The chosen coach's name, e.g. 「林教练」; never a model name.
    let coachName: String
    /// Starting a run also brings the coach (spec 7.6).
    var coachJoinsWorkouts = true
    let lastError: String?
    /// No Apple Watch paired with this iPhone (COCH-54): 「开始跑步」 stays enabled and brings the
    /// coach; this quiet line says recording a run needs the watch.
    var noWatchHint: String? = nil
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
                if let noWatchHint, !isStartingWatch {
                    Label(noWatchHint, systemImage: "applewatch.slash")
                        .font(.footnote)
                        .foregroundStyle(Theme.tertiaryText)
                        .multilineTextAlignment(.center)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.top, 10)
                        .padding(.horizontal, 32)
                }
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
                    Text("换教练")
                        .font(.footnote.weight(.semibold))
                }
                .foregroundStyle(.white.opacity(0.9))
                .padding(.horizontal, 12)
                .frame(height: 34)
                .background(.white.opacity(0.10), in: Capsule())
                .overlay(Capsule().stroke(.white.opacity(0.08), lineWidth: 0.5))
            }
            .buttonStyle(.plain)
            .accessibilityHint("当前是\(coachName)")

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
                Text("手表照常记录 · 登录后教练陪跑")
                    .foregroundStyle(Theme.secondaryText)
            } else if voice.isActive {
                HStack(spacing: 6) {
                    Circle().fill(voice.color).frame(width: 6, height: 6)
                    Text("\(coachName) · \(voice.label)")
                }
                .foregroundStyle(Theme.secondaryText)
            } else {
                Text(coachJoinsWorkouts ? "\(coachName)陪跑 · 开跑就接通" : "\(coachName)陪跑 · 需要时呼叫")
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

/// 「换教练」 (COCH-46): a bottom sheet of coach cards, each with its name, style, a line in its
/// own voice and how it coaches. The pick is remembered and applies the next time the coach
/// connects. Never a model, vendor or test line: CoachKit filters those out.
struct CoachPickerSheet: View {
    @Bindable var settings: AppSettings
    let catalog: CoachCatalog
    let isVoiceActive: Bool
    let onTalkNow: () -> Void
    let onOpenSettings: () -> Void
    @Environment(\.dismiss) private var dismiss

    private var selectedID: String {
        CoachChoice.selected(saved: settings.voiceProvider, in: catalog.choices).id
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    if settings.isConfigured {
                        Text("选一位陪你跑的教练")
                            .font(.subheadline)
                            .foregroundStyle(Theme.secondaryText)
                            .padding(.horizontal, 4)
                        ForEach(Array(catalog.choices.enumerated()), id: \.element.id) { index, choice in
                            CoachCard(choice: choice, index: index, isSelected: choice.id == selectedID) {
                                diag("phone-ui", "coach chosen")
                                withAnimation(.spring(duration: 0.3)) { settings.voiceProvider = choice.id }
                            }
                        }
                        if catalog.isLoading, catalog.choices.count <= 1 {
                            HStack(spacing: 10) {
                                ProgressView()
                                Text("正在请教练们就位…")
                                    .font(.footnote)
                                    .foregroundStyle(Theme.secondaryText)
                            }
                            .padding(.horizontal, 4)
                        }
                        Text(isVoiceActive ? "换教练后，下次接通时生效。" : "换好后，开始跑步时就由这位教练陪你。")
                            .font(.footnote)
                            .foregroundStyle(Theme.tertiaryText)
                            .padding(.horizontal, 4)
                        if !isVoiceActive {
                            Button {
                                dismiss()
                                onTalkNow()
                            } label: {
                                Label("现在和教练聊聊", systemImage: "waveform")
                                    .font(.body.weight(.semibold))
                                    .frame(maxWidth: .infinity, minHeight: 48)
                                    .background(.white.opacity(0.08), in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                            }
                            .buttonStyle(.plain)
                            .foregroundStyle(Theme.accent)
                            .padding(.top, 6)
                            Text("不跑步也能聊：问问训练安排，或者说说今天的状态。")
                                .font(.caption)
                                .foregroundStyle(Theme.tertiaryText)
                                .padding(.horizontal, 4)
                        }
                    } else {
                        VStack(spacing: 14) {
                            Text("登录后，就能选择陪你跑的教练。")
                                .foregroundStyle(Theme.secondaryText)
                            Button("去登录") {
                                // asks for Settings once this sheet has gone (the parent's onDismiss)
                                onOpenSettings()
                                dismiss()
                            }
                            .font(.body.weight(.semibold))
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.top, 40)
                    }
                }
                .padding(.horizontal, 18)
                .padding(.bottom, 24)
            }
            .background(Theme.canvas)
            .navigationTitle("换教练")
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
        .presentationBackground(Theme.canvas)
        .tint(Theme.accent)
        .preferredColorScheme(.dark)
        .task { catalog.refresh(settings) }
    }
}

/// One coach: a monogram, the name and style, a line in its voice, and how it coaches.
private struct CoachCard: View {
    let choice: CoachChoice
    let index: Int
    let isSelected: Bool
    let onSelect: () -> Void

    /// Each coach keeps its own color, by position in the server's list.
    private static let palette: [(Color, Color)] = [
        (Theme.accent, Color(hex: 0x4BE37A)),
        (Theme.orange, Theme.red),
        (Theme.teal, Theme.blue),
        (Theme.yellow, Theme.orange),
        (Theme.pink, Color(hex: 0xBF5AF2)),
    ]

    private var colors: (Color, Color) { Self.palette[index % Self.palette.count] }

    var body: some View {
        Button(action: onSelect) {
            HStack(alignment: .top, spacing: 14) {
                Text(String(choice.name.prefix(1)))
                    .font(.system(size: 22, weight: .heavy, design: .rounded))
                    .foregroundStyle(.black)
                    .frame(width: 48, height: 48)
                    .background(
                        LinearGradient(colors: [colors.0, colors.1], startPoint: .topLeading, endPoint: .bottomTrailing),
                        in: Circle()
                    )
                VStack(alignment: .leading, spacing: 6) {
                    HStack(spacing: 8) {
                        Text(choice.name)
                            .font(.headline)
                            .foregroundStyle(.white)
                        if !choice.style.isEmpty {
                            Text(choice.style)
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(colors.0)
                                .padding(.horizontal, 8)
                                .padding(.vertical, 3)
                                .background(colors.0.opacity(0.14), in: Capsule())
                        }
                        if choice.isDefault, !choice.tagline.isEmpty {
                            Text("推荐")
                                .font(.caption2.weight(.semibold))
                                .foregroundStyle(Theme.secondaryText)
                        }
                    }
                    if !choice.tagline.isEmpty {
                        Text("「\(choice.tagline)」")
                            .font(.subheadline.weight(.medium))
                            .foregroundStyle(.white.opacity(0.9))
                    }
                    Text(choice.detail)
                        .font(.caption)
                        .foregroundStyle(Theme.secondaryText)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
                Image(systemName: isSelected ? "checkmark.circle.fill" : "circle")
                    .font(.title3)
                    .foregroundStyle(isSelected ? Theme.accent : Theme.tertiaryText)
                    .contentTransition(.symbolEffect(.replace))
            }
            .padding(16)
            .background(
                RoundedRectangle(cornerRadius: 20, style: .continuous)
                    .fill(isSelected ? colors.0.opacity(0.10) : Theme.surface)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 20, style: .continuous)
                    .strokeBorder(isSelected ? colors.0.opacity(0.8) : .white.opacity(0.06), lineWidth: isSelected ? 1.5 : 1)
            )
            .contentShape(RoundedRectangle(cornerRadius: 20, style: .continuous))
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(isSelected ? [.isButton, .isSelected] : .isButton)
    }
}
