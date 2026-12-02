#!/usr/bin/env python3
"""Opt-in native macOS stdio benchmark. Never persists frames, reads DOM, or replays input."""
import argparse
import base64
import ctypes as C
import io
import json
from pathlib import Path
import sys
import time
from PIL import Image
from pixels import inspect, need
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts/settle'))
from collect_mac import host, sha
import mac_fixture_guard as guard

FIXTURE=ROOT/'examples/acceptance/click-landing/index.html'
PIN='fb2cadd33067637c504f01385ec4f4986def7453a8e3f50017488ddc85f5b17a'
CLOCK=time.perf_counter_ns()
def ms():return round((time.perf_counter_ns()-CLOCK)/1e6,3)

def geometry(meta):
    d=guard.bounds(guard.primary());return [d.p.x,d.p.y,d.s.w,d.s.h], [meta['width_px'],meta['height_px']]

def pointer(meta):
    (x,y,w,h),(iw,ih)=geometry(meta)
    e=guard.event_create(None);need(e,'pointer_unavailable')
    try:p=guard.event_point(e);return {'system_xy':[p.x,p.y],'image_xy':[round((p.x-x)*iw/w,2),round((p.y-y)*ih/h,2)]}
    finally:guard.release(e)

def owned_at(pid,positions,meta):
    # A full-screen normal window alone doesn't exclude floating notifications.
    # Reject any *other* owner above our covering window at either action point.
    need(guard.owns_screen(pid),'own_foreground_lost');(x,y,w,h),(iw,ih)=geometry(meta)
    targets=[(x+px*w/iw,y+py*h/ih) for px,py in positions]
    windows=guard.winfo(1|16,0);need(windows,'window_guard_unavailable')
    try:
        for i in range(guard.count(windows)):
            win=guard.item(windows,i);owner=guard.I();r=guard.Rect();layer=guard.I()
            need(guard.num(guard.field(win,guard.key['OwnerPID']),3,C.byref(owner)) and guard.num(guard.field(win,guard.key['Layer']),3,C.byref(layer)) and guard.rect(guard.field(win,guard.key['Bounds']),C.byref(r)),'window_metadata_missing')
            hits=[r.p.x<=xx<r.p.x+r.s.w and r.p.y<=yy<r.p.y+r.s.h for xx,yy in targets]
            if any(hits):
                need(owner.value==pid,'foreign_window_at_action_point')
                if all(hits) and layer.value==0:return targets
        raise ValueError('fixture_window_missing')
    finally:guard.release(windows)

def frame(c,p,op,opened,record,prior=None,pos=None):
    need(p.poll() is None and guard.owns_screen(p.pid),'foreground_lost')
    args={'session_id':opened['session_id']};kind='observe' if op=='observe' else 'step'
    if op!='observe':
        meta,oldstate,locations=prior
        record.update(image_xy=pos,system_xy=owned_at(p.pid,[pos],meta)[0],basis_sequence=meta['input_sequence'])
        args.update(request_id='landing-'+str(meta['input_sequence']),based_on=meta['observation_id'],action={'kind':op,'position':pos})
    record['start_ms']=ms();reply=c.request('tools/call',{'name':'computer_'+kind,'arguments':args});record['end_ms']=ms()
    m=json.loads(next(b['text'] for b in reply['content'] if b['type']=='text'))
    if op!='observe':
        for k in ('input_outcome','cleanup_outcome','observation_outcome'):record[k]=m.get(k)
    need(not reply.get('isError') and not m.get('is_error'),'tool_error_'+str((m.get('error') or {}).get('code')))
    if op!='observe':
        need(m.get('input_outcome')=='dispatched' and m.get('cleanup_outcome') in ('not_needed','released') and m.get('observation_outcome')=='available','uncertain_step_stop')
        m=m['observation']
    need(m['session_id']==opened['session_id'] and m['surface_id']==opened['surface_id'] and m['observation_id'],'unbound_frame')
    if prior:
        need(m['observation_id']!=meta['observation_id'] and m['input_sequence']==meta['input_sequence']+1 and m['geometry_version']==meta['geometry_version'],'frame_provenance_changed')
    blocks=[b for b in reply['content'] if b['type']=='image'];need(len(blocks)==1 and blocks[0]['mimeType']=='image/png','missing_frame')
    need(guard.owns_screen(p.pid),'foreground_changed')
    with Image.open(io.BytesIO(base64.b64decode(blocks[0]['data'],validate=True))) as im:
        need(im.format=='PNG' and im.size==(m['width_px'],m['height_px']),'bad_dimensions');state,locations=inspect(im)
    owned_at(p.pid,list(locations.values()),m)
    record.update(verified_ms=ms(),sequence=m['input_sequence'],image_size=[m['width_px'],m['height_px']]);return m,state,locations

