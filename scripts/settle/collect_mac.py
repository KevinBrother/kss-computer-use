#!/usr/bin/env python3
"""Opt-in native MCP measurement against a pinned, offline fixture only. Requires Pillow/NumPy.
Never reads Chrome DOM or emits screenshots, URL, PID or session values. Abort on ambiguity.
Use a trusted paired-builder output and fixed independent display-color calibration.
Run with --live and a fresh --output. No retries of submitted inputs; do not reuse an output.
"""
import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
from contextlib import contextmanager
import subprocess
import sys
import time
import numpy as np
from PIL import Image
from mac_fixture_guard import kiosk, owns_screen, pointer_on
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts'))
from benchmark_workflow import Client

FIXTURE=ROOT/'examples/acceptance/settle/index.html'
FIXTURE_SHA='50d604971fd51d036f5a95a75aa76d3917c13011795f7986ad535494b390553b'
KEYS={'immediate':(84,43,136),'delayed':(31,116,139),'staged':(182,73,38),'unchanged':(139,39,84)}
MARKERS={'gray':(116,116,116),'yellow':(253,185,51),'green':(27,149,78)}
START=(30,56,129)
RESET=(92,57,122)
TOL=8  # fixed during all scored trials, from independent read-only desktop palette
EPOCH=time.perf_counter_ns()
def now(): return round((time.perf_counter_ns()-EPOCH)/1e6,3)
def require(test,code):
    if not test: raise RuntimeError(code)
def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()

def load_palette(path):
    """Read independently calibrated swatches; never calibrate from timed trial outcomes."""
    global START, RESET
    p=json.loads(path.read_text())
    require(p.get('tolerance')==TOL and set(p['mode'])==set(KEYS) and set(p['state'])==set(MARKERS),'bad_palette_schema')
    values=[p['start'],p['reset'],*p['mode'].values(),*p['state'].values()]
    require(all(isinstance(v,list) and len(v)==3 and all(type(n) is int and 0<=n<=255 for n in v) for v in values),'bad_palette_rgb')
    # Start is searched globally. Mode, Reset and status are then sampled in disjoint regions.
    def disjoint(x,y): return max(abs(a-b) for a,b in zip(x,y))>2*TOL
    require(all(disjoint(values[0],v) for v in values[1:]) and all(disjoint(x,y) for group in (list(p['mode'].values()),list(p['state'].values())) for i,x in enumerate(group) for y in group[i+1:]),'ambiguous_palette')
    START, RESET=map(tuple,values[:2]);KEYS.update({k:tuple(v) for k,v in p['mode'].items()});MARKERS.update({k:tuple(v) for k,v in p['state'].items()})

