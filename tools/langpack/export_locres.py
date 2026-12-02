"""Export own source/translated DAT to Compact v1 LOCRES for the patcher."""
from pathlib import Path
import argparse, hashlib, json, struct, zlib
import l10n
MAGIC=bytes.fromhex('0e147475674a03fc4a15909dc3377f1b')

class Reader:
    def __init__(self, data):
        self.data, self.pos = data, 0

    def take(self, count):
        if count < 0 or count > len(self.data) - self.pos:
            raise ValueError(f"Dữ liệu bị cắt tại byte {self.pos}")
        value = self.data[self.pos:self.pos + count]
        self.pos += count
        return value

    def i32(self):
        return struct.unpack("<i", self.take(4))[0]

    def string(self):
        n = self.i32()
        if n == 0:
            return ""
        length, enc, end = (n, "utf-8", b"\0") if n > 0 else (-n * 2, "utf-16le", b"\0\0")
        raw = self.take(length)
        if not raw.endswith(end):
            raise ValueError("FString thiếu ký tự kết thúc")
        value = raw[:-len(end)].decode(enc, errors="strict")
        if "\0" in value:
            raise ValueError("FString chứa NUL bên trong")
        return value

def read_locres(data):
    r=Reader(data)
    if r.take(16)!=MAGIC or r.take(1)!=b'\x01':
        raise ValueError('Expected Compact locres v1')
    table_offset=struct.unpack('<q',r.take(8))[0]
    count=r.i32()
    if not 0<=count<=1000:raise ValueError('Namespace count')
    pending=[];seen=set()
    for _ in range(count):
        ns=r.string();cnt=r.i32()
        if not 0<=cnt<=1000000:raise ValueError('Entry count')
        for _ in range(cnt):
            key=r.string();h=struct.unpack('<I',r.take(4))[0];idx=r.i32()
            if (ns,key) in seen:raise ValueError('Duplicate key')
            seen.add((ns,key));pending.append((ns,key,h,idx))
    if r.pos!=table_offset:raise ValueError('String table offset')
    cnt=r.i32()
    if not 0<=cnt<=1000000:raise ValueError('String table count')
    texts=[r.string() for _ in range(cnt)]
    if r.pos!=len(data):raise ValueError('Trailing bytes')
    if any(not 0<=i<len(texts) for _,_,_,i in pending):raise ValueError('String table index')
    return [(ns,k,h,texts[i]) for ns,k,h,i in pending]

def source_crc(text):
    # FCrc::StrCrc32 processes each UTF-16 code unit as a 32-bit value.
    raw=text.encode('utf-16-le'); padded=bytearray(len(raw)*2)
    padded[0::4]=raw[0::2];padded[1::4]=raw[1::2]
    return zlib.crc32(padded)

def fstring(text):
    if '\0' in text:raise ValueError('Embedded NUL')
    if text.isascii():
        b=text.encode('ascii')+b'\0';return struct.pack('<i',len(b))+b
    b=text.encode('utf-16-le')+b'\0\0';return struct.pack('<i',-len(b)//2)+b

def build(rows):
    namespace='AION2'; index=bytearray(struct.pack('<I',1)+fstring(namespace)+struct.pack('<I',len(rows)))
    pool=[];lookup={}
    for key,h,text in rows:
        if text not in lookup:lookup[text]=len(pool);pool.append(text)
        index.extend(fstring(key)+struct.pack('<Ii',h,lookup[text]))
    table=bytearray(struct.pack('<I',len(pool)))
    for text in pool:table.extend(fstring(text))
    return MAGIC+b'\x01'+struct.pack('<q',25+len(index))+index+table

def main():
    ap=argparse.ArgumentParser(description="Xuất LOCRES từ DAT gốc và DAT đã dịch")
    ap.add_argument("source",type=Path)
    ap.add_argument("translation",type=Path)
    ap.add_argument("output",type=Path,help="Engine.locres dùng để build EXE")
    ap.add_argument("--keys")
    args=ap.parse_args()
    keys=l10n.load_keys(args.keys)
    sn,source=l10n.parse(l10n.decrypt(args.source.read_bytes(),"en-US",keys))
    tn,target=l10n.parse(l10n.decrypt(args.translation.read_bytes(),"en-US",keys))
    if sn!='AION2' or tn!=sn: raise ValueError("Namespace khác AION2")
    sm=dict(source);tm=dict(target)
    if len(sm)!=len(source) or len(tm)!=len(target): raise ValueError("ID trùng")
    if sm.keys()!=tm.keys(): raise ValueError("Hai bộ ID khác nhau; đồng bộ bản dịch trước")
    rows=[(k,source_crc(v),tm[k]) for k,v in source]
    data=build(rows)
    if read_locres(data)!=[('AION2',k,h,t) for k,h,t in rows]: raise ValueError("LOCRES roundtrip mismatch")
    args.output.parent.mkdir(parents=True,exist_ok=True)
    staged=args.output.with_suffix(args.output.suffix+'.tmp')
    staged.write_bytes(data)
    if staged.read_bytes()!=data: raise IOError("Readback mismatch")
    staged.replace(args.output)
    print(json.dumps({'entries':len(rows),'locres_sha256':hashlib.sha256(data).hexdigest(),'locres_bytes':len(data)}))

if __name__=='__main__': main()
