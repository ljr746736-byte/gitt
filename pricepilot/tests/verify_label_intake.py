"""Run the real intake form and native_host, with local OCR and controlled market responses."""
import argparse
import io
import os
import tempfile
from pathlib import Path
import sys
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import expect, sync_playwright

APP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(APP))
import native_host


def label(lines):
    im=Image.new("RGB",(1120, max(200,45+65*len(lines))),"white")
    draw=ImageDraw.Draw(im)
    font=ImageFont.truetype("DejaVuSans.ttf",42)
    for i,line in enumerate(lines):
        draw.text((32,15+i*65),line,font=font,fill="black")
    b=io.BytesIO()
    im.save(b,format="JPEG",quality=90)
    return {"name":"product.jpg","mimeType":"image/jpeg","buffer":b.getvalue()}


def session(browser,folder,mobile):
    url=native_host.start(folder,(APP/"frontend/ui-v1.html").read_text())
    device=native_host._active.device
    queries=[]
    def search(query,*args):
        queries.append(query)
        return {"snapshot":{"offers":[{"title":"K2 Pro Mechanical Keyboard","url":"https://example.com/k2","price":99,"source":"测试商店"}]}}
    device.chat_lookup=search
    page=browser.new_page(viewport={"width":390 if mobile else 1280,"height":844 if mobile else 800},is_mobile=mobile,has_touch=mobile)
    errors=[]
    page.on("pageerror",lambda err:errors.append(str(err)))
    sent=[]
    page.on("request",lambda req:sent.append(req.post_data_json) if req.method=="POST" and req.url.endswith("agent/message") else None)
    try:
        page.goto(url)
        page.locator('.compose-tools [data-intake="tag"]').click()
        upload=page.locator("#doc-photo")
        confirm=page.locator("#confirm-intake")
        upload.set_input_files(label(["Product name: Mechanical Keyboard","Model: K2 Pro","Brand: North Bay"]))
        expect(page.locator("#fi-style_code")).to_have_value("K2 Pro",timeout=15000)
        expect(page.locator("#label-items")).to_contain_text("测试商店")
        expect(page.locator("#fi-unit_cost")).to_have_value("")
        assert not any(p.get("action")=="capture" for p in sent)
        assert len(queries)==1
        confirm.click()
        expect(page.locator("#intake-panel")).not_to_be_visible()
        expect(page.locator("#profile")).to_contain_text("K2 Pro")
        print("商品标签自动识别、查价和确认",queries[-1],flush=True)
        page.locator("#reset").click()
        expect(page.locator("#profile")).not_to_contain_text("K2 Pro")
        page.locator('.compose-tools [data-intake="tag"]').click()
        page.locator("#intake-source").select_option("invoice")
        upload.set_input_files(label(["Product name: Oat Flakes","Unit cost: 8","Qty: 10","Product name: Dish Soap","Unit cost: 9","Qty: 2"]))
        expect(page.locator("#scan-row")).to_be_visible(timeout=15000)
        confirm.click()
        expect(page.locator("#intake-hint")).to_contain_text("先选中")
        page.locator("#scan-row").select_option("1")
        expect(page.locator("#fi-unit_cost")).to_have_value("9")
        expect(page.locator("#fi-name")).to_have_value("Dish Soap")
        assert len(queries)==1
        print("多商品进货单选中第二行，进价9，数量2",flush=True)
        page.locator("#intake-source").select_option("tag")
        upload.set_input_files(label([]))
        expect(page.locator("#intake-hint")).to_contain_text("没有读到", timeout=15000)
        count=sum(p.get("action")=="capture" for p in sent)
        confirm.click()
        expect(page.locator("#intake-hint")).to_contain_text("重拍")
        assert sum(p.get("action")=="capture" for p in sent)==count
        assert len(queries)==1
        print("空白图不提交、不联网、不保存上次商品",flush=True)
        page.locator("#scan-mode").select_option("cloud")
        expect(page.locator("#intake-hint")).to_contain_text("照片尚未识别")
        expect(confirm).to_be_enabled()
        print("联网识图失败时可以重试或者更换照片",flush=True)
        assert not errors,errors
    finally:
        page.close()
        native_host.stop()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--browser")
    options=parser.parse_args()
    os.environ["PRICEPILOT_SERVICE_URL"]=""
    with tempfile.TemporaryDirectory() as temp, sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=options.browser,args=["--no-sandbox"])
        try:
            for mobile in (True,False):
                print("手机尺寸" if mobile else "电脑尺寸",flush=True)
                session(browser,Path(temp)/str(mobile),mobile)
        finally:
            browser.close()
