import UIKit

@main
final class AppDelegate: UIResponder, UIApplicationDelegate {}

final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?
    private var cover: UILabel?
    private var active = false

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession,
               options connectionOptions: UIScene.ConnectionOptions) {
        guard let scene = scene as? UIWindowScene else { return }
        let window = UIWindow(windowScene: scene)
        window.rootViewController = MemberController()
        self.window = window
        window.makeKeyAndVisible()
        NotificationCenter.default.addObserver(self, selector: #selector(updateCover),
            name: UIScreen.capturedDidChangeNotification, object: scene.screen)
        updateCover()
    }

    func sceneWillResignActive(_ scene: UIScene) { active = false; updateCover() }
    func sceneDidEnterBackground(_ scene: UIScene) { active = false; updateCover() }
    func sceneDidBecomeActive(_ scene: UIScene) { active = true; updateCover() }
    func sceneDidDisconnect(_ scene: UIScene) {
        NotificationCenter.default.removeObserver(self)
    }

    @objc private func updateCover() {
        guard let window = window, let screen = window.windowScene?.screen else { return }
        if active && !screen.isCaptured {
            cover?.removeFromSuperview()
            cover = nil
        } else if cover == nil {
            let label = UILabel(frame: window.bounds)
            label.autoresizingMask = [.flexibleWidth, .flexibleHeight]
            label.text = "浙服新享 · 会员内容已隐藏"
            label.textAlignment = .center
            label.numberOfLines = 0
            label.backgroundColor = .systemBackground
            label.textColor = .secondaryLabel
            label.isUserInteractionEnabled = true
            window.addSubview(label)
            cover = label
        }
    }
}
