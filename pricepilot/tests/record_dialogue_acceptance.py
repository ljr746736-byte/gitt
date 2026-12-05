"""Record the real PricePilot UI against its local HTTP service (Playwright/Chromium)."""
import argparse
import json
import sys
import tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

MESSAGES = [
    "我开服装店，短袖进货价12元，卖19元还是29元？",
    "我不知道",
    "就按默认值",
    "这个不是我希望决定的",
    "先分析，缺失数据以后再补。",
    "刚查到了，包装和运费2元，平台抽成3%，每件至少留7元。"
]
QUESTIONS = ["other_variable_cost","fee_rate_pct","min_unit_contribution","fixed_cost_per_unit",None,None]

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--app",type=Path,required=True,help="Application code from an extracted installer or source checkout")
    parser.add_argument("--chrome",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--mobile",action="store_true",help="Check the same flow in a mobile viewport without a video")
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    sys.path.insert(0,str(args.app.resolve()))
    import native_host
    html=(args.app/"frontend/ui-v1.html").read_text("utf-8")
    width,height=(390,844) if args.mobile else (1440,960)
    size={"width":width,"height":height}
    recording={} if args.mobile else {"record_video_dir":str(args.out),"record_video_size":size}
    rows=[]
    errors=[]
    with tempfile.TemporaryDirectory() as data_dir,sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=str(args.chrome.resolve()))
        context=browser.new_context(viewport=size,locale="zh-CN",is_mobile=args.mobile,has_touch=args.mobile,**recording)
        page=context.new_page()
        page.on("pageerror",lambda err:errors.append(str(err)))
        def pause(ms):
            if not args.mobile: page.wait_for_timeout(ms)
        try:
            page.goto(native_host.start(data_dir,html))
            expect(page.locator("#status")).to_contain_text("可以开始对话")
            pause(1400)
            for i,text in enumerate(MESSAGES):
                if i==5:
                    native_host.stop()
                    page.goto(native_host.start(data_dir,html))
                    expect(page.locator("#report")).to_contain_text("已同意默认值")
                    expect(page.locator("#chat .bubble.user")).to_have_count(5)
                    pause(1500)
                entry=page.locator("#message")
                entry.scroll_into_view_if_needed()
                entry.fill(text)
                pause(1200)
                with page.expect_response(lambda r:r.url.endswith("/api/agent/message") and r.request.method=="POST") as receipt:
                    page.locator("#send").click()
                assert receipt.value.ok
                data=receipt.value.json()
                expect(page.locator("#chat .bubble.bot").last).to_have_text(data["reply"])
                expect(page.locator("#send")).to_be_enabled()
                assert data["state"]["active_field"]==QUESTIONS[i],(text,data["reply"])
                assert data["mode"]=="rules"
                rows.append({"message":text,"reply":data["reply"],"active_field":QUESTIONS[i],
                             "report":data["report"],"questions":[v.get("question_field") for v in data["state"]["history"]
                                                 if v.get("question_field")]})
                pause(2600)
                if i in (4,5):
                    panel=page.locator("#report")
                    panel.evaluate("(node)=>node.scrollIntoView({behavior:'instant',block:'center'})")
                    expect(panel).to_contain_text("参数与假设")
                    if i==4:
                        expect(panel).to_contain_text("15.55 元 − 逐件附加费用")
                        assert len(data["report"]["assumptions"])==1
                        assert len(rows[-1]["questions"])==len(set(rows[-1]["questions"]))==4
                    else:
                        expect(panel).to_contain_text("14.13")
                        assert not data["report"]["assumptions"]
                        assert data["report"]["recommendation"]["price"]==29
                    pause(5200)
            assert not errors,errors
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            (args.out/"ui-transcript.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf-8")
        finally:
            context.close()
            if not args.mobile and page.video:
                page.video.save_as(str(args.out/"capture.webm"))
            native_host.stop()
            browser.close()
    print("PASS: six real UI turns, four distinct questions, restart and correction")

if __name__=="__main__":
    main()
