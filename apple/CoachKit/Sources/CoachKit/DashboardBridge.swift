import Foundation

/// The contract between the app's embedded dashboard and the web page (COCH-27, COCH-29).
///
/// - Sign-in: a user script at document start sets `window.__COACHW_AUTH__ = { inviteCode, athleteId }`,
///   only when the page is on the expected origin. Credentials never go into the URL.
/// - Sharing: the page posts `{ type: "png", dataUrl: "data:image/png;base64,..." }` or
///   `{ type: "url", url: "https://..." }` to the `coachwShare` message handler; the app opens the
///   system share sheet.
public enum DashboardBridge {
    public static let shareHandlerName = "coachwShare"
    /// A poster is a few MB at most; anything bigger is refused rather than decoded.
    public static let maxImageBytes = 15 * 1024 * 1024

    /// JavaScript for a document-start `WKUserScript`. Values are embedded as JSON string
    /// literals with `<`, `>`, `&`, U+2028 and U+2029 escaped, so no value can end the string,
    /// the statement or an enclosing `<script>` element.
    public static func authScript(inviteCode: String, athleteID: String, origin: URL) -> String {
        let originLiteral = jsStringLiteral(CoachSite.root(origin).absoluteString.trimmingSuffix("/"))
        let invite = jsStringLiteral(inviteCode.trimmedForSettings)
        let athlete = jsStringLiteral(athleteID)
        return """
        (function () {
          if (window.location.origin !== \(originLiteral)) { return; }
          Object.defineProperty(window, "__COACHW_AUTH__", {
            value: Object.freeze({ inviteCode: \(invite), athleteId: \(athlete) }),
            writable: false, configurable: false, enumerable: false
          });
        })();
        """
    }

    /// Gives pages without the Web Share API a `navigator.share` that hands links to the app;
    /// a page that has it keeps its own. Only a link share goes through: files, or a share without
    /// a `url`, are rejected so the page falls back to `coachwShare` PNGs or a download instead of
    /// the app sharing the dashboard's own address.
    public static let shareFallbackScript = """
    (function () {
      if (typeof navigator.share === "function") { return; }
      var handler = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.\(shareHandlerName);
      if (!handler) { return; }
      navigator.share = function (data) {
        var hasFiles = !!(data && data.files && data.files.length);
        if (!data || !data.url || hasFiles) {
          return Promise.reject(new TypeError("unsupported share payload"));
        }
        handler.postMessage({ type: "url", url: String(data.url) });
        return Promise.resolve();
      };
    })();
    """

    /// A JSON string literal that is also safe inside HTML and as a JavaScript expression.
    static func jsStringLiteral(_ value: String) -> String {
        // a lone string fragment always encodes
        let data = (try? JSONSerialization.data(withJSONObject: value, options: [.fragmentsAllowed])) ?? Data("\"\"".utf8)
        var text = String(decoding: data, as: UTF8.self)
        for (raw, escaped) in [("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), ("\u{2028}", "\\u2028"), ("\u{2029}", "\\u2029")] {
            text = text.replacingOccurrences(of: raw, with: escaped)
        }
        return text
    }
}

/// What the page asked the app to share.
public enum SharePayload: Equatable, Sendable {
    case png(Data)
    case url(URL)

    public enum Problem: Error, Equatable, Sendable {
        case notAnObject
        case unknownType
        case badImage
        case imageTooLarge
        case badURL
    }

    /// Reads a `WKScriptMessage.body` (a dictionary for a posted JS object).
    public static func parse(_ body: Any) throws -> SharePayload {
        guard let object = body as? [String: Any] else { throw Problem.notAnObject }
        switch object["type"] as? String {
        case "png":
            guard let dataURL = object["dataUrl"] as? String else { throw Problem.badImage }
            return .png(try pngData(fromDataURL: dataURL))
        case "url":
            guard let raw = object["url"] as? String, let url = shareableURL(raw) else { throw Problem.badURL }
            return .url(url)
        default:
            throw Problem.unknownType
        }
    }

    /// The bytes of a base64 `data:image/png` URL, checked to really be a PNG.
    public static func pngData(fromDataURL dataURL: String) throws -> Data {
        let prefix = "data:image/png;base64,"
        guard dataURL.count > prefix.count, dataURL.prefix(prefix.count).lowercased() == prefix else {
            throw Problem.badImage
        }
        let encoded = dataURL.dropFirst(prefix.count)
        // base64 grows data by 4/3: refuse before decoding
        guard encoded.utf8.count <= DashboardBridge.maxImageBytes / 3 * 4 + 4 else { throw Problem.imageTooLarge }
        guard let data = Data(base64Encoded: String(encoded), options: .ignoreUnknownCharacters),
              data.starts(with: [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])
        else { throw Problem.badImage }
        return data
    }

    /// Only web links are shared: no `javascript:`, `file:` or app schemes from the page.
    static func shareableURL(_ raw: String) -> URL? {
        guard let url = URL(string: raw.trimmingCharacters(in: .whitespacesAndNewlines)),
              let scheme = url.scheme?.lowercased(), scheme == "https" || scheme == "http",
              let host = url.host, !host.isEmpty
        else { return nil }
        return url
    }
}

extension String {
    func trimmingSuffix(_ suffix: String) -> String {
        hasSuffix(suffix) ? String(dropLast(suffix.count)) : self
    }
}
