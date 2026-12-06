"""Exercise the actual local application with a simulated transcription and stalled network."""
import argparse
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
import native_host

SPOKEN = "短袖进价十二块，包装一块，抽成百分之五，卖十九块还是二十九块，每件剩多少钱？"
REVISED = "抽成从5%改成8%，其他不变，再算一次。"
SLOW = "这款短袖如果明天顾客说贵，我应该怎么试卖？"


def check(browser, data_dir, mobile, video_dir):
    started = threading.Event()
    release = threading.Event()

    def stall(*args, **kwargs):
        started.set()
        release.wait(20)
        raise TimeoutError()

    url = native_host.start(data_dir, (APP / "frontend/ui-v1.html").read_text())
    client = native_host._active.device.key
    client.open = stall
    size = {"width":390,"height":844} if mobile else {"width":1280,"height":800}
    recording = {"record_video_dir":video_dir, "record_video_size":size} if video_dir else {}
    context = browser.new_context(viewport=size, is_mobile=mobile, has_touch=mobile, **recording)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(url)
        send=page.locator("#send")
        answer=page.locator("#chat .bot").last
        expect(send).to_be_enabled()
        page.locator('.compose-tools [data-intake="tag"]').click()
        page.locator('#intake-source').select_option('voice')
        page.evaluate("text => window.pricePilotDictated(text)",SPOKEN)
        expect(page.locator("#dictation")).to_have_value(SPOKEN)
        if video_dir: page.wait_for_timeout(650)
        start=time.monotonic()
        page.locator("#confirm-intake").click()
        expect(answer).to_contain_text("14.55")
        expect(answer).to_contain_text("5.05")
        expect(page.locator("#intake-panel")).not_to_be_visible()
        assert not started.is_set()
        print("spoken-to-answer",round(time.monotonic()-start,2),flush=True)

        page.locator("#message").fill(SLOW)
        start=time.monotonic()
        send.click()
        expect(page.locator(".reply-stage")).to_contain_text("GPT")
        expect(answer).to_contain_text("本机回答",timeout=16000)
        expect(send).to_be_enabled()
        print("stalled-model-to-local-answer",round(time.monotonic()-start,2),answer.inner_text()[:220],flush=True)
        assert started.is_set()
        release.set()

        # Server commits then the browser loses its first response. Retry must
        # recover exactly one user turn and one persisted answer.
        def drop_response(route):
            response=route.fetch()
            assert response.ok
            route.abort()
        page.route("**/api/agent/message",drop_response,times=1)
        page.evaluate("text => window.pricePilotDictated(text)",REVISED)
        send.click()
        retry=page.get_by_role("button",name="重试这条问题")
        expect(retry).to_be_visible()
        expect(page.locator("#message")).to_have_value(REVISED)
        retry.click()
        expect(answer).to_contain_text("13.68")
        expect(answer).to_contain_text("4.48")
        expect(page.locator("#chat .user").filter(has_text=REVISED)).to_have_count(1)
        page.reload()
        expect(answer).to_contain_text("13.68")
        expect(page.locator("#chat .user").filter(has_text=REVISED)).to_have_count(1)
        print("lost-response-retry-and-reopen ok",flush=True)
        assert not errors, errors
    finally:
        release.set()
        context.close()
        if video_dir: print("recording",page.video.path(),flush=True)
        native_host.stop()


def check_stalled_local_stream(browser, data_dir):
    original=native_host.LocalHandler.stream_message
    release=threading.Event()
    def stalled(handler,path,payload):
        if payload["message"]=="测试未结束的连接":
            handler.send_response(200)
            handler.send_header("Content-Type","application/x-ndjson")
            handler.end_headers()
            release.wait(32)
        else:
            # A complete final NDJSON event is enough; don't wait for a closed socket.
            original(handler,path,payload)
            release.wait(4)
    with patch.object(native_host.LocalHandler,"stream_message",stalled):
        url=native_host.start(data_dir,(APP/"frontend/ui-v1.html").read_text())
        context=browser.new_context()
        page=context.new_page()
        try:
            page.goto(url)
            send=page.locator("#send")
            expect(send).to_be_enabled()
            page.locator("#message").fill("测试未结束的连接")
            start=time.monotonic()
            send.click()
            expect(page.get_by_role("button",name="重试这条问题")).to_be_visible(timeout=28000)
            print("stalled-local-stream",round(time.monotonic()-start,2),flush=True)
            expect(send).to_be_enabled()
            expect(page.locator("#message")).to_have_value("测试未结束的连接")
            page.locator("#message").fill(SPOKEN)
            send.click()
            expect(page.locator("#chat .bot").last).to_contain_text("14.55",timeout=2500)
            print("received-result-before-eof ok",flush=True)
        finally:
            release.set()
            context.close()
            native_host.stop()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--browser",help="Chromium executable")
    parser.add_argument("--video-dir")
    options=parser.parse_args()
    os.environ["PRICEPILOT_SERVICE_URL"]="https://unused.invalid"
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as playwright:
        b=playwright.chromium.launch(executable_path=options.browser,args=["--no-sandbox"])
        try:
            for mobile in (True,False):
                print("mobile" if mobile else "desktop",flush=True)
                check(b,Path(tmp)/str(mobile),mobile,options.video_dir if mobile else None)
            check_stalled_local_stream(b,Path(tmp)/"stream")
        finally:
            b.close()
