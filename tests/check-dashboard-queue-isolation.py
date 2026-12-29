"""Run with Playwright and its Chromium engine installed."""
from pathlib import Path
import os
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]


def verify(browser, width, mobile):
    page = browser.new_page(viewport={"width": width, "height": 850}, is_mobile=mobile, has_touch=mobile)
    page.set_default_timeout(5000)
    active = "a"
    delay = False
    held = {}
    writes = []
    cleanup_writes = []
    archive_operations = {}
    archived = set()
    backup_operations = {}
    listed_backups = []
    backup_schedule = {"enabled": 0, "folder": "", "interval_days": 7, "retain_count": 3,
                       "overdue": False, "running": False}
    errors = []
    review_cancelled = False
    manually_finished = set()
    offline = False
    connection_retries = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def station():
        return {"active": active, "helping": offline, "online": not offline, "recoverable": True,
                "connection_address": "https://192.0.2.4:8766",
                "connection_error": "Searching for the paired queue." if offline else "", "connections": [
            {"id": key, "name": f"Queue {key.upper()}", "mode": "team"} for key in ("a", "b")
        ]}

    def handle(route):
        nonlocal active, review_cancelled
        url = urlsplit(route.request.url)
        path = url.path
        if path in ("/", "/design-system.css"):
            name = "dashboard.html" if path == "/" else "design-system.css"
            route.fulfill(path=ROOT / name, content_type="text/html" if path == "/" else "text/css")
            return
        if path == "/stop":
            params = parse_qs(url.query)
            assert params["state"] == ["Finished"]
            assert route.request.headers.get("x-queuetie-queue") == active
            manually_finished.add(params["id"][0])
            review_cancelled = True
            route.fulfill(json={"state":"Finished"})
            return
        if path == "/queue-action":
            action = parse_qs(url.query)["action"][0]
            if action == "accept":
                review_cancelled = False
            if action == "cancel-review":
                review_cancelled = True
            route.fulfill(json={"operation": "fixture", "state": "cancelled" if review_cancelled else "checking",
                                "total": 1300, "checked": 147})
            return
        if path == "/workstation":
            if route.request.method == "POST":
                if parse_qs(url.query).get("action") == ["retry"]:
                    connection_retries.append(active)
                active = "b"
            route.fulfill(json=station())
            return
        if path == "/notifications" and route.request.method == "POST":
            writes.append((active, route.request.headers.get("x-queuetie-queue"), url.query))
            route.fulfill(json={})
            return
        if path == "/storage-cleanup":
            cleanup_writes.append((active, route.request.headers.get("x-queuetie-queue"), url.query))
            route.fulfill(json={
                "categories": {"scratch": {"files": 1, "bytes": 1024}},
                "skipped": {"active_or_recovering": 1}, "bytes": 1024,
                "token": ("a" if active == "a" else "b") * 64, "failed": 0,
                "free_change": 1024 if "token=" in url.query else None,
            })
            return
        if path == "/render-analytics":
            params = parse_qs(url.query)
            job = f"History {active.upper()}"
            totals = {"records": 1, "completed_jobs": 1, "rendered_frames": 4,
                      "reused_frames": 2, "worker_seconds": 7200, "timed_frames": 4,
                      "unclassified_frames": 0, "undated": 0}
            match = params.get("search", [""])[0].casefold() in job.casefold()
            worker = {"name": "Render workstation", "seconds": 7200, "frames": 4}
            route.fulfill(json={
                "totals": totals, "lifetime": totals, "months": [{"month": "2026-02", **totals}],
                "workers": [worker], "jobs": [{
                    "name": job, "completed": 1, "ended_at": 1770000000, "rendered_frames": 4,
                    "reused_frames": 2, "unclassified_frames": 0, "deleted": True, "mode": "full",
                    "worker_seconds": 7200, "elapsed_seconds": 3600, "workers": [worker],
                }] if match else [], "page": 0, "page_size": 20, "count": int(match),
            })
            return
        if path == "/job-archive":
            params = parse_qs(url.query)
            if route.request.method == "POST":
                assert route.request.headers.get("x-queuetie-queue") == active
                operation = str(len(archive_operations) + 1)
                identifiers = params["ids"][0].split(",")
                if "tokens" in params:
                    assert set(identifiers) == {f"delivered-{active}", f"local-{active}"}
                    archived.add(active)
                    result = [{"id": identifier, "name": identifier, "status": "archived"} for identifier in identifiers]
                else:
                    assert set(identifiers) == {f"delivered-{active}", f"local-{active}"}
                    result = [{"id": f"delivered-{active}", "name": f"Delivered {active.upper()}",
                               "status": "ready", "bytes": 4096, "token": "a" * 64},
                              {"id": f"local-{active}", "name": f"Local render {active.upper()}",
                               "status": "ready", "bytes": 1024, "token": "b" * 64}]
                archive_operations[operation] = {"id": operation, "running": False, "jobs": result}
                route.fulfill(json={"id": operation, "running": True, "jobs": []})
            else:
                route.fulfill(json=archive_operations[params["operation"][0]])
            return
        if path == "/managed-backups":
            params = parse_qs(url.query)
            assert active == route.request.headers.get("x-queuetie-queue")
            if route.request.method == "POST":
                operation = str(len(backup_operations) + 1)
                action = params["action"][0]
                if action == "schedule":
                    assert params["enabled"] == ["1"] and params["interval"] == ["7"] and params["retain"] == ["3"]
                    backup_schedule.update(enabled=1, folder=params["folder"][0], overdue=True,
                                           next_due=1770000000, message="Waiting for rendering and pending delivery to finish.")
                    route.fulfill(json={"ok": True})
                    return
                result = {"operation": operation, "running": False, "jobs": 2, "history": 1}
                if action != "verify":
                    result["path"] = params["destination"][0]
                if action == "create":
                    listed_backups.append({"path": result["path"], "created_at": 1,
                                           "id": "a" * 32, "state": "ready", "bytes": 4096})
                backup_operations[operation] = result
                route.fulfill(json={"operation": operation, "running": True})
            elif "operation" in params:
                route.fulfill(json=backup_operations[params["operation"][0]])
            elif "status" in params:
                route.fulfill(json=backup_schedule)
            else:
                route.fulfill(json={"backups": listed_backups, "schedule": backup_schedule})
            return
        assert path != "/scratch" or route.request.method == "GET"
        data = {
            "/desktop-components": {"manager": "0.6.1", "launcher": "0.3.2", "can_update": True,
                                    "addons": [{"profile": "5.2", "version": "0.3.2"}]},
            "/updates": {"installed": "0.6.1", "state": "current", "release": "https://example.test/"},
            "/launcher-update": {"message": "Quit and reopen queuetie."},
            "/notifications": {"queue_id": active, "events": [
                {"id": 7, "message": f"Notice {active.upper()}", "kind": "finished",
                 "occurred": 1, "category": "render", "unread": False}
            ]},
            "/jobs": [{"id": "review-" + active, "name": "Large delivery", "state": "Finished" if "review-" + active in manually_finished else "Complete",
                       "total": 1300, "frames": [], "priority": 0},
                      {"id": active, "name": f"Render {active.upper()}", "state": "Queued",
                       "total": 1, "frames": [], "priority": 0},
                      {"id": f"local-{active}", "name": f"Local render {active.upper()}", "state": "Finished",
                       "total": 1, "frames": ["frame_0001.png"], "archive_status": "queue_only"},
                      {"id": f"delivered-{active}", "name": f"Delivered {active.upper()}", "state": "Finished",
                       "total": 1, "frames": ["frame_0001.png"], "archive_status": "check_delivery",
                       "archived_at": 1 if active in archived else None}],
            "/workers": {"queue_name": f"Queue {active.upper()}", "role": "admin", "workers": [],
                         "capabilities": {"render_analytics": True}},
            "/render-settings": {"scratch_days": 7, "asset_cleanup_days": 7, "archive_days": 30,
                                 "managed_backups": active == "b"},
            "/storage-usage": {"running": False, "result": {
                "categories": {"projects": 1024 if active == "a" else 2048},
                "total_bytes": 1024 if active == "a" else 2048, "free_bytes": 4096,
                "protected_bytes": 1024 if active == "a" else 2048, "reclaimable_bytes": 0,
                "scratch_days": 0, "scanned_at": 1,
            }},
        }.get(path, {})
        if delay and active == "a" and path in ("/notifications", "/jobs"):
            held[path] = (route, data)
        else:
            route.fulfill(json=data)

    page.route("https://queue.test/**", handle)
    page.goto("https://queue.test/")
    expect(page.get_by_text("Render A", exact=True)).to_be_visible()
    page.get_by_role("button", name="Accept render", exact=True).first.click()
    expect(page.get_by_text("Checking 147 of 1300 frames…")).to_be_visible()
    page.evaluate("() => refreshJobs(true)")
    page.get_by_role("button", name="Cancel check").click()
    page.wait_for_timeout(650)
    assert review_cancelled
    # Finish a Ready to review job while a second delivery check is in progress.
    page.get_by_role("button", name="Accept render", exact=True).first.click()
    expect(page.get_by_text("Checking 147 of 1300 frames…")).to_be_visible()
    page.locator('[data-job="review-a"]').get_by_role("button", name="Job details", exact=True).click()
    page.get_by_role("tab", name="Job actions", exact=True).click()
    page.get_by_role("button", name="Mark finished", exact=True).click()
    expect(page.get_by_text("Delivery will remain unverified.", exact=False)).to_be_visible()
    page.locator("#confirm-submit").click()
    expect(page.locator("#job-dialog")).not_to_be_visible()
    expect(page.locator('[data-job="review-a"] .state')).to_have_text("Done")
    page.wait_for_timeout(650)
    assert "review-a" in manually_finished
    expect(page.locator('[data-job="local-a"] .archive-badge')).to_have_text("Queue only")
    if mobile:
        page.get_by_role("button", name="Queue controls · All jobs").click()
    page.locator("#queue-only-filter").click()
    if mobile:
        page.get_by_role("button", name="Close Queue controls").click()
    expect(page.get_by_text("Local render A", exact=True)).to_be_visible()
    expect(page.get_by_text("Delivered A", exact=True)).to_have_count(0)
    if mobile:
        page.get_by_role("button", name="Queue controls · Queue only").click()
    page.locator("#queue-only-filter").click()
    if mobile:
        page.get_by_role("button", name="Close Queue controls").click()
    page.get_by_role("button", name="Settings", exact=True).click()
    page.locator("#check-update").click()
    expect(page.locator("#component-list")).to_contain_text("Blender 5.2 · Add-on 0.3.2 · Update available")
    expect(page.locator("#component-list a")).to_have_attribute("href", "/blender-extension.zip")
    page.get_by_role("button", name="Update launcher to 0.6.1").click()
    expect(page.locator("#component-feedback")).to_have_text("Quit and reopen queuetie.")
    page.locator("#updates").get_by_role("button", name="Close", exact=True).click()
    page.locator("#scratch-settings summary").click()
    page.get_by_role("button", name="Scan storage").click()
    expect(page.get_by_text("Project files · 1 KB", exact=True)).to_be_visible()
    page.get_by_role("button", name="Preview cleanup").click()
    expect(page.get_by_text("Kept · Active jobs or recovery data (1)", exact=True)).to_be_visible()
    page.locator("#render-analytics > summary").click()
    expect(page.get_by_text("History A", exact=True)).to_be_visible()
    page.locator("#analytics-metric").select_option("worker_seconds")
    expect(page.get_by_role("button", name="February 2026 · 2 h worker time")).to_be_visible()
    page.get_by_role("button", name="Queue", exact=True).click()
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
    bell.click()
    page.get_by_role("button", name="Settings", exact=True).click()
    expect(page.get_by_text("Project files · 1 KB", exact=True)).to_have_count(0)
    page.locator("#scratch-settings summary").click()
    expect(page.get_by_role("button", name="Clean now")).to_have_count(0)
    page.get_by_role("button", name="Scan storage").click()
    expect(page.get_by_text("Project files · 2 KB", exact=True)).to_be_visible()
    page.get_by_role("button", name="Preview cleanup").click()
    page.get_by_role("button", name="Clean now").click()
    page.locator("#confirm-submit").click()
    expect(page.get_by_text("Space reclaimed · 1 KB", exact=True)).to_be_visible()
    expect(page.get_by_text("Free drive space increased by 1 KB during cleanup", exact=True)).to_be_visible()
    page.get_by_role("button", name="Archive jobs", exact=True).click()
    dialog = page.get_by_role("dialog", name="Archive jobs")
    dialog.get_by_role("checkbox", name="Local render B", exact=False).check()
    dialog.get_by_role("checkbox", name="Delivered B", exact=False).check()
    page.get_by_role("button", name="Preview archive").click()
    expect(page.get_by_text("2 eligible · 0 skipped", exact=True)).to_be_visible()
    page.get_by_role("button", name="Archive selected jobs").click()
    expect(page.get_by_text("2 archived · 0 skipped", exact=True)).to_be_visible()
    page.locator("#archive-close").click()
    page.get_by_text("Backups", exact=True).click()
    expect(page.get_by_text("Schedule off · No successful scheduled backup yet", exact=True)).to_be_visible()
    page.get_by_label("Schedule idle backups").check()
    page.get_by_label("Backup destination folder").fill("/backups")
    page.get_by_role("button", name="Save backup schedule").click()
    expect(page.get_by_text("Overdue · Waiting for rendering and pending delivery to finish.", exact=False)).to_be_visible()
    page.get_by_label("New backup folder on this host").fill("/backups/example")
    page.get_by_role("button", name="Create backup").click()
    expect(page.get_by_text("Backup created in /backups/example", exact=True)).to_be_visible()
    page.get_by_role("button", name="Verify for restore").click()
    expect(page.get_by_text("Verified 2 queue jobs and 1 Analytics records.", exact=False)).to_be_visible()
    page.get_by_label("New queue folder on this host").fill("/restored/example")
    page.get_by_role("button", name="Restore to new folder").click()
    expect(page.get_by_text("Restored and checked /restored/example.", exact=False)).to_be_visible()
    expect(page.get_by_text("History A", exact=True)).to_have_count(0)
    page.locator("#render-analytics > summary").click()
    page.get_by_text("History B", exact=True).click()
    expect(page.get_by_text("Worker time · 2 h | Elapsed · 1 h", exact=True)).to_be_visible()
    page.locator("#analytics-period").select_option("all")
    expect(page.get_by_text("History B", exact=True)).to_be_visible()
    page.locator("#analytics-search").fill("missing")
    page.get_by_role("button", name="Search", exact=True).click()
    expect(page.get_by_text("No jobs found for this period and search.", exact=True)).to_be_visible()
    assert len(cleanup_writes) == 3, cleanup_writes
    assert cleanup_writes[0][:2] == ("a", "a")
    assert all(record[:2] == ("b", "b") for record in cleanup_writes[1:])
    assert "token=" not in cleanup_writes[1][2] and "token=" + "b" * 64 in cleanup_writes[2][2]
    assert not errors, errors
    offline = True
    page.evaluate("() => poll()")
    page.get_by_role("button", name="Workers", exact=True).click()
    expect(page.locator("#workstation-state")).to_have_text("Reconnecting to Queue B…")
    page.get_by_role("button", name="Retry connection", exact=True).click()
    assert connection_retries == ["b"]
    page.locator("#connection-recovery summary").click()
    expect(page.locator("#connection-recovery-status")).to_contain_text("Searching for the paired queue.")
    expect(page.locator("#connection-recovery-status")).to_contain_text("192.0.2.4:8766")
    expect(page.locator("#connection-recovery-status")).to_be_visible()
    details_box = page.locator("#connection-recovery-status").bounding_box()
    pause_box = page.locator("#workstation-pause").bounding_box()
    assert pause_box["y"] >= details_box["y"] + details_box["height"], "Connection details overlap controls"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Recovery UI overflows"
    for theme in ("light", "dark"):
        page.emulate_media(color_scheme=theme, reduced_motion="reduce")
        expect(page.get_by_role("button", name="Retry connection", exact=True)).to_be_visible()
        output = os.environ.get("QUEUETIE_TEST_ARTIFACTS")
        if output:
            Path(output).mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(Path(output) / f"connections-{width}-{theme}.png"), full_page=True)
    assert not errors, errors
    page.close()
    print(f"Passed {'mobile' if mobile else 'desktop'} queue switch at {width}px")


with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    verify(browser, 1440, False)
    verify(browser, 390, True)