def analyze(data,mode,meta):
    with Image.open(io.BytesIO(base64.b64decode(data,validate=True))) as im:
        require(im.format=='PNG' and im.size==(meta['width_px'],meta['height_px']),'bad_image_geometry')
        # Scan only upper-left fixture area, then sample well inside its fiducials.
        a=np.asarray(im.crop((0,0,im.width//2,im.height*3//4)).convert('RGB'),dtype=np.int16)
    ys,xs=np.where(np.all(abs(a[::2,::2]-START)<=TOL,axis=2)); require(len(xs)>200,'no_unique_start')
    l,r,t,b=xs.min()*2,xs.max()*2,ys.min()*2,ys.max()*2
    scale=(r-l+2)/192; require(.35<scale<2.1 and abs((b-t+2)/scale-72)<5,'button_geometry')
    def patch(dx,dy,color):
        x,y=round(l+dx*scale),round(t+dy*scale)
        v=a[y-2:y+3,x-2:x+3];return v.shape==(5,5,3) and np.max(abs(v-color))<=TOL
    require(patch(16,16,START) and patch(224,16,RESET) and patch(264,-192,KEYS[mode]),'fixture_identity')
    colors=[name for name,col in MARKERS.items() if all(patch(dx,dy,col) for dx,dy in [(20,-120),(160,-90),(296,-50)])]
    require(len(colors)==1,'fixture_status_ambiguous')
    return colors[0],{button:[round(l+dx*scale),round(t+16*scale)] for button,dx in [('start',16),('reset',224)]}

@contextmanager
def host(path):
    # A normal native MCP server holds the OS writer lock for its lifetime. No force/retry.
    env=dict(os.environ);env.pop('KSS_COMPUTER_USE_TIMING',None);env.pop('KSS_COMPUTER_USE_TIMING_FILE',None)
    p=subprocess.Popen([path],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=env)
    c=Client(p)
    try:
        c.request('initialize',{'protocolVersion':'2024-11-05','capabilities':{},'clientInfo':{'name':'settle-native','version':'1'}})
        c.send(method='notifications/initialized');d,_=c.tool('describe')
        require(d['platform']=='macos' and d['available'] and not d['build']['debug_assertions'] and Path(d['build']['executable']).resolve()==path.resolve(),'wrong_release')
        yield c
    finally:
        p.stdin.close()
        try: p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.terminate();p.wait(timeout=10)  # only the exact child we opened
        c.reader.join(3)


def frame(c,p,opened,mode,kind,prev=None,position=None,action='click'):
    require(p.poll() is None and owns_screen(p.pid),'foreground_lost')
    args={'session_id':opened['session_id']}
    if kind=='step':
        require(prev and position and action in ('click','move'),'no_action_basis')
        if action=='click': require(pointer_on(position,prev),'pointer_not_over_verified_start')
        args.update(based_on=prev['observation_id'],request_id='fixture-'+str(prev['input_sequence']),action={'kind':action,'position':position})
    start=now();out=c.request('tools/call',{'name':'computer_'+kind,'arguments':args});end=now()
    m=json.loads(next(b['text'] for b in out['content'] if b['type']=='text'))
    require(not out.get('isError') and not m.get('is_error'),'tool_error_'+str((m.get('error') or {}).get('code','unknown')))
    if kind=='step':
        require(m.get('input_outcome')=='dispatched' and m.get('cleanup_outcome') in ('not_needed','released') and m.get('observation_outcome')=='available','step_outcome_uncertain_stop')
        m=m['observation']
    require(m['session_id']==opened['session_id'] and m['surface_id']==opened['surface_id'] and m['observation_id'],'unbound_observation')
    if prev:
        require(m['observation_id']!=prev['observation_id'] and m['geometry_version']==prev['geometry_version'] and m['input_sequence']==prev['input_sequence']+(kind=='step'),'unexpected_observation_provenance')
    imgs=[b for b in out['content'] if b['type']=='image'];require(len(imgs)==1 and imgs[0]['mimeType']=='image/png','image_missing')
    require(owns_screen(p.pid),'foreground_changed');state,pos=analyze(imgs[0]['data'],mode,m);verified=now()
    return m,pos,dict(call_start_ms=start,call_end_ms=end,rtt_ms=round(end-start,3),state=state,terminal=state=='green',client_verified_ms=verified)


def trial(c,p,mode,row):
    st=now();opened,_=c.tool('open',display={'kind':'primary'});row['open_ms']=round(now()-st,3)
    try:
        require(opened['platform']=='macos' and opened['state']=='ready','open_bad')
        init,pos,row['initial_observe']=frame(c,p,opened,mode,'observe');require(row['initial_observe']['state']=='gray','not_initial')
        init,pos,row['warmup_move']=frame(c,p,opened,mode,'step',init,pos['start'],action='move');require(row['warmup_move']['state']=='gray' and pointer_on(pos['start'],init),'not_parked_on_gray_fixture')
        row['status']='start_attempted';meta,_,step=frame(c,p,opened,mode,'step',init,pos['start']);row['step']=step;row['observes']=[]
        f=step
        while not f['terminal'] and now()-step['call_end_ms']<1000 and len(row['observes'])<8:
            meta,_,f=frame(c,p,opened,mode,'observe',meta);row['observes'].append(f)
        hit=f['terminal'];row.update(status='ok',unknown=not hit,false_terminal=bool(hit and mode=='unchanged'),recovery_observes=len(row['observes']),actual_roundtrips=1+len(row['observes']),first_usable_ms=round(f['call_end_ms']-step['call_start_ms'],3) if hit else None,last_evidence_ms=round(f['call_end_ms']-step['call_start_ms'],3),verified_first_usable_ms=round(f['client_verified_ms']-step['call_start_ms'],3) if hit else None)
    finally:
        st=now();closed,_=c.tool('close',session_id=opened['session_id']);row['close_ms']=round(now()-st,3)
        require(closed['state']=='closed' and closed['cleanup_outcome']=='released','unclean_close')


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--live',action='store_true',required=True)
    ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--build-dir',type=Path,default=ROOT/'target/settle-compare-2269595',help='trusted output of the paired release builder, including manifest.json')
    ap.add_argument('--palette',type=Path,help='optional independently calibrated palette JSON with start, reset, mode, state and tolerance=8; do not vary between arms')
    ap.add_argument('--resume-before-input',action='store_true',help='continue only after an aborted initial observation; no input may have been attempted on the interrupted trial')
    args=ap.parse_args();require(sha(FIXTURE)==FIXTURE_SHA,'fixture_not_pinned')
    if args.palette: load_palette(args.palette)
    colors=json.loads(json.dumps({'start':START,'reset':RESET,'mode':KEYS,'state':MARKERS,'tolerance':TOL}))
    plan=['300ms','0ms','0ms','300ms']
    builds=json.loads((args.build_dir/'manifest.json').read_text());require(builds['profile']=='release','expected_release_manifest')
    paths={}; hashes={}
    for arm in set(plan):
        info=builds['arms'][arm[:-2]];path=(args.build_dir/arm/'kss-computer-use').resolve(strict=True)
        require(path.is_relative_to(args.build_dir.resolve()) and path==(args.build_dir/info['binary']).resolve() and sha(path)==info['sha256'],'build_hash_or_path_mismatch')
        paths[arm]=path;hashes[arm]=info['sha256']
    require(len(set(hashes.values()))==2,'builds_must_be_distinct')
    if args.resume_before_input:
        doc=json.loads(args.output.read_text());rows=doc['rows'];require(doc['run_status']=='aborted' and rows and doc['sha256']==hashes and doc['fixture_sha256']==FIXTURE_SHA and doc['order']==plan,'unsafe_resume')
        require(all(doc['palette'].get(k)==v for k,v in colors.items()),'resume_palette_changed')
        require(rows[-1]['status']=='preparation' and 'initial_observe' not in rows[-1] and all(r['status']=='ok' for r in rows[:-1]),'no_retry_after_input')
        doc.setdefault('prestart_interruptions',[]).append({'row':rows.pop(),'reason':'initial observe could not identify fresh fixture; aborted before move or Start; new client/host and browser for continuation'})
        epoch=1+len(doc['prestart_interruptions']);doc.pop('abort_type',None)
        for row in rows:row.setdefault('clock_epoch',1)
    else:
        require(not args.output.exists(),'output_exists')
        epoch=1;doc=dict(protocol='Native macOS primary display, exclusive stdio MCP process per block, fresh isolated full-screen Chrome per trial; no batch or DOM and no screenshot persisted.',sha256=hashes,fixture_sha256=FIXTURE_SHA,production_sha256=sha(ROOT/'target/release/kss-computer-use'),client='perf_counter_ns relative milliseconds per collector epoch; end = decoded JSON-RPC reply with PNG base64, before classifying pixels; no LLM in timed loop. Open, initial observe, preposition move, local guard and classification costs separate. Follow-up gaps included in first_usable_ms.',cap='Follow-up if <1000 ms since step end and <8 follow-ups; in-flight reply may cross deadline. Unknown until green. actual_roundtrips = step + follow-ups.',order=plan,rows=[],palette={'start':START,'reset':RESET,'mode':KEYS,'state':MARKERS,'tolerance':TOL})
    doc.update(run_status='running',build_commit=builds['commit']);args.output.parent.mkdir(exist_ok=True,parents=True)
    def save():
        dest=args.output;tmp=dest.with_suffix('.part');tmp.write_text(json.dumps(doc,indent=2)+'\n');tmp.replace(dest)
    save();done={(r['block'],r['mode']) for r in doc['rows']}
    try:
        for bi,arm in enumerate(plan):
            modes=[m for m in (list(KEYS) if bi<2 else list(reversed(KEYS))) if (bi+1,m) not in done]
            if not modes: continue
            with host(paths[arm]) as c:
                for mode in modes:
                    row=dict(trial=1+int(bi>=2),block=bi+1,mode=mode,arm=arm,clock_epoch=epoch,status='preparation',setup_start_ms=now());doc['rows'].append(row)
                    with kiosk(FIXTURE,mode) as p: trial(c,p,mode,row)
                    row['setup_to_cleanup_ms']=round(now()-row['setup_start_ms'],3);save();print(arm,mode,row['step']['state'],row['first_usable_ms'],row['actual_roundtrips'],flush=True)
        doc['run_status']='complete'
    except Exception as e:
        doc['run_status']='aborted';doc['abort_type']=type(e).__name__;raise
    finally: save()
if __name__=='__main__':main()
