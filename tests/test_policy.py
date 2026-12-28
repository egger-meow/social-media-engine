import pytest

from sme.policy import PolicyViolation, assert_no_meta_browser, check_adapter, check_publish_ready


@pytest.mark.parametrize(
    "bad_adapter",
    ["playwright", "browser_ig", "selenium", "puppeteer", "meta_cookie", "session_poster", "stealth_threads", "instagrapi", "unofficial_meta"],
)
def test_forbidden_adapters_blocked(bad_adapter):
    with pytest.raises(PolicyViolation):
        check_adapter(bad_adapter, ["instagram"])


def test_unknown_adapter_and_platform_blocked():
    with pytest.raises(PolicyViolation):
        check_adapter("random_script", ["instagram"])
    with pytest.raises(PolicyViolation):
        check_adapter("postiz", ["snapchat"])


def test_allowed_adapters():
    check_adapter("export", ["instagram", "facebook", "threads", "youtube", "tiktok", "x"])
    check_adapter("postiz", ["instagram", "facebook", "threads", "youtube", "tiktok", "x"])


def test_meta_browser_hosts_blocked():
    for url in (
        "https://www.instagram.com/accounts/login/",
        "https://business.facebook.com/",
        "https://www.threads.net/@foo",
        "https://www.threads.com/",
        "https://facebook.com/",
        "https://meta.com/",
    ):
        with pytest.raises(PolicyViolation):
            assert_no_meta_browser(url)
    assert_no_meta_browser("https://paperbond.jjmowlab.com/")


def test_publish_ready_fails_closed():
    with pytest.raises(PolicyViolation):
        check_publish_ready({})
    with pytest.raises(PolicyViolation):
        check_publish_ready({"passed": False, "checks": [{"name": "audio_lufs", "status": "fail"}]})
    with pytest.raises(PolicyViolation):
        check_publish_ready({"passed": True, "narration_verified": False}, require_narration_verified=True)
    # Allowed only if explicitly relaxing narration check (export adapter)
    check_publish_ready({"passed": True, "narration_verified": False}, require_narration_verified=False)
    check_publish_ready({"passed": True, "narration_verified": True}, require_narration_verified=True)
