import CoachKit
import SwiftUI
import UIKit

/// Something to hand to the system share sheet: a poster, a link, or a downloaded file.
struct ShareItem: Identifiable {
    let id = UUID()
    let items: [Any]

    init?(_ payload: SharePayload) {
        switch payload {
        case .png(let data):
            // a UIImage, not raw bytes, so 「存储图像」 and WeChat's image share both show up
            guard let image = UIImage(data: data) else { return nil }
            items = [image]
        case .url(let url):
            items = [url]
        }
    }

    init(url: URL) { items = [url] }

    init(image: UIImage) { items = [image] }
}

/// `UIActivityViewController` for SwiftUI sheets.
struct ActivityView: UIViewControllerRepresentable {
    let items: [Any]

    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: items, applicationActivities: nil)
    }

    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}

extension View {
    /// Presents the system share sheet whenever `item` is set.
    func shareSheet(_ item: Binding<ShareItem?>) -> some View {
        sheet(item: item) { share in
            ActivityView(items: share.items)
                .presentationDetents([.medium, .large])
                .ignoresSafeArea()
        }
    }
}
