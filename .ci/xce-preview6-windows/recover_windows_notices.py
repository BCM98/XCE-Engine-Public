import hashlib,json,lzma,struct,sys
raw=sys.stdin.buffer.read(); digest=lambda data:hashlib.sha256(data).hexdigest()
assert digest(raw)=="812faaf6bb9d9c517d00fc69a658fee6f4e07b6a3470179ce1f2a5fe44f2bf2f"
o=raw.index(b"\xef\xbe\xad\xdeNullsoftInst")-4
h=struct.unpack_from("<7I",raw,o); c=raw[o+28:-4]
plain=lzma.LZMADecompressor(format=lzma.FORMAT_RAW,filters=[dict(id=lzma.FILTER_LZMA1,dict_size=int.from_bytes(c[1:5],"little"),lc=c[0]%9,lp=c[0]//9%5,pb=c[0]//45)]).decompress(c[5:],max_length=100*1024*1024)
assert int.from_bytes(plain[:4],"little")==h[5]
i=4+h[5]; blocks={};manifest=None
while i<len(plain):
 n,=struct.unpack_from("<I",plain,i);i+=4
 entry=plain[i:i+n];assert len(entry)==n;i+=n
 blocks[digest(entry)]=entry
 if entry.startswith(b'{\n  "channel": "preview",'):
  m=json.loads(entry)
  if m.get("target")=="Windows-x64":manifest=m
body=blocks[manifest["files"]["CORE-EXTERNAL-NOTICES.txt"]]
header=b"XCE Windows x64 - External dependency license reference\n"
assert body.startswith(header)
original=header[:-1]+b" (review draft)\n"+body[len(header):]
assert digest(original)=="eb638bd6dc5bb3b7cd28cfbfee5cf7abe148be89ed1dc3c0e414f95b9195891a"
sys.stdout.buffer.write(original)
