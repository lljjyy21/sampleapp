import Foundation

struct Site: Equatable {
    let host: String
    let port: Int
    let entry: URL

    init?(_ url: URL?, rootOnly: Bool = false) {
        guard let url = url,
              let parts = URLComponents(url: url, resolvingAgainstBaseURL: false),
              let scheme = parts.scheme?.lowercased(),
              parts.user == nil, parts.password == nil,
              let name = parts.host?.lowercased(), !name.isEmpty,
              let encodedHost = parts.percentEncodedHost,
              encodedHost.range(of: "%") == nil,
              name.unicodeScalars.allSatisfy({ CharacterSet(charactersIn:
                  "abcdefghijklmnopqrstuvwxyz0123456789.-:[]").contains($0) }),
              (1...65535).contains(parts.port ?? 443)
        else { return nil }
        #if DEBUG
        let localHTTP = scheme == "http" && ["localhost", "127.0.0.1"].contains(name)
        #else
        let localHTTP = false
        #endif
        guard scheme == "https" || localHTTP else { return nil }
        let defaultPort = scheme == "https" ? 443 : 80
        if rootOnly && (!(parts.percentEncodedPath.isEmpty || parts.percentEncodedPath == "/")
            || parts.query != nil || parts.fragment != nil) { return nil }
        host = name
        port = parts.port ?? defaultPort
        var root = URLComponents()
        root.scheme = scheme
        root.host = name
        if let customPort = parts.port, customPort != defaultPort { root.port = customPort }
        root.path = "/"
        guard let entry = root.url else { return nil }
        self.entry = entry
    }
}
