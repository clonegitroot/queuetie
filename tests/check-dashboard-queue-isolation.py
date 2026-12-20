"""Run with Playwright and its Chromium engine installed."""
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]


def verify(browser, width, mobile):
    page = browser.new_page(viewport={"width": width, "height": 850}, is_mobile=mobile, has_touch=mobile)
    page.set_default_timeout(5000)
    active = "a"
    delay = False
    held = {}
    writes = []
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def station():
        return {"active": active, "connections": [
            {"id": key, "name": f"Queue {key.upper()}", "mode": "team"} for key in ("a", "b")
        ]}

    def handle(route):
        nonlocal active
        url = urlsplit(route.request.url)
        path = url.path
        if path in ("/", "/design-system.css"):
            name = "dashboard.html" if path == "/" else "design-system.css"
            route.fulfill(path=ROOT / name, content_type="text/html" if path == "/" else "text/css")
            return
        if path == "/workstation":
            if route.request.method == "POST":
                active = "b"
            route.fulfill(json=station())
            return
        if path == "/notifications" and route.request.method == "POST":
            writes.append((active, route.request.headers.get("x-queuetie-queue"), url.query))
            route.fulfill(json={})
            return
        data = {
            "/notifications": {"queue_id": active, "events": [
                {"id": 7, "message": f"Notice {active.upper()}", "kind": "finished",
                 "occurred": 1, "category": "render", "unread": False}
            ]},
            "/jobs": [{"id": active, "name": f"Render {active.upper()}", "state": "Queued",
                       "total": 1, "frames": [], "priority": 0}],
            "/workers": {"queue_name": f"Queue {active.upper()}", "role": "viewer", "workers": []},
        }.get(path, {})
        if delay and active == "a" and path in ("/notifications", "/jobs"):
            held[path] = (route, data)
        else:
            route.fulfill(json=data)

    page.route("https://queue.test/**", handle)
    page.goto("https://queue.test/")
    expect(page.get_by_text("Render A", exact=True)).to_be_visible()
    bell = page.locator(".notification-bell")
    bell.click()
    expect(page.get_by_text("Notice A", exact=True)).to_be_visible()
    bell.click()
    delay = True
    page.evaluate("() => { refreshJobs().catch(() => {}); refreshNotifications(); }")
    for _ in range(50):
        if len(held) == 2:
            break
        page.wait_for_timeout(20)
    assert len(held) == 2
    if mobile:
        page.locator(".mobile-queue-switch").tap()
        page.get_by_role("menuitemradio", name="Queue B · Team queue").tap()
    else:
        page.locator("#queue-select").select_option("b")
    expect(page.locator("#queue-select")).to_have_value("b")
    page.wait_for_function("activeWorkstationQueue === 'b' && !workstationActionInFlight")
    page.evaluate("() => refreshJobs()")
    bell.click()
    expect(page.get_by_text("Render B", exact=True)).to_be_visible()
    expect(page.get_by_text("Notice B", exact=True)).to_be_visible()
    for route, data in held.values():
        route.fulfill(json=data)
    page.wait_for_function("notificationRefresh === null")
    expect(page.get_by_text("Render A", exact=True)).to_have_count(0)
    expect(page.get_by_text("Notice A", exact=True)).to_have_count(0)
    page.get_by_text("Notice B", exact=True).click()
    page.wait_for_function("document.querySelector('.notification-bell').getAttribute('aria-expanded') === 'false'")
    bell.click()
    expect(page.get_by_text("Notice B", exact=True)).to_be_visible()
    page.get_by_role("button", name="Dismiss notification").click()
    assert len(writes) == 2 and all(queue == header == "b" for queue, header, _ in writes), writes
    assert not errors, errors
    page.close()
    print(f"Passed {'mobile' if mobile else 'desktop'} queue switch at {width}px")


with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    verify(browser, 1440, False)
    verify(browser, 390, True)
