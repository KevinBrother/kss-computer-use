"""Read-only owner/geometry guard for one freshly spawned fixture. No window titles."""
import ctypes as C
import sys
import subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts/settle'))
import mac_fixture_guard as g
number=g.P.in_dll(g.cg,'kCGWindowNumber').value

class Stop(RuntimeError): pass

def need(ok, code):
    if not ok: raise Stop(code)

def intersect(a,b):
    x,y=max(a[0],b[0]),max(a[1],b[1]); r,d=min(a[2],b[2]),min(a[3],b[3]);return (x,y,r,d) if x<r and y<d else None

def primary():
    d=g.bounds(g.primary());return (d.p.x,d.p.y,d.p.x+d.s.w,d.p.y+d.s.h)

def full_primary(box,screen):
    overlap=intersect(box,screen);need(overlap,'not_primary');need(overlap==box,'partly_off_primary');return box

def chrome_position(screen):
    x,y,r,b=screen;w,h=1152,720
    need(r-x>=w+40 and b-y>=h+100,'primary_too_small_for_app_window')
    return ['--window-size=%d,%d'%(w,h),'--window-position=%d,%d'%(round((x+r-w)/2),round((y+b-h)/2))]

def system_pointer(pid,layer,box):
    # Quartz cursorWindow level key is 19; never exempt any other level/process.
    level=g.bind(g.cg,'CGWindowLevelForKey',g.I,g.I)(19)
    if layer!=level or not (0<box[2]-box[0]<=64 and 0<box[3]-box[1]<=64):return False
    path=subprocess.run(['/bin/ps','-p',str(pid),'-o','comm='],capture_output=True,timeout=2)
    if path.returncode or path.stdout.strip()!=b'/System/Library/PrivateFrameworks/SkyLight.framework/Resources/WindowServer':return False
    ev=g.event_create(None)
    if not ev:return False
    try:
        pt=g.event_point(ev);return box[0]<=pt.x<box[2] and box[1]<=pt.y<box[3]
    finally:g.release(ev)

def view(pid):
    need(g.front_pid()==pid,'not_own_foreground'); screen=primary();others=[]
    wins=g.winfo(1|16,0);need(wins,'no_window_list')
    try:
        for i in range(g.count(wins)):
            win=g.item(wins,i);owner=g.I();layer=g.I();r=g.Rect()
            need(g.num(g.field(win,g.key['OwnerPID']),3,C.byref(owner)) and g.num(g.field(win,g.key['Layer']),3,C.byref(layer)) and g.rect(g.field(win,g.key['Bounds']),C.byref(r)),'bad_window_info')
            box=(r.p.x,r.p.y,r.p.x+r.s.w,r.p.y+r.s.h)
            if owner.value==pid and layer.value==0 and r.s.w>=800 and r.s.h>=320:
                box=full_primary(box,screen)
                # Skip title/menu chrome. Include all visible fields and status in owned area.
                inner=(box[0]+6,box[1]+30,box[2]-6,box[3]-6)
                for o,lev,own in others:
                    if intersect(o,inner):raise Stop('overlay_over_fixture_layer_%d_%s_size_%dx%d' % (lev,'own' if own else 'foreign',o[2]-o[0],o[3]-o[1]))
                wid=g.I();need(g.num(g.field(win,number),3,C.byref(wid)) and wid.value>0,'bad_window_number');return (inner,wid.value)
            if layer.value>=0 and not system_pointer(owner.value,layer.value,box):others.append((box,layer.value,owner.value==pid))
        raise Stop('own_window_not_found')
    finally:g.release(wins)

def crop_box(meta,win):
    x,y,r,b=primary();w,h=meta['width_px'],meta['height_px']
    return tuple(round((v-(x if i%2==0 else y))*(w/(r-x) if i%2==0 else h/(b-y))) for i,v in enumerate(win))

def pointer_at(pos,meta):return g.pointer_on(pos,meta)
