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
OLD = "1.7.6"
NEW = "1.7.7"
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

CASES["退货与更正"]=[(START, ["5.05", "14.55"]),
 ("同等条件，19元档100人进店，成交20件，其中退了12件；29元档100人进店，成交5件。",["40.40","72.75","29 元档的每百人贡献较高"]),
 ("更正，19元那档共退了2件。", ["90.90","19 元档的每百人贡献较高"])]
CASES["模拟试卖"]=[(START,["5.05"]),("模拟数据，同等条件，19元档100人进店，成交20件；29元档100人进店，成交5件。",["仅作试算","实际客流"])]
# Synthetic store file generated with the team's garment.exportData (c0d25a5).
GARMENT = {'Product': {'id': 'coat', 'name': '羽绒服', 'intake': '我进了20件羽绒服，拿货价360元', 'purchase_quantity': 20, 'brand': '门店试用', 'style_code': 'YR-01', 'store_sku': '', 'supplier': '', 'specifications': '', 'attributes': '', 'purchase_per_piece_yuan': 360, 'stated_unit_variable_cost_yuan': None, 'other_variable_cost_per_piece_yuan': 20, 'fee_rate_pct': 2, 'photo_sources': [], 'break_even_yuan': 387.76, 'fixed_cost_included': False}, 'currency': 'CNY', 'MarketQuote': [{'id': 'same', 'product_id': 'coat', 'source': '门店 A', 'match_type': 'exact', 'price_type': 'public', 'listing_price_yuan': 399, 'member_price_yuan': None, 'shipping_yuan': 5, 'reviewed_at': '2026-12-05', 'exclusion_reason': None, 'used_in_reference': True, 'selected_price_evidence': True}, {'id': 'member', 'product_id': 'coat', 'source': '门店 B', 'match_type': 'exact', 'price_type': 'conditional', 'listing_price_yuan': 289, 'member_price_yuan': 269, 'shipping_yuan': 0, 'conditions': '需会员', 'reviewed_at': '2026-12-05', 'exclusion_reason': '仅作条件价或待核实报价', 'used_in_reference': False, 'selected_price_evidence': False}], 'SalesObservation': [{'id': 's1', 'product_id': 'coat', 'date': '2026-12-05', 'store': '门店 A', 'source': '收银', 'units_sold': 2, 'net_revenue_yuan': 760, 'discount_total_yuan': 20, 'refund_total_yuan': 20, 'variable_cost_total_yuan': 710, 'fee_included_yuan': 0, 'recorded_fee_rate_pct': 0, 'actual_unit_price_yuan': 400, 'net_average_per_piece_yuan': 380, 'contribution_yuan': 50}]}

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
        def hold():
            if args.video: page.wait_for_timeout(950)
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
            page.locator("#reset").click()
            expect(page.locator(".bubble.bot")).to_have_count(0)
            page.locator("#other-tools summary").click()
            page.locator("#open-team").click()
            page.locator("#team-file").set_input_files(dict(name="garment.json",mimeType="application/json",buffer=json.dumps(GARMENT,ensure_ascii=False).encode()))
            expect(page.locator("#team-preview")).to_contain_text("404")
            page.locator("#team-accept").click()
            expect(page.locator("#team-panel")).not_to_be_visible()
            page.locator("#open-shop-quote").click()
            expect(page.locator("#shop-summary")).to_contain_text("404")
            expect(page.locator("#shop-rows")).to_contain_text("会员")
            hold()
            page.locator("#shop-sale-tab").click()
            expect(page.locator("#shop-summary")).to_contain_text("760.00")
            for field,value in {"source":"验收小票","price":"29","units":"10","discount":"20","refund":"29","net":"260","cost":"130"}.items():
                page.locator("#ss-"+field).fill(value)
            page.locator("#shop-sale button").click()
            expect(page.locator("#shop-status")).to_contain_text("241.00")
            page.locator("#ss-net").fill("241")
            page.locator("#shop-sale button").click()
            expect(page.locator("#shop-summary")).to_contain_text("1001.00")
            hold()
            page.locator('[data-close="shop-panel"]').click()
            page.locator("#open-compete").click()
            expect(page.locator("#cp-peer")).to_have_value("404")
            for field,value in {"reference":"404","prices":"399，419","stock":"15"}.items():
                page.locator("#cp-"+field).fill(value)
            for field,value in {"own":"10","peer":"10","outside":"10","half":"30"}.items():
                page.locator('[data-field="'+field+'"]').fill(value)
            page.locator('#compete-form button[type="submit"]').click()
            expect(page.locator(".bubble.bot").last).to_contain_text("合计贡献")
            hold()
            page.locator("#open-poll").click()
            for key,n in zip("abc",["399","409","419"]): page.locator("#pp-"+key).fill(n)
            page.locator("#poll-create button").click()
            for k in range(3):
                page.locator("#poll-next").click()
                hold()
                page.get_by_role("button",name="愿意买" if k!=1 else "暂时不买",exact=True).click()
                expect(page.locator("#ballot-content")).to_contain_text("已记录")
                page.locator("#ballot-close").click()
            expect(page.locator("#poll-groups")).to_contain_text("0/1")
            hold()
            page.locator("#poll-end").click()
            expect(page.locator("#poll-groups")).to_contain_text("已结束")
            page.locator('[data-close="poll-panel"]').click()
            send("匿名三档询价后的追问","问卷结果怎么样？",["0/1","1/1","口头意愿"])
            page.locator('button[data-intake="tag"]:visible').first.click()
            page.locator("#intake-source").select_option("invoice")
            # Small valid RGB PNG made from a plain synthetic scan.
            import zlib,struct
            def chunk(kind,data):
                return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data)&0xffffffff)
            png=b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",300,1,8,2,0,0,0))
            png+=chunk(b"IDAT",zlib.compress(b"\0"+b"\xff"*900))+chunk(b"IEND",b"")
            page.locator("#doc-photo").set_input_files(dict(name="invoice.png",mimeType="image/png",buffer=png))
            page.locator("#keep-proof").check()
            page.locator("#intake-check summary").click()
            page.locator("#fi-quantity").fill("20")
            page.locator("#confirm-intake").click()
            expect(page.locator("#intake-panel")).not_to_be_visible()
            page.locator('[data-page="products"]:visible').first.click()
            page.get_by_role("button",name="进货单原图",exact=False).click()
            expect(page.locator("#proof-fields")).to_contain_text("采购件数：20")
            assert page.locator("#proof-image").evaluate("(e)=>e.complete && e.naturalWidth===300")
            page.locator('[data-close="proof-panel"]').click()
            page.locator('[data-page="pricing"]:visible').first.click()
            page.locator("#reset").click()
            expect(page.locator(".bubble.bot")).to_have_count(0)
            tools = page.locator("#other-tools")
            if not tools.evaluate("(e)=>e.open"):
                tools.locator("summary").click()
            page.locator("#open-team").click()
            page.locator("#team-file").set_input_files(FEED.parent/"TEAM-EXAMPLE.json")
            expect(page.locator("#team-cost-wrap")).to_be_visible()
            expect(page.locator("#team-accept")).to_be_disabled()
            page.locator("#team-cost").select_option("defer")
            page.locator("#team-accept").click()
            expect(page.locator(".bubble.bot").last).to_contain_text("97.22")
            expect(page.locator(".bubble.bot").last).to_contain_text("95.22")
            send("针织衫成本确认","按整件总额算",["90","95.22"])
            send("针织衫续算","抽成从2%改成3%，再算一次",["93.33"])
            send("报价条件","导入的两家报价分别多少，有什么条件？",["测试店 A","199","测试店 B","169","需会员","模拟"])
            page.reload()
            expect(page.locator("#profile")).to_contain_text("90 元/件")
            drawer=page.locator("#analysis-drawer")
            if not drawer.evaluate("(e)=>e.open"):
                drawer.locator(":scope > summary").click()
            with page.expect_download() as downloaded:
                page.get_by_role("button",name="导出团队核算文件").click()
            saved = out/"confirmed-garment.json"
            downloaded.value.save_as(saved)
            handoff=json.loads(saved.read_bytes())
            assert handoff["TrialPlan"]["custom"]["contribution_per_piece_yuan"]==93.33
            assert handoff["MarketQuote"][0]["source_name"]=="测试店 A"
            assert handoff["competition_scenario"]["stock"] is None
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
