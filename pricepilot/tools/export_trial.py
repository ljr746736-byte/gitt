"""Export the same quick comparison as a standalone, offline merchant trial."""
import argparse
from pathlib import Path


def export(target):
    original=(Path(__file__).resolve().parents[1]/"frontend"/"ui-v1.html").read_text("utf-8")
    start=original.index('<section class="quick-sheet"')
    card=original[start:original.index('</section>',start)+len('</section>')]
    css=original[original.index('.quick-sheet{'):original.index(':focus-visible{outline:3px solid #377c61')]
    logic=original[original.index('function initQuick(save)'):original.index('const clearQuick=initQuick')]
    html="""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>定价AI · 免安装试价</title>
<style>*{box-sizing:border-box}body{margin:0;background:#fcfcf8;color:#183d30;font:16px/1.55 system-ui,'Microsoft YaHei',sans-serif}
main{max-width:760px;margin:auto;padding:clamp(16px,4vw,32px)}header{font-weight:700;margin:8px 0 24px}footer{font-size:13px;color:#526954}
[hidden]{display:none!important}:focus-visible{outline:3px solid #397b60;outline-offset:2px}
"""+css+"""</style></head><body><main><header>定价AI　·　免安装试价</header>"""+card+"""
<footer>本页在浏览器本地计算。完整应用可补充额外费用、比价，并记录预约和付款。</footer></main><script>
"""+logic+"\ninitQuick(null);</script></body></html>"
    target.write_text(html,encoding="utf-8")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    export(parser.parse_args().output)
