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
        let originJS = Self.originLiteral(origin)
        let invite = jsStringLiteral(inviteCode.trimmedForSettings)
        let athlete = jsStringLiteral(athleteID)
        return """
        (function () {
          if (window.location.origin !== \(originJS)) { return; }
          Object.defineProperty(window, "__COACHW_AUTH__", {
            value: Object.freeze({ inviteCode: \(invite), athleteId: \(athlete) }),
            writable: false, configurable: false, enumerable: false
          });
        })();
        """
    }

    /// The sign-in for `credentials` (COCH-41). Signed in with Apple:
    /// `window.__COACHW_AUTH__ = { accessToken, athleteId }`, left replaceable so a refreshed token
    /// can follow (`setAuthScript`); an athlete who has not signed in keeps the frozen
    /// `{ inviteCode, athleteId }` of `authScript(inviteCode:athleteID:origin:)`. Nil without any.
    public static func authScript(credentials: AuthCredentials, origin: URL) -> String? {
        switch credentials {
        case .bearer(let token, let athlete):
            let originJS = originLiteral(origin)
            return """
            (function () {
              if (window.location.origin !== \(originJS)) { return; }
              Object.defineProperty(window, "__COACHW_AUTH__", {
                value: Object.freeze({ accessToken: \(jsStringLiteral(token)), athleteId: \(jsStringLiteral(athlete)) }),
                writable: true, configurable: true, enumerable: false
              });
            })();
            """
        case .legacy(let legacy):
            return authScript(inviteCode: legacy.inviteCode, athleteID: legacy.athleteID, origin: origin)
        case .none:
            return nil
        }
    }

    /// The event fired on `window` when the app hands an open page a refreshed sign-in.
    public static let authEvent = "coachw:auth"

    /// JavaScript to run on an open page after the access token was refreshed: replaces
    /// `window.__COACHW_AUTH__`, then calls `window.__COACHW_SET_AUTH__` when the page defines it
    /// and otherwise fires `coachw:auth` (never both, so a page listening to both hears it once).
    /// The page keeps going without a reload.
    public static func setAuthScript(accessToken: String, athleteID: String, origin: URL) -> String {
        let originJS = originLiteral(origin)
        return """
        (function () {
          if (window.location.origin !== \(originJS)) { return; }
          var auth = Object.freeze({ accessToken: \(jsStringLiteral(accessToken)), athleteId: \(jsStringLiteral(athleteID)) });
          try {
            Object.defineProperty(window, "__COACHW_AUTH__", { value: auth, writable: true, configurable: true, enumerable: false });
          } catch (e) {}
          if (typeof window.__COACHW_SET_AUTH__ === "function") {
            window.__COACHW_SET_AUTH__(auth);
          } else {
            window.dispatchEvent(new CustomEvent(\(jsStringLiteral(authEvent)), { detail: auth }));
          }
        })();
        """
    }

    /// The event fired on `window` when the app hands the page newer cached data.
    public static let bootDataEvent = "coachw:boot-data"

    /// JavaScript for a document-start `WKUserScript` that puts the cached dashboard
    /// (`GET /v1/me/dashboard?year=all`, COCH-35) at `window.__COACHW_BOOT_DATA__`, only when the
    /// page is on the expected origin, so the page can draw at once and refresh behind it.
    /// Returns nil when `json` is not a JSON object.
    public static func bootDataScript(json: Data, origin: URL) -> String? {
        prepareBootData(json: json, origin: origin)?.bootScript
    }

    /// JavaScript to run on an already loaded page when fresher data arrives: replaces
    /// `window.__COACHW_BOOT_DATA__` and fires `coachw:boot-data` with the data as `detail`.
    public static func bootDataUpdateScript(json: Data, origin: URL) -> String? {
        prepareBootData(json: json, origin: origin)?.updateScript
    }

    /// Both boot-data scripts for one dashboard, built together so the JSON is parsed, serialized
    /// and escaped once. Meant to be made off the main thread; installing them is then plain
    /// string work.
    public struct PreparedBootData: Equatable, Sendable {
        /// For a document-start `WKUserScript`.
        public let bootScript: String
        /// For `evaluateJavaScript` on a page that is already open.
        public let updateScript: String
    }

    /// Nil when `json` is not a JSON object.
    public static func prepareBootData(json: Data, origin: URL) -> PreparedBootData? {
        guard let literal = jsJSONLiteral(json) else { return nil }
        let originJS = originLiteral(origin)
        return PreparedBootData(
            bootScript: """
            (function () {
              if (window.location.origin !== \(originJS)) { return; }
              window.__COACHW_BOOT_DATA__ = \(literal);
            })();
            """,
            updateScript: """
            (function () {
              if (window.location.origin !== \(originJS)) { return; }
              var data = \(literal);
              window.__COACHW_BOOT_DATA__ = data;
              window.dispatchEvent(new CustomEvent(\(jsStringLiteral(bootDataEvent)), { detail: data }));
            })();
            """
        )
    }

    static func originLiteral(_ origin: URL) -> String {
        jsStringLiteral(CoachSite.root(origin).absoluteString.trimmingSuffix("/"))
    }

    /// A JSON object re-serialized from its parsed form (so the input cannot smuggle anything
    /// that is not JSON) and escaped like `jsStringLiteral`: safe as a JavaScript expression and
    /// inside an HTML `<script>` element.
    static func jsJSONLiteral(_ json: Data) -> String? {
        guard let object = try? JSONSerialization.jsonObject(with: json),
              object is [String: Any],
              let data = try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
        else { return nil }
        return escapedForScript(String(decoding: data, as: UTF8.self))
    }

    /// Gives pages without the Web Share API a `navigator.share` that hands links to the app;
    /// a page that has it keeps its own. Only a link share goes through: files, or a share without
    /// a `url`, are rejected so the page falls back to `coachwShare` PNGs or a download instead of
    /// the app sharing the dashboard's own address.
    /// The viewport the embedded dashboard is locked to: no pinch or double-tap zoom.
    public static let lockedViewport = "width=device-width, initial-scale=1.0, minimum-scale=1.0, maximum-scale=1.0, user-scalable=no, viewport-fit=cover"

    /// JavaScript for a document-start `WKUserScript` that makes the page feel like part of the
    /// app rather than a web page (COCH-35): the viewport is locked to scale 1, text cannot be
    /// selected (form fields still can), long presses show no callout, and pinch / double-tap
    /// zoom are swallowed. Ordinary vertical scrolling and horizontal poster carousels still work
    /// (`touch-action: manipulation` keeps panning and only drops double-tap zoom).
    public static let appFeelScript = """
    (function () {
      var css = "html, body { -webkit-user-select: none; user-select: none; -webkit-touch-callout: none;"
        + " -webkit-tap-highlight-color: transparent; -webkit-text-size-adjust: 100%; touch-action: manipulation; }"
        + " input, textarea, select, [contenteditable], [contenteditable] * { -webkit-user-select: text; user-select: text; }"
        + " img, a { -webkit-user-drag: none; -webkit-touch-callout: none; }";
      var style = document.createElement("style");
      style.textContent = css;
      (document.head || document.documentElement).appendChild(style);
      var content = \(jsStringLiteral(lockedViewport));
      function lockViewport() {
        var head = document.head || document.documentElement;
        var metas = document.querySelectorAll('meta[name="viewport"]');
        var meta = metas[0];
        for (var i = 1; i < metas.length; i++) { metas[i].parentNode.removeChild(metas[i]); }
        if (!meta) { meta = document.createElement("meta"); meta.name = "viewport"; head.appendChild(meta); }
        if (meta.content !== content) { meta.content = content; }
      }
      lockViewport();
      document.addEventListener("DOMContentLoaded", lockViewport);
      ["gesturestart", "gesturechange", "gestureend"].forEach(function (name) {
        document.addEventListener(name, function (event) { event.preventDefault(); }, { passive: false });
      });
      document.addEventListener("touchmove", function (event) {
        if (event.touches && event.touches.length > 1) { event.preventDefault(); }
      }, { passive: false });
    })();
    """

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
        return escapedForScript(String(decoding: data, as: UTF8.self))
    }

    /// Escapes the characters that could end an HTML `<script>` element or a JavaScript line in
    /// JSON text; all of them only ever appear inside JSON strings, where `\uXXXX` means the same.
    static func escapedForScript(_ json: String) -> String {
        var text = json
        for (raw, escaped) in [("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), ("\u{2028}", "\\u2028"), ("\u{2029}", "\\u2029")] {
            text = text.replacingOccurrences(of: raw, with: escaped)
        }
        return text
    }
}

/// When fresher boot data reaches an open page (COCH-35). A page that has not finished its first
/// load may already have run its document-start scripts with older data, so the update waits and
/// goes out once the load finishes; only the newest one is kept.
/// Also holds a refreshed sign-in (`setAuthScript`) that arrived while the page was loading.
public struct BootDataDelivery: Equatable, Sendable {
    public private(set) var hasShown = false
    public private(set) var pending: String?

    public init() {}

    /// New data arrived: the script to run now, or nil when it has to wait for the page.
    public mutating func update(_ script: String) -> String? {
        if hasShown { return script }
        pending = script
        return nil
    }

    /// The page finished loading: the waiting update to run, if any.
    public mutating func pageLoaded() -> String? {
        hasShown = true
        defer { pending = nil }
        return pending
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
