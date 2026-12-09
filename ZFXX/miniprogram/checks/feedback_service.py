"""Run from the ZFXX root: python -m miniprogram.checks.feedback_service."""
import unittest
from concurrent.futures import ThreadPoolExecutor

from server import test_backend as fixture


class FeedbackChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.BackendIntegration.setUpClass()
        cls.app = fixture.BackendIntegration()
        cls.client = cls.app.client
        _, cls.admin = cls.wechat_member("admin", "review qualify")

    @classmethod
    def wechat_member(cls, *roles):
        """The common fixture mocks the upstream WeChat exchange and activates an actual API session."""
        mid, headers = cls.app.login(*roles)
        session = fixture.auth.sha(headers["Authorization"].removeprefix("Bearer "))
        with fixture.d.engine.connect() as connection:
            channel = connection.scalar(fixture.select(fixture.d.proofs.c.channel).where(
                fixture.d.proofs.c.session_id == session))
        if channel != "wechat":
            raise AssertionError("Expected a session backed by the roster member's WeChat binding")
        return mid, headers

    @classmethod
    def tearDownClass(cls):
        fixture.BackendIntegration.tearDownClass()

    def member(self, org):
        mid, headers = self.wechat_member()
        with fixture.d.transaction() as c:
            c.execute(fixture.update(fixture.d.members).where(fixture.d.members.c.id == mid).values(organization=org))
        return mid, headers

    def submit(self, h, data, **options):
        base = dict(type="评价", title="测试成果", summary="测试摘要", content="已实际使用该版本。", consent=True)
        return self.app.post("assets", h, dict(base, rating=data, **options))["id"]

    def test_private_threshold_duplicate_feedback_and_withdrawal(self):
        a, first = self.member("企业甲")
        b, second = self.member("企业乙")
        c, third = self.member("企业丙")
        _, outside = self.member("企业丁")
        _, duplicate = self.member("企业甲")
        rate = dict(product="产品", version="V1", scenario="仓储", period="2025-10", score=4, wouldChoose=True)
        first_id = self.submit(first, rate)
        self.assertEqual(self.client.get("/api/ratings", params={"assetId": first_id}, headers=outside).status_code, 404)
        self.app.post("admin/assets/" + first_id + "/review", self.admin, {"approve": True})
        second_id = self.submit(second, dict(rate, score=2, wouldChoose=False))
        self.app.post("admin/assets/" + second_id + "/review", self.admin, {"approve": True})
        third_id = self.submit(third, dict(rate, score=3), audience="selected", memberIds=[a])
        self.app.post("admin/assets/" + third_id + "/review", self.admin, {"approve": True})
        def summary(h):
            return self.client.get("/api/ratings", params={"assetId": first_id}, headers=h).json()
        self.assertEqual((summary(first)["sampleCount"], summary(first)["mean"], summary(first)["wouldChoosePercent"]), (3, 3.0, 67))
        self.assertEqual((summary(outside)["sampleCount"], summary(outside)["mean"]), (2, None))
        self.app.post("assets/" + third_id + "/favorite", outside, {"saved": True}, 404)
        self.app.post("assets/" + third_id + "/favorite", first, {"saved": True})
        self.assertEqual([i["id"] for i in self.client.get("/api/favorites", headers=first).json()["items"]], [third_id])
        second_copy = self.submit(duplicate, dict(rate, scenario="其他场景"))
        self.app.post("admin/assets/" + second_copy + "/review", self.admin, {"approve": True}, 409)
        self.app.post("admin/members/" + b + "/qualify", self.admin, {"qualified": True})
        fb = "assets/" + first_id + "/feedback"
        self.app.post(fb, second, {"kind": "helpful"}, 403)
        self.app.post("assets/" + first_id + "/unlock", second, {"confirmed": True})
        for kind in ("helpful", "applied", "helpful", "applied"):
            self.app.post(fb, second, {"kind": kind})
        totals = self.client.get("/api/feedback/mine", headers=first).json()["items"]
        self.assertEqual((totals[0]["helpful"], totals[0]["applied"]), (1, 1))
        self.assertEqual(self.client.get("/api/me", headers=first).json()["points"], 105)
        self.app.post("assets/" + third_id + "/withdraw", third, {})
        self.assertEqual(self.client.get("/api/favorites", headers=first).json()["items"], [])
        self.assertIsNone(summary(first)["mean"])
        self.app.post("assets/" + first_id + "/withdraw", first, {})
        self.app.post("admin/assets/" + second_copy + "/review", self.admin, {"approve": True})
        self.assertEqual(self.client.get("/api/me", headers=duplicate).json()["points"], 100)

    def test_invalid_rating_rolls_back_and_concurrent_approval_rewards_once(self):
        _, h = self.member("并发测试企业")
        info = dict(type="评价", title="测试", summary="测试", content="测试正文", consent=True)
        self.app.post("assets", h, info, 422)
        self.assertEqual(self.client.get("/api/assets/mine", headers=h).json()["items"], [])
        rating = dict(product="并发产品", version="v1", scenario="发货", period="2025-11", score=4, wouldChoose=False)
        submitted = [self.submit(h, rating) for _ in range(2)]
        def approve(item):
            return self.client.post("/api/admin/assets/" + item + "/review", headers=self.admin, json={"approve": True}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(approve, submitted)), [200, 409])
        self.assertEqual(self.client.get("/api/me", headers=h).json()["points"], 105)


if __name__ == "__main__":
    unittest.main()
