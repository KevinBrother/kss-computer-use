"""Only inspect PID, layer and geometry; never access user window titles/content."""
import ctypes as C
from ctypes.util import find_library
from pathlib import Path
import subprocess
import tempfile
import time
from contextlib import contextmanager

P, I, U, D = C.c_void_p, C.c_int32, C.c_uint32, C.c_double
class Point(C.Structure): _fields_ = [('x', D), ('y', D)]
class Size(C.Structure): _fields_ = [('w', D), ('h', D)]
class Rect(C.Structure): _fields_ = [('p', Point), ('s', Size)]

def bind(lib, name, ret, *args):
    f = getattr(lib, name); f.restype = ret; f.argtypes = list(args); return f

cf, cg = [C.CDLL(find_library(v)) for v in ['CoreFoundation','CoreGraphics']]
carbon = C.CDLL(find_library('Carbon'))
class Serial(C.Structure): _fields_ = [('high', U), ('low', U)]
current = bind(carbon,'GetFrontProcess',I,C.POINTER(Serial))
lookup_pid = bind(carbon,'GetProcessPID',I,C.POINTER(Serial),C.POINTER(I))
count = bind(cf,'CFArrayGetCount',C.c_long,P); item = bind(cf,'CFArrayGetValueAtIndex',P,P,C.c_long)
field = bind(cf,'CFDictionaryGetValue',P,P,P); num = bind(cf,'CFNumberGetValue',C.c_bool,P,C.c_int,P)
release = bind(cf,'CFRelease',None,P)
winfo = bind(cg,'CGWindowListCopyWindowInfo',P,U,U); rect = bind(cg,'CGRectMakeWithDictionaryRepresentation',C.c_bool,P,C.POINTER(Rect))
primary = bind(cg,'CGMainDisplayID',U); bounds = bind(cg,'CGDisplayBounds',Rect,U)
key = {k:P.in_dll(cg,'kCGWindow'+k).value for k in ('OwnerPID','Layer','Bounds')}

def front_pid():
    psn, pid = Serial(), I()
    return pid.value if current(C.byref(psn)) == 0 and lookup_pid(C.byref(psn),C.byref(pid)) == 0 else None

event_create = bind(cg,'CGEventCreate',P,P)
event_point = bind(cg,'CGEventGetLocation',Point,P)
def pointer_on(position, meta):
    event = event_create(None)
    if not event: return False
    try:
        pt=event_point(event); display=bounds(primary())
        return max(abs((pt.x-display.p.x)*meta['width_px']/display.s.w-position[0]),
                   abs((pt.y-display.p.y)*meta['height_px']/display.s.h-position[1])) <= 2
    finally: release(event)

def owns_screen(pid):
    """Frontmost, visibly covering whole primary; reject other overlying app windows."""
    if front_pid() != pid: return False
    main = bounds(primary()); windows = winfo(1 | 16, 0)  # on-screen; omit desktop elements
    if not windows: return False
    try:
        for i in range(count(windows)):
            w = item(windows,i); layer, owner = I(), I(); r = Rect()
            if not (num(field(w,key['Layer']),3,C.byref(layer)) and num(field(w,key['OwnerPID']),3,C.byref(owner)) and rect(field(w,key['Bounds']),C.byref(r))): return False
            if layer.value != 0: continue
            overlap = (min(main.p.x+main.s.w,r.p.x+r.s.w)-max(main.p.x,r.p.x),min(main.p.y+main.s.h,r.p.y+r.s.h)-max(main.p.y,r.p.y))
            if min(overlap) <= 0: continue
            if owner.value != pid: return False
            if overlap[0] >= main.s.w-1 and overlap[1] >= main.s.h-1: return True
            # Chrome may own an additional partial toolbar above its fullscreen window.
        return False
    finally: release(windows)

@contextmanager
def kiosk(fixture, mode):
    assert mode in ('immediate','delayed','staged','unchanged')
    chrome='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
    with tempfile.TemporaryDirectory(prefix='kss-settle-chrome-') as tmp:
        p=subprocess.Popen([chrome,'--user-data-dir='+tmp,'--no-first-run','--no-default-browser-check','--disable-sync','--disable-background-networking','--disable-extensions','--disable-session-crashed-bubble','--noerrdialogs','--force-color-profile=srgb','--window-position=0,0','--kiosk',Path(fixture).resolve(strict=True).as_uri()+'#'+mode],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            limit=time.monotonic()+14
            while not owns_screen(p.pid):
                if p.poll() is not None or time.monotonic()>limit: raise RuntimeError('own kiosk does not exclusively cover primary; no screenshot/input')
                time.sleep(.1)
            time.sleep(.35)  # startup animation only; outside timed calls
            if not owns_screen(p.pid): raise RuntimeError('own kiosk lost primary')
            yield p
        finally:
            if p.poll() is None:
                p.terminate(); p.wait(timeout=12)  # only the exact app process we spawned
