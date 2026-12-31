import CoachKit
import SwiftUI

/// The first screen of a new install (COCH-41): one line, one button. No invite code, no server,
/// nothing technical; signing in with Apple is all it takes.
struct WelcomeView: View {
    let settings: AppSettings

    @State private var isWorking = false
    @State private var error: String?
    @State private var appeared = false

    var body: some View {
        ZStack {
            Theme.canvas.ignoresSafeArea()
            RadialGradient(
                colors: [Theme.accent.opacity(0.22), .clear],
                center: .init(x: 0.5, y: 0.28), startRadius: 10, endRadius: 360
            )
            .ignoresSafeArea()

            VStack(spacing: 0) {
                Spacer()
                Image(systemName: "figure.run")
                    .font(.system(size: 64, weight: .semibold))
                    .foregroundStyle(Theme.accent)
                    .frame(width: 128, height: 128)
                    .background(.white.opacity(0.06), in: Circle())
                    .overlay(Circle().strokeBorder(Theme.accent.opacity(0.35), lineWidth: 1))
                    .scaleEffect(appeared ? 1 : 0.85)
                    .opacity(appeared ? 1 : 0)
                    .padding(.bottom, 36)
                Text("每一步，都有人陪你跑")
                    .font(.system(size: 30, weight: .bold))
                    .multilineTextAlignment(.center)
                    .padding(.bottom, 12)
                Text("AI 教练在耳边陪练，每一次奔跑都被好好记住")
                    .font(.subheadline)
                    .foregroundStyle(Theme.secondaryText)
                    .multilineTextAlignment(.center)
                Spacer()
                Spacer()

                VStack(spacing: 14) {
                    if let error {
                        Text(error)
                            .font(.footnote)
                            .foregroundStyle(Theme.orange)
                            .multilineTextAlignment(.center)
                            .transition(.opacity)
                    }
                    AppleSignInButton(settings: settings, label: .continue, isWorking: $isWorking) { message in
                        withAnimation { error = message }
                    }
                    Text("登录即表示你同意我们保存你的跑步数据，用于统计与教练陪跑。你可以随时在设置里注销账号并删除全部数据。")
                        .font(.caption2)
                        .foregroundStyle(Theme.tertiaryText)
                        .multilineTextAlignment(.center)
                    Link(destination: LegalLinks.privacyPolicy) {
                        Text("隐私政策")
                            .font(.caption.weight(.semibold))
                            .underline()
                            .foregroundStyle(Theme.secondaryText)
                    }
                    .accessibilityHint("在浏览器中打开")
                }
                .padding(.bottom, 24)
            }
            .padding(.horizontal, 28)
        }
        .preferredColorScheme(.dark)
        .onAppear {
            withAnimation(.spring(duration: 0.8)) { appeared = true }
        }
    }
}
