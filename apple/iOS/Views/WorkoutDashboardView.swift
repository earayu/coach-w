import CoachKit
import SwiftUI

/// During a run (COCH-35): readable at a glance and nothing else. Three huge numbers (distance,
/// pace, heart rate), the time small on top, a quiet voice indicator that breathes while the
/// coach talks, and two controls at the bottom: pause / resume, and end, which has to be held so
/// a bump in a pocket never ends the run.
struct WorkoutDashboardView: View {
    let activity: WorkoutActivity
    let frame: MetricsFrame?
    let stats: FrameStats
    let isRunning: Bool
    /// The watch stopped the workout and is saving it: pause / resume no longer apply.
    var isFinishing = false
    let voice: VoiceVisualState
    let isConfigured: Bool
    let lastError: String?
    let onPause: () -> Void
    let onResume: () -> Void
    let onEnd: () -> Void
    let onConnectVoice: () -> Void
    let onToggleMute: () -> Void
    let onStopVoice: () -> Void
    let onOpenSettings: () -> Void

    private var paused: Bool { !isRunning || frame?.state == .paused }

    var body: some View {
        VStack(spacing: 0) {
            topBar
                .padding(.horizontal, 20)
                .padding(.top, 8)
            CoachVoiceIndicator(voice: voice, isConfigured: isConfigured, onConnect: onConnectVoice)
                .padding(.top, 14)
            Spacer(minLength: 12)
            metrics
            notices
                .padding(.top, 14)
                .padding(.horizontal, 24)
            Spacer(minLength: 12)
            controls
                .padding(.bottom, 12)
        }
        .frame(maxWidth: .infinity)
        .background(Theme.canvas.ignoresSafeArea())
    }

    // MARK: Top

    private var topBar: some View {
        HStack(alignment: .center) {
            VStack(alignment: .leading, spacing: 2) {
                Text(isFinishing ? "正在保存" : paused ? "已暂停" : activity.title)
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(paused || isFinishing ? Theme.yellow : Theme.secondaryText)
                // ticks on the phone between frames, so the clock never freezes on a stalled stream
                TimelineView(.periodic(from: .now, by: 1)) { context in
                    Text(Format.duration(isRunning ? frame?.elapsed(at: context.date) : frame?.elapsedS))
                        .font(Theme.numeral(26))
                        .foregroundStyle(Theme.time)
                }
            }
            Spacer()
            voiceButton
        }
    }

    /// Tap to mute; hold for the menu that also hangs the coach up.
    @ViewBuilder
    private var voiceButton: some View {
        if voice.isActive {
            Menu {
                Button(voice.isMuted ? "取消静音" : "静音", systemImage: voice.isMuted ? "mic.fill" : "mic.slash.fill", action: onToggleMute)
                    .disabled(!voice.isConnected)
                Button("让教练下线", systemImage: "phone.down.fill", role: .destructive, action: onStopVoice)
            } label: {
                Image(systemName: voice.isMuted ? "mic.slash.fill" : "mic.fill")
                    .font(.system(size: 16, weight: .semibold))
                    .foregroundStyle(voice.isMuted ? Theme.teal : .white)
                    .frame(width: 40, height: 40)
                    .background(.white.opacity(0.12), in: Circle())
            } primaryAction: {
                onToggleMute()
            }
            .accessibilityLabel(voice.isMuted ? "取消静音" : "静音")
        } else if !isConfigured {
            Button(action: onOpenSettings) {
                Image(systemName: "gearshape")
                    .font(.system(size: 16, weight: .semibold))
                    .foregroundStyle(Theme.orange)
                    .frame(width: 40, height: 40)
                    .background(.white.opacity(0.12), in: Circle())
            }
            .accessibilityLabel("设置教练")
        }
    }

    // MARK: Metrics

    private var metrics: some View {
        let bpm = frame?.hrBpm
        let zone = HeartRateZone.zone(for: bpm)
        return VStack(spacing: 22) {
            BigMetric(
                value: Format.distanceNumber(frame?.distanceM),
                unit: "公里",
                size: 104,
                color: .white,
                hasValue: frame?.distanceM != nil
            )
            HStack(alignment: .top, spacing: 0) {
                BigMetric(
                    value: Format.primarySpeedNumber(frame?.speedMps, readsAsPace: activity.readsSpeedAsPace),
                    unit: activity.readsSpeedAsPace ? "配速" : activity.speedUnit,
                    size: 52,
                    color: Theme.pace,
                    hasValue: frame?.speedMps != nil
                )
                .frame(maxWidth: .infinity)
                Rectangle()
                    .fill(.white.opacity(0.12))
                    .frame(width: 0.5, height: 64)
                BigMetric(
                    value: Format.number(bpm),
                    unit: zone.map { "心率 · \($0.title)" } ?? "心率",
                    size: 52,
                    color: zone?.color ?? Theme.heart,
                    hasValue: bpm != nil
                )
                .frame(maxWidth: .infinity)
            }
        }
        .padding(.horizontal, 16)
    }

    /// Only what needs the runner's attention: a stalled watch stream or an error.
    private var notices: some View {
        VStack(spacing: 6) {
            TimelineView(.periodic(from: .now, by: 1)) { context in
                if isRunning, let frame, frame.isStale(at: context.date) {
                    Label("手表数据中断 \(Int(frame.silence(at: context.date) ?? 0)) 秒，抬腕打开 coach-w 可恢复", systemImage: "applewatch.slash")
                        .foregroundStyle(Theme.orange)
                }
            }
            if let lastError {
                Text(lastError).foregroundStyle(Theme.orange)
            }
            if let detail = voice.detail {
                Text(detail).foregroundStyle(Theme.secondaryText)
            }
        }
        .font(.footnote)
        .multilineTextAlignment(.center)
    }

