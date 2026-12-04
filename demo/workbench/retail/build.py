"""Build a self-contained HTML artifact and a WeChat-friendly archive."""
from pathlib import Path
import base64, json, sys, zipfile
root=Path(__file__).resolve().parent
out=Path(sys.argv[1])
out.mkdir(parents=True,exist_ok=True)
shop=(root/'layout.html').read_text(encoding='utf-8')
photos={p.stem:'data:image/webp;base64,'+base64.b64encode(p.read_bytes()).decode() for p in sorted((root/'images').glob('*.webp'))}
assert len(photos)==3
for key,asset in [('STYLE','theme.css'),('MODEL','model.js'),('CSV','csv.js'),('UI','ui.js')]:
    shop=shop.replace('/*__'+key+'__*/',(root/asset).read_text(encoding='utf-8'))
shop=shop.replace('/*__PHOTOS__*/',json.dumps(photos))
shop=shop.replace('/*__SAMPLE__*/',json.dumps((root/'example-quotes.csv').read_text(encoding='utf-8')))
page=out/'PricePilot-Retail.html'
page.write_text(shop,encoding='utf-8')
with zipfile.ZipFile(out/'PricePilot-Retail.zip','w',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
    z.write(page,page.name)
    z.write(root/'assistant_server.py','assistant_server.py')
    z.writestr('Start-Local-AI.cmd',(root/'Start-Local-AI.cmd').read_text().replace('\n','\r\n').encode('ascii'))
    z.write(root/'使用说明.txt','使用说明.txt')
    z.write(root/'example-quotes.csv','example-quotes.csv')
with zipfile.ZipFile(out/'PricePilot-Retail.zip') as z:
    assert z.testzip() is None and z.read(page.name)==page.read_bytes()
