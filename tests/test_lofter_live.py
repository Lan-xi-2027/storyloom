"""Optional live checks against the real LOFTER login page (headless only).

Skipped unless ``STORYLOOM_LOFTER_NETWORK_TESTS=1``.  These tests never log
in and never open a visible browser window; they only confirm that the
headless login page still matches the assumptions used by LofterService
(login form visible, loginCheck answers 401 JSON, window.userSignedIn is out).
"""

from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("STORYLOOM_LOFTER_NETWORK_TESTS") != "1",
    reason="set STORYLOOM_LOFTER_NETWORK_TESTS=1 to run live LOFTER login-page checks",
)


def test_live_login_page_and_logged_out_detection(tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    from storyloom.lofter import service as service_module

    channels = service_module.detected_browsers()
    if not channels:
        pytest.skip("no Edge/Chrome/bundled Chromium available on this machine")
    channel = None if channels[0] == "chromium" else channels[0]
    with sync_api.sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            str(tmp_path / "profile"),
            channel=channel,
            headless=True,
            locale="zh-CN",
            user_agent=service_module.USER_AGENT,
        )
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(
                service_module.LOFTER_LOGIN_URL,
                wait_until="domcontentloaded",
                timeout=60000,
            )
            page.wait_for_timeout(2500)
            assert "LOFTER" in page.title()
            # The login form (password / SMS / LOFTER ID tabs) is rendered.
            assert page.evaluate(service_module._LOGIN_FORM_JS) is True
            state = page.evaluate("() => window.userSignedIn && window.userSignedIn.signState")
            assert state == "out"
            response = context.request.get(service_module.LOGIN_CHECK_URL, timeout=30000)
            payload = response.json()
            assert payload["meta"]["status"] == 401
            assert payload["response"] is None
        finally:
            context.close()