def trial(c,p,opened,row,source,target):
    row['observe']={};first=frame(c,p,'observe',opened,row['observe']);row['initial']=first[1]
    row['move']={};moved=frame(c,p,'move',opened,row['move'],first,first[2][source]);meta,state,positions=moved
    row.update(before=state,source_image_xy=positions[source],target_image_xy=positions[target],pointer_before_click=pointer(meta),display_bounds=geometry(meta)[0])
    need(state['hover']==source and state['counts']==first[1]['counts'],'source_not_visually_verified')
    need(max(abs(a-b) for a,b in zip(row['pointer_before_click']['image_xy'],positions[source]))<=2,'physical_source_mismatch')
    row.update(status='unknown',click={});after=frame(c,p,'click',opened,row['click'],moved,positions[target]);row.update(after=after[1],pointer_after_click=pointer(after[0]))
    delta={k:[v-u for u,v in zip(state['counts'][k],after[1]['counts'][k])] for k in ('A','B')}
    other='A' if target=='B' else 'B'
    row['status']='landed' if delta[target]==[1,1,1] and delta[other]==[0,0,0] else 'mislanded' if any(v for values in delta.values() for v in values) else 'unknown'

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--live',action='store_true',required=True)
    parser.add_argument('--binary',required=True,type=Path);parser.add_argument('--sha256',required=True);parser.add_argument('--arm',required=True,choices=['baseline','candidate']);parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--pairs',type=int,default=8,choices=range(1,9));args=parser.parse_args()
    path=args.binary.resolve(strict=True);need(sha(path)==args.sha256 and sha(FIXTURE)==PIN,'unpinned_binary_or_fixture')
    data={'schema':1,'arm':args.arm,'sha256':args.sha256,'fixture_sha256':PIN,'transport':'native macOS stdio release','pairs_planned':args.pairs,'run_status':'precheck','rows':[],'controls':[]}
    args.output.parent.mkdir(exist_ok=True,parents=True)
    with args.output.open('x') as f:json.dump(data,f)
    def save():
        tmp=args.output.with_name(args.output.name+'.part');tmp.write_text(json.dumps(data,indent=2)+'\n');tmp.replace(args.output)
    try:
        with host(path) as c,guard.kiosk(FIXTURE,'immediate') as p:
            # Let the disposable kiosk finish its initial page paint, outside timed input.
            time.sleep(1.5);need(guard.owns_screen(p.pid),'kiosk_not_stable')
            opened,_=c.tool('open',display={'kind':'primary'});need(opened['platform']=='macos' and opened['state']=='ready','session_not_ready')
            try:
                plan=[('rows',a,b) for _ in range(args.pairs) for a,b in [('A','B'),('B','A')]]+[('controls',s,s) for s in 'AB']
                for dest,source,target in plan:
                    row={'trial':len(data[dest])+1,'source':source,'target':target,'status':'precheck','setup_start_ms':ms()};data[dest].append(row);save()
                    try:trial(c,p,opened,row,source,target)
                    except Exception as e:row['error']=str(e);raise
                    finally:row['done_ms']=ms();save()
                    print(dest,row['trial'],source,target,row['status'],flush=True)
                    need(row['status']!='unknown','no_evidence_stop')
            finally:
                closed,_=c.tool('close',session_id=opened['session_id']);data['close']={k:closed.get(k) for k in ['state','cleanup_outcome']};need(data['close']=={'state':'closed','cleanup_outcome':'released'},'release_unverified')
        data['run_status']='complete'
    except Exception as e:data.update(run_status='aborted',error=str(e));raise
    finally:save()
if __name__=='__main__': main()
