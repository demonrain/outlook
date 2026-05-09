import random
from patchright.sync_api import sync_playwright
from .base_controller import BaseBrowserController


class PatchrightController(BaseBrowserController):

    def launch_browser(self):
        try:
            p = sync_playwright().start() 

            proxy_settings = {
                "server": self.proxy,
                "bypass": "localhost",
            } if self.proxy else None

            b = p.chromium.launch(
                headless=False,            
                args=['--lang=zh-CN'],
                proxy=proxy_settings
            )

            return p, b

        except Exception as e:
            print(f"启动浏览器失败: {e}")
            return False, False
        
    def handle_captcha(self, page):

        frame1 = page.frame_locator('iframe[title="验证质询"], iframe[title="Verification challenge"]')
        frame2 = frame1.frame_locator('iframe[style*="display: block"]')


        for _ in range(0, self.max_captcha_retries + 1):

            page.wait_for_timeout(200)
            loc = frame2.locator('[aria-label="可访问性挑战"], [aria-label="Accessibility challenge"]')
            box = loc.bounding_box()
            x = box['x'] + box['width'] / 2 + random.randint(-10, 10)
            y = box['y'] + box['height'] / 2 + random.randint(-10, 10)
            page.mouse.click(x, y)

            loc2 = frame2.locator('[aria-label="再次按下"], [aria-label="Press again"]')
            box2 = loc2.bounding_box()
            x = box2['x'] + box2['width'] / 2 + random.randint(-20, 20)
            y = box2['y'] + box2['height'] / 2 + random.randint(-13, 13)
            page.mouse.click(x, y)

            try:

                page.locator('.draw').wait_for(state="detached")
                try:

                    # 简单的认为加载8秒后成功，暂不考虑请求.
                    page.locator('[role="status"][aria-label="正在加载..."], [role="status"][aria-label="Loading..."]').wait_for(timeout=5000)
                    page.wait_for_timeout(8000)
                    if self._has_text_any(page, ["一些异常活动", "Some unusual activity"]) or self._has_text_any(page, ["此站点正在维护，暂时无法使用，请稍后重试。", "This site is temporarily unavailable", "temporarily unavailable"]):
                        self._log_failure("rate_limit", "正常通过验证码，但当前页面提示注册频率或站点可用性异常。", page)
                        return False
                    elif frame2.locator('[aria-label="可访问性挑战"], [aria-label="Accessibility challenge"]').count() > 0:
                        continue
                    break

                except:

                    if self._has_text_any(page, ["取消", "Cancel"]):
                        break
                    frame1.get_by_text(self._text_pattern(["请再试一次", "Try again"])).wait_for(timeout=15000)
                    continue

            except:
                if self._has_text_any(page, ["取消", "Cancel"]):
                     break
                return False
        else: 
            return False

        return True

    def get_thread_page(self):
        browser = self.get_thread_browser()
        context = browser.new_context(
            locale="zh-CN",
            extra_http_headers={"Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"},
        )
        return context.new_page()

    def clean_up(self, page=None, type="all_browser"):
        if type == "done_browser" and page:
            context = page.context
            context.close()

        elif type == "all_browser":
            for p, b in self.active_resources:
                try:
                    b.close()
                except Exception: pass
                try:
                    p.stop()
                except Exception: pass

    
