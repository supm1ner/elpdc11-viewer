#!/usr/bin/env python3
"""Read the actual PE import table. Fail closed: no ordinals, delay loads, or new imports."""
import hashlib, struct, sys
from pathlib import Path
b = Path(sys.argv[1]).read_bytes()
def u16(i): return struct.unpack_from('<H', b, i)[0]
def u32(i): return struct.unpack_from('<I', b, i)[0]
def txt(i): return b[i:b.index(b'\0',i)].decode('ascii')
pe=u32(0x3c);h=pe+24
assert b[:2]==b'MZ' and b[pe:pe+4]==b'PE\0\0'
assert u16(pe+4)==0x14c and u16(h)==0x10b, 'not a native i386 PE32'
assert tuple(u16(h+i) for i in [40,42,48,50,68])==(5,1,5,1,2), 'not XP-compatible GUI subsystem'
assert u32(h+16)!=0 and u32(h+92)>=16
assert u32(h+96+13*8)==0 and u32(h+96+14*8)==0, 'delay-load or managed runtime'
s=h+u16(pe+20)
secs=[(u32(i+12),u32(i+16),u32(i+20),u32(i+36)) for i in range(s,s+40*u16(pe+6),40)]
def off(r):
    for va,n,ptr,_ in secs:
        if va<=r<va+n:return ptr+r-va
    raise ValueError(f'bad RVA {r:08x}')
assert any(va<=u32(h+16)<va+n and f&0x20000000 for va,n,ptr,f in secs), 'entry not executable'
allow = {
 'kernel32.dll':'ExitProcess GetCommandLineW GetModuleHandleW GetProcessHeap GetTickCount HeapAlloc HeapFree MulDiv InitializeCriticalSectionAndSpinCount EnterCriticalSection LeaveCriticalSection DeleteCriticalSection TryEnterCriticalSection InterlockedIncrement InterlockedDecrement',
 'user32.dll':'BeginPaint CreateWindowExW DefWindowProcW DispatchMessageW DrawTextW EnableWindow EndPaint FillRect GetClientRect GetFocus GetMessageW GetMonitorInfoW GetWindowRect InvalidateRect IsDialogMessageW KillTimer LoadCursorW LoadIconW MonitorFromWindow MoveWindow PostQuitMessage RegisterClassW SendMessageW SetFocus SetTimer SetWindowLongW SetWindowPos SetWindowTextW ShowWindow TranslateMessage UpdateWindow wsprintfW',
 'gdi32.dll':'GetStockObject SelectObject SetBkMode SetStretchBltMode SetTextColor StretchDIBits',
 'ole32.dll':'CoCreateInstance CoInitializeEx CoTaskMemFree CoUninitialize',
 'oleaut32.dll':'VariantInit VariantClear'}
p=off(u32(h+104));seen=set();count=0
while u32(p) or u32(p+12):
    dll=txt(off(u32(p+12))).lower()
    assert dll in allow and dll not in seen, dll
    seen.add(dll);j=off(u32(p) or u32(p+16));names=[]
    while u32(j):
        a=u32(j);assert not a&0x80000000,'ordinal import'
        sym=txt(off(a)+2);assert sym in allow[dll].split(),f'{dll}!{sym}';names.append(sym);j+=4
    count+=len(names);print(dll,', '.join(names));p+=20
assert seen==set(allow)
print(f'OK: PE32/i386 GUI 5.01, {count} imports, {len(b)} bytes, SHA256 {hashlib.sha256(b).hexdigest()}')
