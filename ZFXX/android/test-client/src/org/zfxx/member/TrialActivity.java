package org.zfxx.member;

import android.net.Uri;
import android.webkit.CookieManager;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.Collections;
import java.util.HashMap;
import java.util.Map;

public class TrialActivity extends TestSessionActivity {
    private static final String ORIGIN = "https://trial.invalid";
    private static final Map<String, String> TYPES;
    static {
        Map<String, String> files = new HashMap<>();
        files.put("index.html", "text/html");
        files.put("trial.css", "text/css");
        files.put("trial.js", "application/javascript");
        files.put("AppIcon.png", "image/png");
        files.put("wordmark.png", "image/png");
        files.put("silk.webp", "image/webp");
        files.put("silk-wide.webp", "image/webp");
        files.put("icons.svg", "image/svg+xml");
        files.put("agreement.txt", "text/plain");
        files.put("privacy.txt", "text/plain");
        files.put("public-example.json", "application/json");
        TYPES = Collections.unmodifiableMap(files);
    }

    @Override protected String serviceOrigin() { return ORIGIN; }
    @Override protected String entryPath() { return getIntent().getBooleanExtra("example", false) ? "/?example=1" : "/"; }
    @Override protected String backHandlerScript() {
        return "typeof window.trialBack==='function' && window.trialBack()";
    }
    @Override protected String modeName() { return "本机试用"; }
    @Override protected String[] documentTypes() {
        return new String[] {"application/pdf", "application/msword",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "image/jpeg", "image/png", "image/webp", "text/plain"};
    }

    @Override protected void configureBrowser(WebView web) {
        web.getSettings().setBlockNetworkLoads(true);
        web.getSettings().setSafeBrowsingEnabled(false);
        CookieManager.getInstance().setAcceptCookie(false);
        web.setWebViewClient(new SiteClient() {
            @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest req) {
                Uri uri = req.getUrl();
                if (!"GET".equals(req.getMethod()) || !ORIGIN.equals(Site.origin(uri.toString(),false,false))) return deny();
                String path = uri.getEncodedPath();
                String file = "/".equals(path) ? "index.html" : path == null || !path.startsWith("/") ? "" : path.substring(1);
                String type = TYPES.get(file);
                if (type == null) return deny();
                try {
                    InputStream contents = getAssets().open(file);
                    Map<String, String> headers = new HashMap<>();
                    headers.put("X-Content-Type-Options", "nosniff");
                    headers.put("Cache-Control", "no-store");
                    headers.put("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                            + "img-src 'self' data: blob:; connect-src 'self'; frame-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'");
                    return new WebResourceResponse(type, type.startsWith("image/") ? null : "UTF-8", 200, "OK", headers, contents);
                } catch (IOException missing) { return deny(); }
            }
        });
    }

    private WebResourceResponse deny() {
        return new WebResourceResponse("text/plain", "UTF-8", 403, "Forbidden", Collections.emptyMap(), new ByteArrayInputStream(new byte[0]));
    }
}
