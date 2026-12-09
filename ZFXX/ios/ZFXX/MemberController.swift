import UIKit
import WebKit

final class MemberController: UIViewController, WKNavigationDelegate, WKUIDelegate {
    private var browser: WKWebView?
    private var site: Site?
    private var loadingView: UIStackView?

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        guard let configured = Bundle.main.object(forInfoDictionaryKey: "ZFXXServiceOrigin") as? String,
              let locked = Site(URL(string: configured), rootOnly: true) else {
            _ = panel("会员服务暂不可用", "请联系协会管理员检查客户端配置。")
            return
        }
        site = locked
        connect()
    }

    private func clear() {
        browser?.navigationDelegate = nil
        browser?.uiDelegate = nil
        browser?.stopLoading()
        browser = nil
        loadingView = nil
        view.subviews.forEach { $0.removeFromSuperview() }
    }

    private func panel(_ heading: String, _ message: String) -> UIStackView {
        clear()
        let scroll = UIScrollView()
        let stack = UIStackView()
        let headline = UILabel()
        headline.text = heading
        headline.font = .preferredFont(forTextStyle: .title1)
        headline.numberOfLines = 0
        let body = UILabel()
        body.text = message
        body.numberOfLines = 0
        body.font = .preferredFont(forTextStyle: .body)
        body.textColor = .secondaryLabel
        headline.adjustsFontForContentSizeCategory = true
        body.adjustsFontForContentSizeCategory = true
        stack.axis = .vertical
        stack.spacing = 16
        stack.addArrangedSubview(headline)
        stack.addArrangedSubview(body)
        scroll.translatesAutoresizingMaskIntoConstraints = false
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(scroll)
        scroll.addSubview(stack)
        let safe = view.safeAreaLayoutGuide
        NSLayoutConstraint.activate([
            scroll.topAnchor.constraint(equalTo: safe.topAnchor),
            scroll.bottomAnchor.constraint(equalTo: safe.bottomAnchor),
            scroll.leadingAnchor.constraint(equalTo: safe.leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: safe.trailingAnchor),
            stack.topAnchor.constraint(equalTo: scroll.contentLayoutGuide.topAnchor, constant: 32),
            stack.bottomAnchor.constraint(equalTo: scroll.contentLayoutGuide.bottomAnchor, constant: -24),
            stack.leadingAnchor.constraint(equalTo: scroll.contentLayoutGuide.leadingAnchor, constant: 24),
            stack.trailingAnchor.constraint(equalTo: scroll.contentLayoutGuide.trailingAnchor, constant: -24),
            stack.widthAnchor.constraint(equalTo: scroll.frameLayoutGuide.widthAnchor, constant: -48)
        ])
        return stack
    }

    private func action(_ title: String, _ selector: Selector) -> UIButton {
        var configuration = UIButton.Configuration.filled()
        configuration.title = title
        configuration.baseBackgroundColor = UIColor(red: 0.08, green: 0.28, blue: 0.25, alpha: 1)
        let button = UIButton(configuration: configuration)
        button.addTarget(self, action: selector, for: .touchUpInside)
        return button
    }

    @objc private func connect() {
        guard let site = site else { return }
        clear()
        let config = WKWebViewConfiguration()
        config.applicationNameForUserAgent = "ZFXX-iOS"
        config.websiteDataStore = .default()
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        let web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        // The member reader handles sideways swipes, including the edges.
        web.allowsBackForwardNavigationGestures = false
        web.allowsLinkPreview = false
        web.scrollView.contentInsetAdjustmentBehavior = .never
        web.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(web)
        NSLayoutConstraint.activate([
            web.topAnchor.constraint(equalTo: view.topAnchor), web.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            web.leadingAnchor.constraint(equalTo: view.leadingAnchor), web.trailingAnchor.constraint(equalTo: view.trailingAnchor)
        ])
        browser = web
        let spinner = UIActivityIndicatorView(style: .medium)
        spinner.startAnimating()
        let label = UILabel()
        label.text = "正在打开浙服新享…"
        label.font = .preferredFont(forTextStyle: .body)
        label.adjustsFontForContentSizeCategory = true
        let loading = UIStackView(arrangedSubviews: [spinner, label])
        loading.spacing = 10
        loading.alignment = .center
        loading.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(loading)
        NSLayoutConstraint.activate([
            loading.centerXAnchor.constraint(equalTo: view.safeAreaLayoutGuide.centerXAnchor),
            loading.centerYAnchor.constraint(equalTo: view.safeAreaLayoutGuide.centerYAnchor)
        ])
        loadingView = loading
        web.load(URLRequest(url: site.entry, timeoutInterval: 30))
    }

    private func allows(_ url: URL?) -> Bool {
        guard let site = site, let other = Site(url) else { return false }
        return site == other
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard webView === browser, let frame = action.targetFrame else { decisionHandler(.cancel); return }
        if allows(action.request.url) {
            decisionHandler(.allow)
        } else {
            decisionHandler(.cancel)
            if frame.isMainFrame && loadingView != nil {
                retryPanel("服务地址发生变化，请联系协会管理员检查域名。")
            }
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        guard webView === browser, allows(response.response.url) else { decisionHandler(.cancel); return }
        if response.isForMainFrame, let http = response.response as? HTTPURLResponse, http.statusCode >= 400 {
            decisionHandler(.cancel)
            retryPanel("会员服务暂时无法打开（HTTP \(http.statusCode)）。请稍后重试。")
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
        guard webView === browser else { return }
        loadingView?.removeFromSuperview()
        loadingView = nil
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        guard webView === browser else { return }
        retryPanel("页面已暂停，请重新打开。")
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
                 withError error: Error) { report(webView, error) }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!,
                 withError error: Error) { report(webView, error) }

    private func report(_ web: WKWebView, _ error: Error) {
        let failure = error as NSError
        guard web === browser, !(failure.domain == NSURLErrorDomain && failure.code == NSURLErrorCancelled) else { return }
        retryPanel("请检查网络后重试。若仍无法连接，请联系协会管理员。")
    }

    private func retryPanel(_ message: String) {
        let stack = panel("暂时无法连接", message)
        stack.addArrangedSubview(action("重新连接", #selector(connect)))
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        guard allows(frame.request.url), presentedViewController == nil else { completionHandler(); return }
        let popup = UIAlertController(title: "浙服新享", message: message, preferredStyle: .alert)
        popup.addAction(UIAlertAction(title: "确定", style: .default) { _ in completionHandler() })
        present(popup, animated: true)
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        guard allows(frame.request.url), presentedViewController == nil else { completionHandler(false); return }
        let popup = UIAlertController(title: "浙服新享", message: message, preferredStyle: .alert)
        popup.addAction(UIAlertAction(title: "取消", style: .cancel) { _ in completionHandler(false) })
        popup.addAction(UIAlertAction(title: "确定", style: .default) { _ in completionHandler(true) })
        present(popup, animated: true)
    }
}
