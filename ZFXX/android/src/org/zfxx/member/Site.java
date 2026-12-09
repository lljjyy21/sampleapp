package org.zfxx.member;

import java.net.URI;
import java.net.URISyntaxException;
import java.util.Locale;

final class Site {
    static String origin(String raw, boolean rootOnly, boolean localDevelopment) {
        if (raw == null) return null;
        try {
            URI uri = new URI(raw);
            int port = uri.getPort();
            String scheme = uri.getScheme();
            String host = uri.getHost();
            if (host == null || scheme == null) return null;
            boolean https = "https".equalsIgnoreCase(scheme);
            boolean localHttp = localDevelopment && "http".equalsIgnoreCase(scheme)
                    && ("10.0.2.2".equals(host) || "127.0.0.1".equals(host) || "localhost".equalsIgnoreCase(host));
            if ((!https && !localHttp) || uri.getRawUserInfo() != null || port == 0 || port > 65535
                    || uri.getRawAuthority().endsWith(":")) return null;
            if (rootOnly && (uri.getRawQuery() != null || uri.getRawFragment() != null
                    || !(uri.getRawPath().isEmpty() || uri.getRawPath().equals("/")))) return null;
            return scheme.toLowerCase(Locale.ROOT) + "://" + host.toLowerCase(Locale.ROOT)
                    + (port == -1 || port == (https ? 443 : 80) ? "" : ":" + port);
        } catch (URISyntaxException | IllegalArgumentException invalid) {
            return null;
        }
    }

    private Site() {}
}
