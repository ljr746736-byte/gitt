"""Run release-to-release chat acceptance with a private test feed and optional video."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from zipfile import ZipFile

FEED = Path(__file__).resolve().parents[2] / "updates"
OLD = "1.7.3"
NEW = "1.7.4"
START = "我卖短袖，进价12元，包装1元，平台抽成5%。卖19元或29元，每卖一件分别能剩多少钱？"
CASES = {
    "原会话续算":[
        ("如果29元一天卖10件，换成19元，一天要卖多少件才能留下同样多的钱？", ["145.50","至少卖 29 件"]),
        ("更正一下，抽成从5%改成8%，其他不变。19元和29元每件各剩多少？", ["8%","4.48","13.68"]),
        ("29元一天卖10件，降到19元，要卖几件才追平？", ["136.80","至少卖 31 件"])],
    "附加费用未知":[
        ("我刚开服装店，短袖进价12元，想卖19或29元。包装和手续费都不知道，先帮我算。", ["7 元","17 元","还要"]),
        ("我没有概念，先跳过。今天上架我应该挂几块？第一天要记什么？", ["试水","看过","付款"])],
    "试穿反馈":[("我店里短袖进价12元，标29元。昨天10人试穿，2人买，3人说贵，另外5人说尺码不合。明天要降到19元吗？", ["维持 29","20%","5 人","3 人","尺码","可比时段","恢复原价"])],
    "券的承担方":[
        ("我的短袖进价12元，包装1元，没有抽成。标价29元，顾客用5元券，这5元平台全额补给我。每卖一件店里能留下多少钱？", ["实付 24","16.00"]),
        ("如果改成店里自己承担这5元券，其他都不变，每件还能留多少？", ["原约定","16.00","11.00"])],
    "订金与备货":[("想进一批亚麻衬衫，进价42元。问了10位顾客，8人说卖79元会买，只有2人付了订金。我能按8单备货吗？明天在店里怎么验证？", ["别按 8 单","2 人付了订金","尾款","取消"])],
    "市场证据缺失":[("帮我查一件海澜之家纯棉短袖的券后价和缩水评价。告诉我哪天、哪家店、有什么用券条件。没有同款就明说。", ["海纳","未连接"])],
    "实付试卖":[(START, ["5.05","14.55"]),
        ("可比时段，同款同渠道，19元档100人进店，成交10件；29元档100人进店，成交5件。两档哪个值得继续试？", ["50.50","72.75","29 元档的每百人贡献较高"]),
        ("同等条件，19元档100人进店，成交20件；29元档100人进店，成交5件。明天怎么做？", ["101.00","72.75","19 元档的每百人贡献较高"]),
        ("有一档断码，19元档100人进店，成交20件；29元档100人进店，成交5件。", ["先维持","可比"])],
    "亏损档位":[("外套进价31元，包装2元，没有抽成。卖32元或48元，每件剩多少？", ["-1.00","15.00"]),
         ("48元每天卖3件，降到32元要卖几件才追平？", ["-1.00","卖再多","45.00"])],
}

def run_host(root, data, feed):
    sys.path.insert(0,str(root))
    from native_host import start, stop
    from windows_update import WindowsUpdates
    def fetch(name, limit):
        body = (feed/name).read_bytes()
        assert len(body) <= limit
        return body
    restarted = threading.Event()
    updates = WindowsUpdates(data,(root/"VERSION").read_text().strip(),restarted.set,fetch)
    print(start(data/"private",(root/"frontend/ui-v1.html").read_text(encoding="utf-8"),updates),flush=True)
    restarted.wait()
    stop()

@contextmanager
def host(root,data,feed):
    env = {k:v for k,v in os.environ.items() if k not in {"OPENAI_API_KEY","SMZDM_API_KEY"}}
    child = subprocess.Popen([sys.executable,__file__,"--host",str(root),str(data),str(feed)],stdout=subprocess.PIPE,text=True,env=env)
    try:
        yield child.stdout.readline().strip(),child
    finally:
        if child.poll() is None:
            child.terminate()
        child.wait(timeout=12)

def verify(args):
    from playwright.sync_api import sync_playwright, expect
    out = args.output.resolve()
    out.mkdir(parents=True,exist_ok=True)
    log = []
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        work=Path(tmp)
        old=work/OLD
        with ZipFile(FEED/f"pricepilot-{OLD}.zip") as z:
            z.extractall(old)
        data=work/"account"
        launch={"executable_path":args.chromium} if args.chromium else {}
        browser=pw.chromium.launch(**launch)
        size={"width":1280,"height":820}
        opts={"record_video_dir":str(work/"video"),"record_video_size":size} if args.video else {}
        ctx=browser.new_context(viewport=size,locale="zh-CN",**opts)
        page=ctx.new_page()
        errors=[]
        page.on("pageerror",lambda e: errors.append(str(e)))
        def send(case,question,required):
            messages=page.locator(".bubble.bot")
            count=messages.count()
            page.locator("#message").fill(question)
            page.locator("#send").click()
            expect(messages).to_have_count(count+1,timeout=15000)
            expect(page.locator("#send")).to_be_enabled()
            answer=messages.last.inner_text()
            for term in required:
                assert term in answer,(case,question,term,answer)
            log.append({"scenario":case,"question":question,"answer":answer})
            if args.video: page.wait_for_timeout(1300)
        def settings():
            page.locator("#app-settings").click()
            page.locator("#settings-updates").click()
        with host(old,data,FEED) as (url,proc):
            page.goto(url)
            expect(page.locator("#send")).to_be_enabled()
            send("升级前基线",START,["5.05","14.55"])
            settings()
            expect(page.locator("#update-current")).to_have_text(OLD)
            expect(page.locator("#update-apply")).to_be_visible()
            if args.video: page.wait_for_timeout(1250)
            page.locator("#update-apply").click()
            expect(page.locator("#update-restart")).to_be_visible()
            page.locator("#update-restart").click()
            proc.wait(timeout=12)
        installed=data/"updates"/"versions"/NEW
        sha=json.loads((FEED/"windows.json").read_bytes())["sha256"]
        assert (installed/".digest").read_text()==sha==hashlib.sha256((FEED/f"pricepilot-{NEW}.zip").read_bytes()).hexdigest()
        with host(installed,data,FEED) as (url,proc):
            page.goto(url)
            expect(page.locator(".bubble.bot")).to_have_count(1)
            expect(page.locator(".bubble.bot")).to_contain_text("5.05")
            settings()
            expect(page.locator("#update-current")).to_have_text(NEW)
            expect(page.locator("#update-state")).to_contain_text("频道版本 "+NEW)
            if args.video: page.wait_for_timeout(1250)
            page.locator("#update-close").click()
            for index,(case,turns) in enumerate(CASES.items()):
                if index:
                    page.locator("#reset").click()
                    expect(page.locator(".bubble.bot")).to_have_count(0)
                for question,required in turns: send(case,question,required)
            assert not errors, errors
        video=page.video
        ctx.close()
        if video: video.save_as(str(out/"merchant-update.webm"))
        browser.close()
    (out/"results.json").write_text(json.dumps(dict(old=OLD,new=NEW,channel="test",sha256=sha,turns=log,page_errors=errors),ensure_ascii=False,indent=2),encoding="utf-8")
    print(f"PASS {len(CASES)} merchant scenarios, {len(log)} messages including migration baseline; {OLD} -> {NEW}; no page errors")

if __name__=="__main__":
    if len(sys.argv)>1 and sys.argv[1]=="--host":
        run_host(*map(Path,sys.argv[2:]))
    else:
        parser=argparse.ArgumentParser()
        parser.add_argument("--chromium")
        parser.add_argument("--video",action="store_true")
        parser.add_argument("--output",required=True,type=Path)
        verify(parser.parse_args())
