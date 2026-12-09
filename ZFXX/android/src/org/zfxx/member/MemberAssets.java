package org.zfxx.member;

import android.content.res.AssetManager;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.Collections;
import java.util.HashMap;
import java.util.Map;
import java.util.regex.Pattern;

final class MemberAssets {
    static final String UNCONFIGURED = "https://member-ui.invalid";
    private static final Pattern FILE = Pattern.compile("(?:[a-zA-Z0-9_-][a-zA-Z0-9._-]*/)*[a-zA-Z0-9_-][a-zA-Z0-9._-]*");
    private static final Map<String, String> TYPES;
    static {
        Map<String, String> types = new HashMap<>();
        types.put("html", "text/html");
        types.put("css", "text/css");
        types.put("js", "application/javascript");
        types.put("json", "application/json");
        types.put("txt", "text/plain");
        types.put("svg", "image/svg+xml");
        types.put("png", "image/png");
        types.put("webp", "image/webp");
        types.put("jpg", "image/jpeg");
        types.put("jpeg", "image/jpeg");
        types.put("woff", "font/woff");
        types.put("woff2", "font/woff2");
        TYPES = Collections.unmodifiableMap(types);
    }

    static WebResourceResponse intercept(AssetManager assets, WebResourceRequest request, boolean configured) {
        String path = request.getUrl().getEncodedPath();
        if (path != null && path.startsWith("/api/")) {
            if (configured) return null; // Keep session cookies, TLS, POST streams and HTTP errors native.
            return error(503, "Service Unavailable", "协会会员服务尚未连接。开通后可验证手机号并同步会员资料。");
        }
        boolean head = "HEAD".equals(request.getMethod());
        if (!head && !"GET".equals(request.getMethod())) return error(405, "Method Not Allowed", "请求方式不受支持。");
        String name = "/".equals(path) ? "index.html" : path != null && path.startsWith("/") ? path.substring(1) : "";
        int dot = name.lastIndexOf('.');
        String type = dot < 0 ? null : TYPES.get(name.substring(dot + 1));
        if (type == null || !FILE.matcher(name).matches()) return error(404, "Not Found", "资源不存在。");
        try {
            InputStream data = assets.open("member/" + name, AssetManager.ACCESS_STREAMING);
            if (head) { data.close(); data = new ByteArrayInputStream(new byte[0]); }
            Map<String, String> headers = new HashMap<>();
            headers.put("X-Content-Type-Options", "nosniff");
            headers.put("Cache-Control", "no-store");
            if ("text/html".equals(type)) {
                headers.put("Referrer-Policy", "same-origin");
                headers.put("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; " +
                    "img-src 'self' blob: data:; font-src 'self' data:; connect-src 'self'; object-src 'none'; " +
                    "base-uri 'none'; frame-ancestors 'none'; form-action 'self'");
            }
            boolean text = type.startsWith("text/") || type.startsWith("application/") || type.equals("image/svg+xml");
            return new WebResourceResponse(type, text ? "UTF-8" : null, 200, "OK", headers, data);
        } catch (IOException missing) {
            return error(404, "Not Found", "资源不存在。");
        }
    }

    private static WebResourceResponse error(int code, String reason, String message) {
        byte[] body = ("{\"error\":\"" + message + "\"}").getBytes(StandardCharsets.UTF_8);
        return new WebResourceResponse("application/json", "UTF-8", code, reason,
            Collections.singletonMap("Cache-Control", "no-store"), new ByteArrayInputStream(body));
    }

    private MemberAssets() {}
}
