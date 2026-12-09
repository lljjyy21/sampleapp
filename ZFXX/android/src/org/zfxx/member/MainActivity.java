package org.zfxx.member;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.Typeface;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Build;
import android.os.Bundle;
import android.provider.DocumentsContract;
import android.view.View;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.SslErrorHandler;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;
import java.io.ByteArrayInputStream;
import java.util.Collections;

public class MainActivity extends Activity {
    private static final int PICK_DOCUMENT = 310;
    private static final int INK = Color.rgb(23, 51, 47);
    private static final int PAPER = Color.rgb(248, 248, 244);
    private static final String[] TYPES = {"application/pdf", "application/msword",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "image/jpeg", "image/png", "image/webp"};
    private LinearLayout root;
    private WebView browser;
    private volatile String site;
    private boolean localDevelopment;
    private boolean packagedUi;
    private ValueCallback<Uri[]> upload;
    private boolean errorShown;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        String packageId = getPackageName();
        packagedUi = !packageId.endsWith(".test");
        localDevelopment = packageId.endsWith(".test") || packageId.equals("org.zfxx.member.ui.qa");
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        getWindow().setStatusBarColor(packagedUi ? PAPER : INK);
        getWindow().setNavigationBarColor(packagedUi ? PAPER : INK);
        if (packagedUi) {
            getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR
                    | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        }
        root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(PAPER);
        if (Build.VERSION.SDK_INT >= 35) {
            root.setOnApplyWindowInsetsListener((view, insets) -> {
                android.graphics.Insets bars = insets.getInsets(android.view.WindowInsets.Type.systemBars()
                        | android.view.WindowInsets.Type.displayCutout() | android.view.WindowInsets.Type.ime());
                view.setPadding(bars.left, bars.top, bars.right, bars.bottom);
                return insets;
            });
        }
        setContentView(root);
        site = Site.origin(serviceOrigin(), true, localDevelopment);
        WebView.setWebContentsDebuggingEnabled(false);
        if (site == null) {
            panel("会员服务暂不可用", "请联系协会管理员检查客户端配置。");
            return;
        }
        openSite();
    }

    protected String serviceOrigin() {
        try {
            Bundle meta = getPackageManager().getApplicationInfo(getPackageName(),
                    android.content.pm.PackageManager.GET_META_DATA).metaData;
            return meta == null ? null : meta.getString("org.zfxx.member.service");
        } catch (android.content.pm.PackageManager.NameNotFoundException impossible) {
            throw new IllegalStateException(impossible);
        }
    }

    private int dp(int n) { return Math.round(n * getResources().getDisplayMetrics().density); }

    private TextView label(String value, int size) {
        TextView text = new TextView(this);
        text.setTextColor(INK);
        text.setTextSize(size);
        text.setText(value);
        return text;
    }

    private Button button(String caption, View.OnClickListener action) {
        Button button = new Button(this);
        button.setAllCaps(false);
        button.setText(caption);
        button.setTextColor(INK);
        button.setOnClickListener(action);
        return button;
    }

    private void closeBrowser() {
        finishUpload(null);
        if (browser != null) {
            WebView previous = browser;
            browser = null;
            previous.stopLoading();
            root.removeView(previous);
            previous.destroy();
        }
        root.removeAllViews();
    }

    private LinearLayout panel(String title, String description) {
        ScrollView scroll = new ScrollView(this);
        root.addView(scroll);
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setPadding(dp(24), dp(48), dp(24), dp(24));
        scroll.addView(panel);
        panel.addView(label("浙服新享", 16));
        TextView heading = label(title, 30);
        heading.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        heading.setPadding(0, dp(14), 0, dp(12));
        panel.addView(heading);
        TextView body = label(description, 16);
        body.setPadding(0, 0, 0, dp(20));
        panel.addView(body);
        return panel;
    }

    private boolean allowed(String raw) {
        String trusted = site;
        return trusted != null && trusted.equals(Site.origin(raw, false, localDevelopment));
    }

    @SuppressWarnings("deprecation")
    private void openSite() {
        closeBrowser();
        errorShown = false;
        browser = new WebView(this);
        browser.setBackgroundColor(PAPER);
        WebSettings settings = browser.getSettings();
        settings.setUserAgentString(settings.getUserAgentString() + " ZFXX-Android");
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setAllowFileAccessFromFileURLs(false);
        settings.setAllowUniversalAccessFromFileURLs(false);
        settings.setJavaScriptCanOpenWindowsAutomatically(false);
        settings.setGeolocationEnabled(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setSafeBrowsingEnabled(true);
        settings.setCacheMode(WebSettings.LOAD_NO_CACHE);
        CookieManager.getInstance().setAcceptThirdPartyCookies(browser, false);
        configureBrowser(browser);
        browser.setWebChromeClient(new UploadClient());
        root.addView(browser, new LinearLayout.LayoutParams(-1, 0, 1));
        browser.loadUrl(site + entryPath());
    }

    protected String entryPath() { return "/"; }
    protected String backHandlerScript() {
        return "(function(){var d=document.querySelector('dialog[open]');"
                + "if(!d)return false;d.close('cancel');return true;})()";
    }

    protected void configureBrowser(WebView view) {
        CookieManager.getInstance().setAcceptCookie(true);
        if (packagedUi && MemberAssets.UNCONFIGURED.equals(site)) view.getSettings().setBlockNetworkLoads(true);
        view.setWebViewClient(new SiteClient());
    }

    protected String[] documentTypes() { return TYPES.clone(); }

    private void failed(WebView view, String reason) {
        if (view != browser || errorShown) return;
        errorShown = true;
        view.post(() -> {
            if (view != browser) return;
            closeBrowser();
            LinearLayout layout = panel("暂时无法连接", reason);
            layout.addView(button("重新连接", v -> openSite()));
        });
    }

    protected class SiteClient extends WebViewClient {
        @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
            return !allowed(req.getUrl().toString());
        }
        @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest req) {
            if (allowed(req.getUrl().toString())) {
                return packagedUi ? MemberAssets.intercept(getAssets(), req, !MemberAssets.UNCONFIGURED.equals(site)) : null;
            }
            return new WebResourceResponse("text/plain", "UTF-8", 403, "Forbidden",
                    Collections.emptyMap(), new ByteArrayInputStream(new byte[0]));
        }
        @Override public void onReceivedSslError(WebView view, SslErrorHandler handler, SslError error) {
            handler.cancel();
            if (!packagedUi) failed(view, "无法验证服务证书。请联系协会管理员核对地址和证书。");
        }
        @Override public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError error) {
            if (req.isForMainFrame()) failed(view, "请检查网络后重试。若仍无法连接，请联系协会管理员。");
        }
        @Override public void onPageStarted(WebView view, String url, android.graphics.Bitmap icon) {
            if (!allowed(url)) {
                view.stopLoading();
                failed(view, "该链接超出了已配置的会员服务站点。");
            }
        }
    }

    private final class UploadClient extends WebChromeClient {
        @Override public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                FileChooserParams params) {
            finishUpload(null);
            if (view != browser || !allowed(view.getUrl())) {
                callback.onReceiveValue(null);
                return true;
            }
            upload = callback;
            Intent pick = new Intent(Intent.ACTION_OPEN_DOCUMENT);
            pick.addCategory(Intent.CATEGORY_OPENABLE);
            pick.setType("*/*");
            pick.putExtra(Intent.EXTRA_MIME_TYPES, documentTypes());
            try { startActivityForResult(pick, PICK_DOCUMENT); }
            catch (ActivityNotFoundException missing) {
                finishUpload(null);
                Toast.makeText(MainActivity.this, "此设备没有可用的文件选择器。", Toast.LENGTH_LONG).show();
            }
            return true;
        }
    }

    private void finishUpload(Uri[] result) {
        if (upload != null) {
            ValueCallback<Uri[]> callback = upload;
            upload = null;
            callback.onReceiveValue(result);
        }
    }

    @Override public void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request != PICK_DOCUMENT) return;
        Uri uri = result == RESULT_OK && data != null ? data.getData() : null;
        if (uri == null || browser == null || !allowed(browser.getUrl())
                || !"content".equals(uri.getScheme()) || !DocumentsContract.isDocumentUri(this, uri)) {
            finishUpload(null);
            return;
        }
        try {
            String type = getContentResolver().getType(uri);
            for (String accepted : documentTypes()) {
                if (accepted.equals(type)) {
                    finishUpload(new Uri[]{uri});
                    return;
                }
            }
        } catch (SecurityException denied) { /* The provider can revoke a short-lived grant. */ }
        finishUpload(null);
        Toast.makeText(this, "请选择可读取且符合页面要求的文件。", Toast.LENGTH_LONG).show();
    }

    @Override public void onBackPressed() {
        WebView current = browser;
        if (current == null || !allowed(current.getUrl())) {
            goBackOrFinish();
            return;
        }
        current.evaluateJavascript(backHandlerScript(), handled -> {
            if (current == browser && !isFinishing() && !"true".equals(handled)) goBackOrFinish();
        });
    }
    private void goBackOrFinish() {
        if (browser != null && browser.canGoBack()) browser.goBack();
        else super.onBackPressed();
    }
    @Override protected void onDestroy() {
        closeBrowser();
        super.onDestroy();
    }
}
