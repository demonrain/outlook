import os
import time
import json
import random
import re
import threading
from datetime import datetime
from faker import Faker
from abc import ABC, abstractmethod

class BaseBrowserController(ABC):
    """
    所有浏览器通用的接口和共享逻辑
    """

    def __init__(self):
        with open('config.json', 'r', encoding='utf-8') as f:
            data = json.load(f)
        self.wait_time = data['bot_protection_wait'] * 1000
        self.max_captcha_retries = data['max_captcha_retries']
        self.enable_oauth2 = data["oauth2"]['enable_oauth2']
        self.proxy = data['proxy']
        self.email_suffix = data['email_suffix']

        self.thread_local = threading.local()
        self.cleanup_lock = threading.Lock()
        self.active_resources = []  # 记录资源以便关闭

        self.results_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'Results')
        self.diagnostics_dir = os.path.join(self.results_dir, 'diagnostics')
        os.makedirs(self.results_dir, exist_ok=True)
        os.makedirs(self.diagnostics_dir, exist_ok=True)


    @abstractmethod
    def launch_browser(self):
        """
        获取浏览器实例,返回playwright_instance, browser_instance
        """
        pass

    @abstractmethod
    def handle_captcha(self, page):
        """
        验证码处理流程
        """
        pass

    @abstractmethod 
    def clean_up(self, page=None, type = "all_browser"):
        """
        清理自己创建的内容
        一个是单进程结束后关闭进程，另一个是程序结束后清除所有内容
        """
        pass

    @abstractmethod
    def get_thread_page(self):
        """
        返回页面
        """


    def get_thread_browser(self):
        """
        通用逻辑:获取不同进程的浏览器
        """

        if not hasattr(self.thread_local,"browser"):

            p, b  = self.launch_browser()
            if not p:
                return False

            self.thread_local.playwright = p
            self.thread_local.browser = b

            with self.cleanup_lock:
                self.active_resources.append((p, b))

        return self.thread_local.browser

    def _redact_diagnostic_text(self, text):
        if text is None:
            return ""

        redacted = str(text)
        if self.proxy:
            redacted = redacted.replace(self.proxy, "<proxy>")

        redacted = re.sub(r"(https?://)([^/@\s:]+):([^/@\s]+)@", r"\1<proxy-auth>@", redacted)
        redacted = re.sub(
            r"(?i)\b(token|cookie|authorization|password|secret|key|client_secret)=([^\s&]+)",
            r"\1=<redacted>",
            redacted,
        )
        return redacted

    def _text_pattern(self, candidates):
        escaped = [re.escape(candidate) for candidate in candidates if candidate]
        return re.compile("|".join(escaped), re.IGNORECASE)

    def _diagnostic_slug(self, stage):
        slug = re.sub(r"[^a-zA-Z0-9_.-]+", "_", stage).strip("_")
        return slug[:80] or "stage"

    def _safe_page_value(self, getter, fallback):
        try:
            return self._redact_diagnostic_text(getter())
        except Exception as e:
            return f"{fallback}: {type(e).__name__}"

    def _page_text_preview(self, page, limit=600):
        try:
            text = page.locator("body").inner_text(timeout=1000)
        except Exception as e:
            return f"<无法读取页面文本: {type(e).__name__}>"

        text = " ".join(text.split())
        return self._redact_diagnostic_text(text[:limit])

    def _save_diagnostic_screenshot(self, page, stage):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        thread_id = threading.get_ident()
        filename = f"{stamp}-{thread_id}-{self._diagnostic_slug(stage)}.png"
        path = os.path.join(self.diagnostics_dir, filename)
        try:
            page.screenshot(path=path, full_page=True, timeout=5000)
            return path
        except Exception as e:
            return f"<截图失败: {type(e).__name__}>"

    def _log_info(self, stage, message):
        thread_name = threading.current_thread().name
        print(f"[Info: {stage}] [thread={thread_name}] - {message}")

    def _log_failure(self, stage, message, page=None, error=None):
        thread_name = threading.current_thread().name
        print(f"[Error: {stage}] [thread={thread_name}] - {message}")

        if error:
            error_text = self._redact_diagnostic_text(str(error))
            print(f"  exception={type(error).__name__}: {error_text}")

        if not page:
            return

        url = self._safe_page_value(lambda: page.url, "<无法读取URL>")
        title = self._safe_page_value(lambda: page.title(), "<无法读取标题>")
        print(f"  url={url}")
        print(f"  title={title}")
        print(f"  text_preview={self._page_text_preview(page)}")
        print(f"  screenshot={self._save_diagnostic_screenshot(page, stage)}")

    def _wait_for_text_any(self, page, candidates, timeout=10000, exact=False):
        pattern = self._text_pattern(candidates)
        if exact:
            pattern = re.compile(rf"^\s*(?:{pattern.pattern})\s*$", re.IGNORECASE)
        locator = page.get_by_text(pattern).first
        locator.wait_for(timeout=timeout)
        return locator

    def _click_text_any(self, page, candidates, timeout=10000, exact=False):
        locator = self._wait_for_text_any(page, candidates, timeout=timeout, exact=exact)
        locator.click(timeout=timeout)
        return locator

    def _get_by_label_any(self, page, candidates):
        return page.get_by_label(self._text_pattern(candidates)).first

    def _click_role_option_any(self, page, candidates, timeout=10000, exact=False):
        pattern = self._text_pattern(candidates)
        if exact:
            pattern = re.compile(rf"^\s*(?:{pattern.pattern})\s*$", re.IGNORECASE)
        locator = page.locator('[role="option"]').filter(has_text=pattern).first
        locator.wait_for(timeout=timeout)
        locator.click(timeout=timeout)
        return locator

    def _has_text_any(self, page, candidates):
        try:
            return page.get_by_text(self._text_pattern(candidates)).count() > 0
        except Exception:
            return False

    def _classify_profile_submit_state(self, title, body_text):
        combined = f"{title or ''} {body_text or ''}"
        if re.search(self._text_pattern(["帮助我们打败机器人", "验证质询", "可访问性挑战", "Help us beat the robots", "Verification challenge", "Accessibility challenge"]), combined):
            return "challenge"
        if re.search(self._text_pattern(["一些异常活动", "Some unusual activity"]), combined):
            return "rate_limit"
        if re.search(self._text_pattern(["此站点正在维护", "temporarily unavailable"]), combined):
            return "unavailable"
        if re.search(self._text_pattern(["添加姓名", "Add your name"]), combined):
            return "name_page"
        return "next_step"

    def _current_profile_submit_state(self, page):
        title = self._safe_page_value(lambda: page.title(), "")
        body_text = self._page_text_preview(page, limit=1200)
        return self._classify_profile_submit_state(title, body_text)

    def _wait_after_profile_submit(self, page, timeout=22000):
        deadline = time.time() + timeout / 1000
        last_state = "unknown"

        while time.time() < deadline:
            last_state = self._current_profile_submit_state(page)
            if last_state != "name_page":
                return last_state
            page.wait_for_timeout(500)

        return last_state

    def outlook_register(self, page, email, password):
        """
        通用逻辑:注册邮箱
        """

        fake = Faker()

        lastname = fake.last_name()
        firstname = fake.first_name()
        year = str(random.randint(1960, 2005))
        month = str(random.randint(1, 12))
        day = str(random.randint(1, 28))

        stage = "enter_register_page"

        try:
            self._log_info(stage, "打开 Outlook 注册入口。")
            page.goto("https://outlook.live.com/mail/0/?prompt=create_account", timeout=20000, wait_until="domcontentloaded")
            self._log_info(stage, "等待同意按钮，支持中文/英文文案。")
            agree_button = self._wait_for_text_any(page, ["同意并继续", "Agree and continue", "Accept and continue"], timeout=30000, exact=True)
            start_time = time.time()
            page.wait_for_timeout(0.1 * self.wait_time)
            agree_button.click(timeout=30000)
            self._log_info(stage, "已点击同意按钮，进入注册表单。")
        except Exception as e:
            self._log_failure(stage, "无法进入注册界面。常见原因：页面语言/文案不匹配、代理连接异常、微软风控页、页面加载超时。", page, e)
            return False

        try:
            if self.email_suffix == "@hotmail.com":
                stage = "select_email_domain"
                page.get_by_text("@outlook.com").click(timeout=10000)
                page.locator(f'[role="option"]:text-is("@hotmail.com")').click()

            stage = "fill_email"
            self._get_by_label_any(page, ["新建电子邮件", "New email", "New email address"]).type(email, delay=0.006 * self.wait_time, timeout=10000)
            page.locator('[data-testid="primaryButton"]').click(timeout=5000)
            page.wait_for_timeout(0.02 * self.wait_time)

            stage = "fill_password"
            page.locator('[type="password"]').type(password, delay=0.004 * self.wait_time, timeout=10000)
            page.wait_for_timeout(0.02 * self.wait_time)
            page.locator('[data-testid="primaryButton"]').click(timeout=5000)

            stage = "fill_birthdate"
            page.wait_for_timeout(0.03 * self.wait_time)
            page.locator('[name="BirthYear"]').fill(year, timeout=10000)

            try:
                page.wait_for_timeout(0.02 * self.wait_time)
                page.locator('[name="BirthMonth"]').select_option(value=month, timeout=1000)
                page.wait_for_timeout(0.05 * self.wait_time)
                page.locator('[name="BirthDay"]').select_option(value=day)
            except:
                page.locator('[name="BirthMonth"]').click()
                page.wait_for_timeout(0.02 * self.wait_time)
                month_names = [
                    "January", "February", "March", "April", "May", "June",
                    "July", "August", "September", "October", "November", "December",
                ]
                month_short_names = [
                    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
                    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
                ]
                month_index = int(month) - 1
                self._click_role_option_any(page, [f"{month}月", month_names[month_index], month_short_names[month_index]], timeout=10000, exact=True)
                page.wait_for_timeout(0.04 * self.wait_time)
                page.locator('[name="BirthDay"]').click()
                page.wait_for_timeout(0.03 * self.wait_time)
                self._click_role_option_any(page, [f"{day}日", day], timeout=10000, exact=True)
                page.locator('[data-testid="primaryButton"]').click(timeout=5000)

            stage = "fill_name"
            page.locator('#lastNameInput').type(lastname, delay=0.002 * self.wait_time, timeout=10000)
            page.wait_for_timeout(0.02 * self.wait_time)
            page.locator('#firstNameInput').fill(firstname, timeout=10000)

            if time.time() - start_time < self.wait_time / 1000:
                page.wait_for_timeout(self.wait_time - (time.time() - start_time) * 1000)

            stage = "submit_profile"
            page.locator('[data-testid="primaryButton"]').click(timeout=5000)
            submit_state = self._wait_after_profile_submit(page, timeout=22000)
            page.wait_for_timeout(400)

            if submit_state == "name_page":
                self._log_failure("submit_profile", "提交姓名后仍停留在“添加姓名”页面。可能是下一步按钮仍在加载、网络/代理响应慢，或提交请求被页面拦住。", page)
                return False

            if self._has_text_any(page, ["一些异常活动", "Some unusual activity"]) or self._has_text_any(page, ["此站点正在维护，暂时无法使用，请稍后重试。", "This site is temporarily unavailable", "temporarily unavailable"]):
                self._log_failure("rate_limit", "当前页面提示异常活动或站点暂不可用。请检查 IP 注册频率、代理质量、浏览器指纹和无头模式。", page)
                return False

            if page.locator('iframe#enforcementFrame').count() > 0:
                self._log_failure("funcaptcha", "验证码类型错误，当前不是按压验证码。", page)
                return False

            stage = "captcha"
            self._log_info(stage, "开始处理验证码。")
            captcha_result = self.handle_captcha(page)
            if not captcha_result:
                raise TimeoutError
            self._log_info(stage, "验证码流程返回成功。")

        except Exception as e:
            self._log_failure(stage, "注册表单、风控页面或验证码流程失败。查看上面的 URL、标题、页面文本和截图定位具体卡点。", page, e)
            return False

        filename = os.path.join(self.results_dir, 'logged_email.txt' if self.enable_oauth2 else 'unlogged_email.txt')
        with open(filename, 'a', encoding='utf-8') as f:
            f.write(f"{email}{self.email_suffix}: {password}\n")
        print(f'[Success: Email Registration] - {email}{self.email_suffix}: {password}')

        if not self.enable_oauth2:
            return True

        try:
            self._get_by_label_any(page, ["新邮件", "New mail"]).wait_for(timeout=32000)
            return True
        except Exception as e:
            self._log_failure("mailbox_init", "邮箱未初始化，无法正常收件。", page, e)
            return False
