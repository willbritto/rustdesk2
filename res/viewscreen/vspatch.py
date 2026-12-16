#!/usr/bin/env python3
"""Offline binary delta for MSI files. Never installs or executes anything."""
import argparse, hashlib, json, struct, sys
from pathlib import Path
MAX = 200 * 1024 * 1024
BLOCK = 4096
MAGIC = b'VSP1'

def sha(data): return hashlib.sha256(data).hexdigest()
def read(path):
    if not 0 < path.stat().st_size <= MAX: raise ValueError('invalid file size')
    return path.read_bytes()

def make(base, target):
    table = {}
    for i in range(0, len(base)-BLOCK+1, 512):
        table.setdefault(hashlib.sha256(base[i:i+BLOCK]).digest(), i)
    out = bytearray(MAGIC + struct.pack('<II',len(base),len(target)) + bytes.fromhex(sha(base)) + bytes.fromhex(sha(target)))
    literal = bytearray()
    def flush():
        if literal:
            out.extend(b'\x01'+struct.pack('<I',len(literal))+literal)
            literal.clear()
    for i in range(0,len(target),BLOCK):
        chunk=target[i:i+BLOCK]
        j=table.get(hashlib.sha256(chunk).digest()) if len(chunk)==BLOCK else None
        if j is not None and base[j:j+len(chunk)]==chunk:
            flush(); out.extend(b'\x00'+struct.pack('<II',len(chunk),j))
        else: literal.extend(chunk)
    flush()
    return bytes(out)

def apply(base, delta):
    if len(delta)<76 or delta[:4]!=MAGIC: raise ValueError('bad header')
    n,m=struct.unpack_from('<II',delta,4)
    if n!=len(base) or not 0<m<=MAX or bytes.fromhex(sha(base))!=delta[12:44]: raise ValueError('wrong base')
    pos=76; out=bytearray(); count=0
    while pos<len(delta):
        count+=1
        if count>200000 or pos+5>len(delta): raise ValueError('bad record')
        typ=delta[pos]; length=struct.unpack_from('<I',delta,pos+1)[0]; pos+=5
        if not 0<length<=m-len(out): raise ValueError('bad length')
        if typ==0:
            if pos+4>len(delta): raise ValueError('truncated copy')
            off=struct.unpack_from('<I',delta,pos)[0]; pos+=4
            if off+length>len(base): raise ValueError('copy out of bounds')
            out.extend(base[off:off+length])
        elif typ==1:
            if pos+length>len(delta): raise ValueError('truncated data')
            out.extend(delta[pos:pos+length]); pos+=length
        else: raise ValueError('bad opcode')
    if len(out)!=m or bytes.fromhex(sha(out))!=delta[44:76]: raise ValueError('wrong target')
    return bytes(out)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('base',type=Path); p.add_argument('target',type=Path); p.add_argument('output',type=Path)
    p.add_argument('--base-build',type=int,required=True); p.add_argument('--target-build',type=int,required=True)
    a=p.parse_args()
    if not 5<=a.base_build<a.target_build<=999999: p.error('invalid builds')
    expected=f'viewScreen-r{a.base_build}-to-r{a.target_build}.vspatch'
    if a.output.name!=expected or a.output.exists(): p.error('expected new output '+expected)
    base,target=read(a.base),read(a.target)
    if not all(x.startswith(bytes.fromhex('d0cf11e0a1b11ae1')) for x in (base,target)): p.error('expected MSI files')
    delta=make(base,target)
    if apply(base,delta)!=target: raise ValueError('roundtrip failed')
    if len(delta)>=len(target)*.85:
        print(f'No patch published: {len(delta):,} / {len(target):,} bytes; full MSI preferable.')
        return
    a.output.write_bytes(delta)
    print(json.dumps(dict(base_build=a.base_build,base_sha256=sha(base),filename=expected,size=len(delta),sha256=sha(delta),target_sha256=sha(target)),indent=2))
if __name__=='__main__': main()
