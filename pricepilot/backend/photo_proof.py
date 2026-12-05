"""Local, optional scan evidence. Image bytes are separate from conversations."""
import base64
import hashlib


def prepare(data, source, fields, raw_text, original):
    if source not in ("tag","invoice") or not isinstance(data,str) or len(data)>6_100_000:
        raise ValueError("请选择吊牌或进货单照片")
    header,sep,encoded=data.partition(",")
    if not sep or header not in {"data:image/jpeg;base64","data:image/png;base64","data:image/webp;base64"}:
        raise ValueError("请使用 JPEG、PNG 或 WebP 照片")
    try:
        raw=base64.b64decode(encoded,validate=True)
    except ValueError as exc:
        raise ValueError("照片读取不完整") from exc
    mime=header[5:-7]
    valid=(mime=="image/jpeg" and raw.startswith(b"\xff\xd8\xff") or
           mime=="image/png" and raw.startswith(b"\x89PNG\r\n\x1a\n") or
           mime=="image/webp" and raw[:4]==b"RIFF" and raw[8:12]==b"WEBP")
    if not valid:
        raise ValueError("图片内容与文件格式不符")
    key=hashlib.sha256(raw).hexdigest()
    metadata=dict(id=key,source=source,fields=fields,raw_text=str(raw_text or "")[:6000],original=original is True)
    return key,mime,raw,metadata


def save(db,sid,proof):
    key,mime,raw=proof
    db.execute("CREATE TABLE IF NOT EXISTS pp_photo (sid TEXT,id TEXT,mime TEXT,photo BLOB, PRIMARY KEY(sid,id))")
    db.execute("INSERT OR IGNORE INTO pp_photo VALUES(?,?,?,?)",(sid,key,mime,raw))


def read(db,sid,key):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pp_photo'").fetchone():
        raise ValueError("未找到本机照片")
    row=db.execute("SELECT mime,photo FROM pp_photo WHERE sid=? AND id=?",(sid,key)).fetchone()
    if not row:
        raise ValueError("未找到本机照片")
    return "data:"+row[0]+";base64,"+base64.b64encode(row[1]).decode("ascii")
