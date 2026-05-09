import re
import sys
import types
import unittest

fake_faker_module = types.ModuleType("faker")
fake_faker_module.Faker = lambda: None
sys.modules.setdefault("faker", fake_faker_module)

from controllers.base_controller import BaseBrowserController


class DummyController(BaseBrowserController):
    def launch_browser(self):
        return False, False

    def handle_captcha(self, page):
        return False

    def clean_up(self, page=None, type="all_browser"):
        return None

    def get_thread_page(self):
        return None


class BaseControllerDiagnosticsTest(unittest.TestCase):
    def setUp(self):
        self.controller = DummyController()

    def test_diagnostic_text_redacts_proxy_value(self):
        raw = f"failed while using {self.controller.proxy}"

        redacted = self.controller._redact_diagnostic_text(raw)

        self.assertNotIn(self.controller.proxy, redacted)
        self.assertIn("<proxy>", redacted)

    def test_text_pattern_matches_chinese_and_english_candidates(self):
        pattern = self.controller._text_pattern(["同意并继续", "Agree and continue"])

        self.assertIsNotNone(re.search(pattern, "同意并继续"))
        self.assertIsNotNone(re.search(pattern, "Agree and continue"))
        self.assertIsNotNone(re.search(pattern, "agree and continue"))

    def test_profile_submit_state_detects_still_on_name_page(self):
        state = self.controller._classify_profile_submit_state(
            title="添加姓名",
            body_text="添加姓名 将你的姓名添加到 Microsoft 帐户。 姓氏 名字"
        )

        self.assertEqual("name_page", state)

    def test_profile_submit_state_detects_challenge_page(self):
        state = self.controller._classify_profile_submit_state(
            title="",
            body_text="帮助我们打败机器人 验证质询 可访问性挑战"
        )

        self.assertEqual("challenge", state)


if __name__ == "__main__":
    unittest.main()