    // MARK: Controls

    private var controls: some View {
        HStack(spacing: 64) {
            Button {
                diag("phone-ui", "\(isRunning ? "pause" : "resume") tapped")
                (isRunning ? onPause : onResume)()
            } label: {
                ControlFace(
                    symbol: isFinishing ? "hourglass" : isRunning ? "pause.fill" : "play.fill",
                    title: isFinishing ? "正在保存" : isRunning ? "暂停" : "继续",
                    color: isRunning || isFinishing ? Theme.yellow : Theme.accent
                )
            }
            .buttonStyle(.plain)
            .disabled(isFinishing)

            HoldToEndButton(title: isFinishing ? "正在保存" : "长按结束") {
                diag("phone-ui", "end held")
                onEnd()
            }
            .disabled(isFinishing)
        }
        .frame(maxWidth: .infinity)
    }
}

/// A huge rounded number with a small label under it.
private struct BigMetric: View {
    let value: String
    let unit: String
    let size: CGFloat
    let color: Color
    let hasValue: Bool

    var body: some View {
        VStack(spacing: 2) {
            Text(value)
                .font(Theme.numeral(size, weight: .bold))
                .foregroundStyle(hasValue ? color : Theme.tertiaryText)
                .lineLimit(1)
                .minimumScaleFactor(0.5)
                .contentTransition(.numericText())
            Text(unit)
                .font(.footnote.weight(.semibold))
                .foregroundStyle(Theme.secondaryText)
        }
        .accessibilityElement(children: .combine)
    }
}

/// A tinted circle with a symbol and a caption under it.
private struct ControlFace: View {
    let symbol: String
    let title: String
    let color: Color

    var body: some View {
        VStack(spacing: 8) {
            Image(systemName: symbol)
                .font(.system(size: 28, weight: .bold))
                .foregroundStyle(color)
                .frame(width: 80, height: 80)
                .background(color.opacity(0.2), in: Circle())
            Text(title)
                .font(.footnote.weight(.medium))
                .foregroundStyle(.white)
        }
    }
}

/// Ends the run only after being held for `duration`, with a ring filling up meanwhile.
private struct HoldToEndButton: View {
    let title: String
    var duration: Double = 1.2
    let action: () -> Void

    @State private var progress: CGFloat = 0
    @State private var ended = 0
    @Environment(\.isEnabled) private var isEnabled

    var body: some View {
        VStack(spacing: 8) {
            ZStack {
                Circle().fill(Theme.red.opacity(0.2))
                Circle()
                    .trim(from: 0, to: progress)
                    .stroke(Theme.red, style: StrokeStyle(lineWidth: 5, lineCap: .round))
                    .rotationEffect(.degrees(-90))
                    .padding(2.5)
                Image(systemName: "stop.fill")
                    .font(.system(size: 26, weight: .bold))
                    .foregroundStyle(Theme.red)
            }
            .frame(width: 80, height: 80)
            .scaleEffect(progress > 0 ? 0.94 : 1)
            Text(progress > 0 ? "继续按住" : title)
                .font(.footnote.weight(.medium))
                .foregroundStyle(.white)
        }
        .opacity(isEnabled ? 1 : 0.5)
        .contentShape(Rectangle())
        // while saving, a hold neither fills the ring nor ends the run again
        .allowsHitTesting(isEnabled)
        .onLongPressGesture(minimumDuration: duration, maximumDistance: 50) {
            guard isEnabled else { return }
            ended += 1
            action()
        } onPressingChanged: { pressing in
            if pressing, isEnabled {
                withAnimation(.linear(duration: duration)) { progress = 1 }
            } else {
                withAnimation(.easeOut(duration: 0.2)) { progress = 0 }
            }
        }
        .sensoryFeedback(.success, trigger: ended)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("结束运动")
        .accessibilityHint("长按结束并保存")
        .accessibilityAddTraits(.isButton)
        .accessibilityAction(named: "结束并保存") { if isEnabled { action() } }
    }
}

/// The coach at a glance: ripples breathe out while the coach talks, a soft pulse while it
/// hears you, a still dot otherwise.
private struct CoachVoiceIndicator: View {
    let voice: VoiceVisualState
    let isConfigured: Bool
    let onConnect: () -> Void

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        if voice.isActive {
            HStack(spacing: 10) {
                ZStack {
                    if animating, !reduceMotion {
                        TimelineView(.animation) { context in
                            let t = context.date.timeIntervalSinceReferenceDate
                            ZStack {
                                ForEach(0..<2, id: \.self) { i in
                                    let phase = (t / 1.6 + Double(i) * 0.5).truncatingRemainder(dividingBy: 1)
                                    Circle()
                                        .stroke(voice.color, lineWidth: 1.5)
                                        .scaleEffect(1 + phase * 1.6)
                                        .opacity(1 - phase)
                                }
                            }
                        }
                    }
                    Circle().fill(voice.color)
                }
                .frame(width: 10, height: 10)
                .frame(width: 28, height: 28)
                Text(voice.label)
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(.white.opacity(0.9))
            }
            .padding(.horizontal, 14)
            .frame(height: 36)
            .background(.white.opacity(0.08), in: Capsule())
            .animation(.easeOut(duration: 0.2), value: voice.mode)
        } else if isConfigured {
            Button(action: onConnect) {
                Label("叫上教练", systemImage: "waveform")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(Theme.accent)
                    .padding(.horizontal, 14)
                    .frame(height: 36)
                    .background(Theme.accent.opacity(0.12), in: Capsule())
            }
            .buttonStyle(.plain)
        }
    }

    private var animating: Bool {
        voice.mode == .speaking || (voice.mode == .listening && voice.isUserSpeaking)
    }
}
