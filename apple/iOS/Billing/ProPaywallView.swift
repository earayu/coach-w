import CoachKit
import StoreKit
import SwiftUI

/// The Pro page (COCH-46), quiet and honest, and complete for App Store Guideline 3.1.2: what is
/// free forever, what Pro adds, each plan's localized price and period, the auto-renewal terms,
/// 「恢复购买」, and the privacy policy and terms of use.
///
/// Opened from Settings → 「会员与语音额度」, or once, gently, when today's free voice minutes are
/// used up (`reason: .quotaUsedUp`).
struct ProPaywallView: View {
    enum Reason {
        case settings
        case quotaUsedUp
    }

    var reason: Reason = .settings
    private let billing = Billing.shared
    let settings: AppSettings
    @Environment(\.dismiss) private var dismiss

    @State private var selectedID: String = ProPlan.preferred.productID
    @State private var showManage = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 22) {
                    header
                    if let entitlement = billing.entitlement { quotaCard(entitlement) }
                    freeCard
                    proCard
                    if billing.isPro {
                        memberCard
                    } else {
                        plans
                    }
                    statusLine
                    legal
                }
                .padding(.horizontal, 20)
                .padding(.top, 8)
                .padding(.bottom, 28)
            }
            .scrollContentBackground(.hidden)
            .background(backdrop)
            .navigationTitle("会员与语音额度")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { dismiss() }
                }
            }
            .safeAreaInset(edge: .bottom) {
                if !billing.isPro { purchaseBar }
            }
        }
        .tint(Theme.accent)
        .preferredColorScheme(.dark)
        .manageSubscriptionsSheet(isPresented: $showManage)
        .task {
            await billing.loadProducts()
            await billing.refreshEntitlement()
        }
        .onChange(of: billing.isPro) { _, pro in
            if pro { diag("billing", "pro unlocked on the paywall") }
        }
    }

    // MARK: Header

    private var backdrop: some View {
        ZStack {
            Theme.canvas
            RadialGradient(
                colors: [Theme.accent.opacity(0.16), .clear],
                center: .init(x: 0.5, y: 0.05), startRadius: 10, endRadius: 380
            )
        }
        .ignoresSafeArea()
    }

    private var header: some View {
        VStack(spacing: 12) {
            Image(systemName: "waveform.circle.fill")
                .font(.system(size: 54, weight: .semibold))
                .symbolRenderingMode(.palette)
                .foregroundStyle(.black, Theme.accent)
                .padding(.top, 8)
            Text(billing.isPro ? "你已是 coach-w Pro" : "coach-w Pro")
                .font(.system(size: 28, weight: .bold, design: .rounded))
            Text(reason == .quotaUsedUp && !billing.isPro
                 ? "今天的免费语音陪跑用完了，手表照常记录这次跑步。想让教练多陪一会儿，可以升级 Pro。"
                 : "让 AI 教练每天陪你跑得更久")
                .font(.subheadline)
                .foregroundStyle(Theme.secondaryText)
                .multilineTextAlignment(.center)
        }
    }

    // MARK: Value

    private func quotaCard(_ entitlement: Entitlement) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("今日语音陪跑")
                    .font(.subheadline.weight(.semibold))
                Spacer()
                Text(entitlement.isPro ? "Pro" : "免费体验")
                    .font(.caption.weight(.bold))
                    .foregroundStyle(entitlement.isPro ? .black : .white)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(entitlement.isPro ? Theme.accent : .white.opacity(0.14), in: Capsule())
            }
            ProgressView(value: entitlement.usedFraction)
                .tint(entitlement.remainingVoiceMinutes > 0 ? Theme.accent : Theme.orange)
            Text("还剩 \(entitlement.remainingWholeMinutes) 分钟 · 每天 \(entitlement.dailyVoiceMinutes) 分钟")
                .font(.footnote)
                .foregroundStyle(Theme.secondaryText)
        }
        .padding(16)
        .background(Theme.surface, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
    }

    private var freeCard: some View {
        benefitCard(
            title: "永久免费",
            tint: Theme.teal,
            items: [
                ("figure.run", "跑步数据与统计"),
                ("map", "地图轨迹"),
                ("square.grid.3x3.fill", "年度热力图"),
                ("photo", "高清分享海报"),
                ("waveform", "每天免费体验 AI 语音陪跑"),
            ]
        )
    }

    private var proCard: some View {
        benefitCard(
            title: "Pro 解锁",
            tint: Theme.accent,
            items: [
                ("timer", "每天长时 AI 实时语音陪跑"),
                ("person.2.wave.2.fill", "四位风格教练，长时间换着陪你跑"),
                ("bubble.left.and.text.bubble.right", "跑前跑后都能和教练多聊一会儿"),
            ]
        )
    }

    private func benefitCard(title: String, tint: Color, items: [(String, String)]) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(title)
                .font(.headline)
                .foregroundStyle(tint)
            ForEach(items, id: \.1) { symbol, text in
                HStack(spacing: 12) {
                    Image(systemName: symbol)
                        .font(.system(size: 15, weight: .semibold))
                        .foregroundStyle(tint)
                        .frame(width: 22)
                    Text(text)
                        .font(.subheadline)
                    Spacer(minLength: 0)
                }
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.surface, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 18, style: .continuous)
                .strokeBorder(tint.opacity(0.22), lineWidth: 1)
        )
    }

    // MARK: Plans

    @ViewBuilder
    private var plans: some View {
        if billing.products.isEmpty {
            HStack(spacing: 10) {
                if billing.machine.phase == .loadingProducts { ProgressView() }
                Text(billing.machine.phase == .loadingProducts ? "正在读取价格…" : "暂时读不到价格，稍后再试")
                    .font(.footnote)
                    .foregroundStyle(Theme.secondaryText)
            }
            .frame(maxWidth: .infinity, minHeight: 72)
        } else {
            VStack(spacing: 12) {
                ForEach(billing.products, id: \.id) { product in
                    planRow(product)
                }
                if let product = selectedProduct {
                    Text(renewalTerms(for: product))
                        .font(.caption2)
                        .foregroundStyle(Theme.tertiaryText)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    private func planRow(_ product: Product) -> some View {
        let plan = ProPlan(rawValue: product.id)
        let isSelected = selectedID == product.id
        return Button {
            selectedID = product.id
        } label: {
            HStack(spacing: 14) {
                Image(systemName: isSelected ? "checkmark.circle.fill" : "circle")
                    .font(.title3)
                    .foregroundStyle(isSelected ? Theme.accent : Theme.tertiaryText)
                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 6) {
                        Text(plan?.title ?? product.displayName)
                            .font(.body.weight(.semibold))
                        if plan == .yearly, let saving = yearlySaving {
                            Text(saving)
                                .font(.caption2.weight(.bold))
                                .foregroundStyle(.black)
                                .padding(.horizontal, 6)
                                .padding(.vertical, 2)
                                .background(Theme.accent, in: Capsule())
                        }
                    }
                    if let trial = trialText(product) {
                        Text(trial)
                            .font(.caption)
                            .foregroundStyle(Theme.accent)
                    } else if plan == .yearly, let monthly = perMonth(product) {
                        Text("约 \(monthly)/月")
                            .font(.caption)
                            .foregroundStyle(Theme.secondaryText)
                    }
                }
                Spacer()
                VStack(alignment: .trailing, spacing: 2) {
                    Text(product.displayPrice)
                        .font(.title3.weight(.bold))
                    Text(plan.map { "\($0.periodText)自动续期" } ?? "自动续期")
                        .font(.caption2)
                        .foregroundStyle(Theme.secondaryText)
                }
            }
            .padding(16)
            .background(Theme.surface, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 18, style: .continuous)
                    .strokeBorder(isSelected ? Theme.accent : .white.opacity(0.08), lineWidth: isSelected ? 1.5 : 1)
            )
            .contentShape(RoundedRectangle(cornerRadius: 18, style: .continuous))
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }

    private var purchaseBar: some View {
        VStack(spacing: 10) {
            if !settings.isSignedIn {
                Text("请先在设置里用 Apple 账号登录，会员会跟着你的账号走")
                    .font(.footnote)
                    .foregroundStyle(Theme.orange)
                    .multilineTextAlignment(.center)
            }
            Button {
                guard let product = selectedProduct else { return }
                Task { await billing.purchase(product) }
            } label: {
                HStack(spacing: 8) {
                    if isPurchasing { ProgressView().tint(.black) }
                    Text(purchaseTitle)
                        .font(.headline)
                }
                .foregroundStyle(.black)
                .frame(maxWidth: .infinity, minHeight: 52)
                .background(Theme.accent, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
            }
            .buttonStyle(.plain)
            .disabled(selectedProduct == nil || billing.machine.isBusy || !settings.isSignedIn)
            .opacity(selectedProduct == nil || !settings.isSignedIn ? 0.5 : 1)
        }
        .padding(.horizontal, 20)
        .padding(.top, 10)
        .padding(.bottom, 8)
        .background(.ultraThinMaterial)
    }

    private var memberCard: some View {
        VStack(spacing: 12) {
            Label("Pro 会员已生效", systemImage: "checkmark.seal.fill")
                .font(.headline)
                .foregroundStyle(Theme.accent)
            if let date = billing.entitlement?.expiresDate {
                Text(PaywallTerms.period(endsOn: date.formatted(date: .long, time: .omitted), willAutoRenew: billing.willAutoRenew))
                    .font(.footnote)
                    .foregroundStyle(Theme.secondaryText)
                    .multilineTextAlignment(.center)
            }
            Button("管理订阅") { showManage = true }
                .font(.subheadline.weight(.semibold))
        }
        .padding(18)
        .frame(maxWidth: .infinity)
        .background(Theme.surface, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
    }

    // MARK: Status and legal

    @ViewBuilder
    private var statusLine: some View {
        if let failure = billing.machine.failure {
            Text(failure.message)
                .font(.footnote)
                .foregroundStyle(failure == .syncDeferred ? Theme.secondaryText : Theme.orange)
                .multilineTextAlignment(.center)
                .onTapGesture { billing.dismissError() }
        } else if billing.hasLocalSubscription {
            Text("已检测到这个 Apple ID 的订阅，正在等待同步到你的账号，同步后会员才会生效")
                .font(.footnote)
                .foregroundStyle(Theme.secondaryText)
                .multilineTextAlignment(.center)
        } else if billing.machine.phase == .pending {
            Text("购买正在等待确认（例如家长批准），通过后会自动生效")
                .font(.footnote)
                .foregroundStyle(Theme.secondaryText)
                .multilineTextAlignment(.center)
        }
    }

    /// Guideline 3.1.2: 「恢复购买」, the privacy policy and the terms of service (the EULA) side by
    /// side, each a real tap target; stacked instead when large text would not fit one line.
    private var legal: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 0) {
                restoreButton.frame(maxWidth: .infinity)
                legalDivider
                privacyLink.frame(maxWidth: .infinity)
                legalDivider
                termsLink.frame(maxWidth: .infinity)
            }
            VStack(spacing: 14) {
                restoreButton
                privacyLink
                termsLink
            }
        }
        .font(.footnote.weight(.semibold))
        .lineLimit(1)
        .padding(.vertical, 6)
        .padding(.top, 2)
    }

    private var restoreButton: some View {
        Button {
            Task { await billing.restore() }
        } label: {
            HStack(spacing: 6) {
                if billing.machine.phase == .restoring { ProgressView().controlSize(.small) }
                Text("恢复购买")
            }
            .fixedSize()
            .frame(minHeight: 44)
        }
        .disabled(billing.machine.isBusy)
    }

    private var privacyLink: some View {
        Link(destination: LegalLinks.privacyPolicy) {
            Text("隐私政策").fixedSize().frame(minHeight: 44)
        }
        .accessibilityHint("在浏览器中打开")
    }

    private var termsLink: some View {
        Link(destination: LegalLinks.termsOfUse) {
            Text("服务条款（EULA）").fixedSize().frame(minHeight: 44)
        }
        .accessibilityLabel("服务条款")
        .accessibilityHint("在浏览器中打开")
    }

    private var legalDivider: some View {
        Rectangle()
            .fill(Theme.tertiaryText.opacity(0.5))
            .frame(width: 1, height: 14)
    }

    // MARK: Text

    private var selectedProduct: Product? {
        billing.products.first { $0.id == selectedID } ?? billing.products.first
    }

    private var isPurchasing: Bool {
        switch billing.machine.phase {
        case .purchasing, .syncing: true
        default: false
        }
    }

    private var purchaseTitle: String {
        switch billing.machine.phase {
        case .purchasing: return "正在购买…"
        case .syncing: return "正在开通…"
        default:
            guard let product = selectedProduct else { return "订阅 Pro" }
            if trialText(product) != nil { return "开始免费试用" }
            return "订阅 \(ProPlan(rawValue: product.id)?.title ?? "Pro") · \(product.displayPrice)"
        }
    }

    /// Guideline 3.1.2: the price, the period, that it renews, how to cancel; a trial only
    /// when this Apple ID is eligible for it.
    private func renewalTerms(for product: Product) -> String {
        let period = String((ProPlan(rawValue: product.id)?.periodText ?? "每期").dropFirst())
        return PaywallTerms.renewal(
            price: product.displayPrice, period: period, trial: freeTrialOffer(product),
            trialEligible: billing.introEligibility[product.id]
        )
    }

    /// The trial label, only when the App Store said this Apple ID can take it.
    private func trialText(_ product: Product) -> String? {
        guard let offer = freeTrialOffer(product),
              PaywallTerms.showsTrial(hasFreeTrialOffer: true, eligible: billing.introEligibility[product.id])
        else { return nil }
        return offer
    }

    /// e.g. 「免费试用 1 周」 when the plan has a free-trial intro offer, eligible or not.
    private func freeTrialOffer(_ product: Product) -> String? {
        guard let offer = product.subscription?.introductoryOffer, offer.paymentMode == .freeTrial else { return nil }
        return "免费试用 \(Self.periodText(offer.period))"
    }

    private static func periodText(_ period: Product.SubscriptionPeriod) -> String {
        let n = period.value
        switch period.unit {
        case .day: return n == 7 ? "1 周" : "\(n) 天"
        case .week: return "\(n) 周"
        case .month: return "\(n) 个月"
        case .year: return "\(n) 年"
        @unknown default: return "\(n) 期"
        }
    }

    private func perMonth(_ product: Product) -> String? {
        guard ProPlan(rawValue: product.id) == .yearly else { return nil }
        return (product.price / 12).formatted(product.priceFormatStyle)
    }

    /// e.g. 「省 41%」 next to the yearly plan, when both prices are known.
    private var yearlySaving: String? {
        guard let yearly = billing.products.first(where: { $0.id == ProPlan.yearly.productID }),
              let monthly = billing.products.first(where: { $0.id == ProPlan.monthly.productID }),
              monthly.price > 0
        else { return nil }
        let full = monthly.price * 12
        guard full > yearly.price else { return nil }
        let percent = NSDecimalNumber(decimal: (full - yearly.price) / full * 100).intValue
        return percent >= 5 ? "省 \(percent)%" : nil
    }
}
