#!/usr/bin/env python3
"""Authorized offline fixture only. macOS direct stdio, no frame/token files or retries."""
import argparse
import base64
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import plistlib
import secrets
import subprocess
import sys
import tempfile
import time
from PIL import Image
from live_guard import ROOT, Stop, need, view, crop_box, pointer_at, primary, chrome_position
from live_pixels import inspect
sys.path.insert(0,str(ROOT/'scripts'))
from benchmark_workflow import Client

PIN='f6483ddd9595b3c4b8804d98f4d036aeed6adfc58e8eabf5bc583c6101295449'
BIN=ROOT/'target/release/kss-computer-use';DIR=ROOT/'examples/acceptance/click-text'
PAGE=DIR/'dual-field.html';SWIFT=DIR/'DualField.swift'
CLOCK=time.perf_counter_ns()
def ms():return round((time.perf_counter_ns()-CLOCK)/1e6,3)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

@contextmanager
def host():
    env=dict(os.environ);env.pop('KSS_COMPUTER_USE_TIMING',None);env.pop('KSS_COMPUTER_USE_TIMING_FILE',None)
    env['RPA_COMPUTER_SYNTHETIC_CLICK_TEXT']='1'
    p=subprocess.Popen([BIN],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=env);c=Client(p)
    try:
        c.request('initialize',{'protocolVersion':'2024-11-05','capabilities':{},'clientInfo':{'name':'focus-fixture','version':'1'}})
        c.send(method='notifications/initialized');d,_=c.tool('describe')
        need(d['platform']=='macos' and d['available'] and not d['build']['debug_assertions'] and Path(d['build']['executable']).resolve()==BIN.resolve(),'wrong_host');yield c
    finally:
        p.stdin.close()
        try:p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.terminate()
            try:p.wait(timeout=5)
            except subprocess.TimeoutExpired:p.kill();p.wait(timeout=5);raise Stop('host_forced_exit')
        c.reader.join(3)

@contextmanager
def fixture(app,neg,native,word):
    with tempfile.TemporaryDirectory(prefix='kss-focus-fixture-') as tmp:
        env=dict(os.environ);env['DUAL_FIELD_MODE']='no-focus' if neg else 'normal';env['DUAL_FIELD_WORD']=word
        if app=='Chrome':
            args=['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome','--user-data-dir='+tmp,*chrome_position(primary()),'--no-first-run','--no-default-browser-check','--disable-sync','--disable-background-networking','--disable-extensions','--noerrdialogs','--disable-session-crashed-bubble','--force-color-profile=srgb','--incognito','--app='+PAGE.resolve().as_uri()+'?mode='+env['DUAL_FIELD_MODE']+'&word='+word]
        else:args=[native]
        p=subprocess.Popen(args,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            # Launch/activation, not a score or an input retry.
            time.sleep(2.6 if app=='Chrome' else .8);need(p.poll() is None,'fixture_exit');bounds=view(p.pid);yield p,bounds
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(timeout=10)
                except subprocess.TimeoutExpired:p.kill();p.wait(timeout=5);raise Stop('fixture_forced_exit')

def frame(c,p,w,opened,row,label,neg,prior=None,action=None):
    args={'session_id':opened['session_id']};op='step' if action else 'observe';entry={'phase':label,'op':action['kind'] if action else 'observe'};row['calls'].append(entry)
    need(p.poll() is None and view(p.pid)==w,'window_changed')
    if action:
        prev,coords,state,word=prior
        if label=='click' or label=='batch':need(pointer_at(coords['guard'],prev),'physical_pointer_not_at_guard')
        if label=='text':need(pointer_at(coords['target'],prev) and state['focus']=='TARGET','lost_checked_focus')
        entry['basis_sequence']=prev['input_sequence']
        args.update(based_on=prev['observation_id'],request_id='focus-'+str(prev['input_sequence']),action=action)
    entry.update(text_requested=bool(action and action['kind'] in ('batch','text_input')),start_ms=ms())
    reply=c.request('tools/call',{'name':'computer_'+op,'arguments':args});entry['end_ms']=ms();meta=json.loads(next(b['text'] for b in reply['content'] if b['type']=='text'))
    if action:
        for k in ('input_outcome','cleanup_outcome','observation_outcome'):entry[k]=meta.get(k)
        if action['kind']=='batch':entry['items']=[{k:i.get(k) for k in ('index','kind','input_outcome')} for i in meta.get('batch_items',[])]
    need(not reply.get('isError') and not meta.get('is_error'),'tool_'+str((meta.get('error') or {}).get('code','error')))
    if action:
        need(meta.get('input_outcome')=='dispatched' and meta.get('cleanup_outcome') in ('released','not_needed') and meta.get('observation_outcome')=='available','uncertain_input_or_cleanup')
        if action['kind']=='batch':need([(i['index'],i['kind'],i['input_outcome']) for i in entry['items']]==[(0,'click','dispatched'),(1,'text_input','dispatched')],'uncertain_item')
        meta=meta['observation']
    need(meta['session_id']==opened['session_id'] and meta['surface_id']==opened['surface_id'] and meta['observation_id'],'frame_binding')
    if prior:
        prev=prior[0];need(meta['observation_id']!=prev['observation_id'] and meta['geometry_version']==prev['geometry_version'] and meta['input_sequence']==prev['input_sequence']+int(bool(action)),'stale_or_unmatched')
    need(view(p.pid)==w,'window_changed_after_rpc');imgs=[b for b in reply['content'] if b['type']=='image'];need(len(imgs)==1 and imgs[0]['mimeType']=='image/png','no_single_png')
    with Image.open(io.BytesIO(base64.b64decode(imgs[0]['data'],validate=True))) as im:
        need(im.format=='PNG' and im.size==(meta['width_px'],meta['height_px']),'geometry_mismatch');box=crop_box(meta,w[0])
        need(0<=box[0]<box[2]<=im.width and 0<=box[1]<box[3]<=im.height,'image_crop_out_of_bounds');entry['crop_size']=[box[2]-box[0],box[3]-box[1]];entry['embedded_icc_present']=bool(im.info.get('icc_profile'))
        state,coords,word=inspect(im.crop(box).convert('RGB'),row['app'],neg,entry)
    for k,pt in coords.items():coords[k]=[pt[0]+box[0],pt[1]+box[1]]
    entry.update(state=state,verified_ms=ms(),image_size=[meta['width_px'],meta['height_px']],sequence=meta['input_sequence']);return meta,coords,state,word

def empty(s):return s['guard_clean'] and s['guard_empty'] and s['target_empty'] and not s['target_match'] and s['first']=='PENDING'

def trial(c,native,row,preflight,seen):
    neg=row['negative'];arm=row['arm'];row['setup_start_ms']=ms()
    expected=''.join(secrets.choice('HKMNTX') for _ in range(4))+'-'+''.join(secrets.choice('23456789') for _ in range(4))
    need(expected not in seen,'word_repeated');seen.add(expected)
    with fixture(row['app'],neg,native,expected) as (p,w):
        opened,_=c.tool('open',display={'kind':'primary'},max_width=1920,max_height=1080)
        try:
            row['recipe_advertised']='click_text' in opened.get('batch_recipes',[])
            need(opened['platform']=='macos' and opened['state']=='ready' and row['recipe_advertised'],'recipe_unavailable')
            start=frame(c,p,w,opened,row,'setup_observe',neg);m,coords,s,word=start
            need(empty(s) and s['focus']=='GUARD' and s['target_down']==0,'unsafe_setup_state')
            need(word==expected,'wrong_visible_challenge');row['fresh_challenge_verified']=True
            if preflight:row['status']='read_only_pass';return
            moved=frame(c,p,w,opened,row,'setup_park',neg,start,{'kind':'move','position':coords['guard']})
            initial=frame(c,p,w,opened,row,'before',neg,moved);m,coords,s,fword=initial
            need(fword==word and empty(s) and s['focus']=='GUARD' and s['pointer']=='GUARD' and s['target_down']==0 and pointer_at(coords['guard'],m),'invalid_start')
            click={'kind':'click','position':coords['target']};text={'kind':'text_input','method':'native','text':word}
            if arm=='B':
                need(not neg,'no_batch_negative');final=frame(c,p,w,opened,row,'batch',neg,initial,{'kind':'batch','actions':[click,text]})
            else:
                clicked=frame(c,p,w,opened,row,'click',neg,initial,click);m,coords,s,cword=clicked
                need(cword==word and empty(s) and s['pointer']=='TARGET' and s['target_down']==1,'unsafe_click_evidence')
                if neg:
                    need(s['focus']=='GUARD','negative_not_refused');row['status']='withheld';return
                need(s['focus']=='TARGET','focus_unconfirmed_text_withheld');final=frame(c,p,w,opened,row,'text',neg,clicked,text)
            _,_,s,fword=final;need(fword==word and s['focus']=='TARGET' and s['target_down']==1 and s['first']=='OK' and s['guard_clean'] and s['guard_empty'] and not s['target_empty'] and s['target_match'],'final_not_matched');row['status']='matched'
        finally:
            closed,_=c.tool('close',session_id=opened['session_id']);row['close']={k:closed.get(k) for k in ('state','cleanup_outcome')};need(row['close']=={'state':'closed','cleanup_outcome':'released'},'unclean_close')

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--live',action='store_true',required=True);ap.add_argument('--preflight',action='store_true');ap.add_argument('--html-sha',required=True);ap.add_argument('--swift-sha',required=True);ap.add_argument('--output',type=Path,required=True);ap.add_argument('--app',choices=('Chrome','AppKit','both'),default='both');args=ap.parse_args()
    need(sha(BIN)==PIN and (args.app=='AppKit' or sha(PAGE)==args.html_sha) and (args.app=='Chrome' or sha(SWIFT)==args.swift_sha),'unpinned');need(args.output.resolve().parent==(ROOT/'docs/benchmarks/focus-after-click').resolve(),'output_scope')
    apps=('Chrome','AppKit') if args.app=='both' else (args.app,);rows=[dict(app=a,arm=arm,negative=neg,status='not_attempted',calls=[]) for a in apps for arm,neg in ([("A",False),("A",True)] if args.preflight else [(arm,False) for arm in 'ABBAABBA']+[("A",True)])];data=dict(transport='direct stdio macOS',release=PIN,fixture_sha256={a:(args.html_sha if a=='Chrome' else args.swift_sha) for a in apps},collector_sha256={p.name:sha(p) for p in Path(__file__).parent.glob('live*.py')},preflight=args.preflight,clock='milliseconds monotonic from process epoch',operator='deterministic fixture-visible classifier; no model calls',rows=rows)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.touch(exist_ok=False)
    def save():args.output.write_text(json.dumps(data,indent=2)+'\n')
    save();ok=False
    try:
        idle=plistlib.loads(subprocess.check_output(['/usr/sbin/ioreg','-c','IOHIDSystem','-d','1','-r','-a']))[0]['HIDIdleTime']/1e9;need(idle>=5,'desktop_recently_active')
        with tempfile.TemporaryDirectory(prefix='kss-focus-build-') as tmp,host() as c:
            native=Path(tmp)/'DualField'
            if 'AppKit' in apps:subprocess.run(['/usr/bin/swiftc','-O',SWIFT,'-o',native],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            seen=set()
            for row in rows:
                row['status']='preparing'
                try:
                    need(sha(PAGE if row['app']=='Chrome' else SWIFT)==data['fixture_sha256'][row['app']],'fixture_source_changed');trial(c,native,row,args.preflight,seen)
                except (Exception,KeyboardInterrupt) as e:
                    row.update(status='stopped',reason=str(e) if isinstance(e,Stop) else type(e).__name__);raise
                finally:row['end_ms']=ms();save()
        ok=True
    except (Exception,KeyboardInterrupt) as e:data['reason']=str(e) if isinstance(e,Stop) else type(e).__name__
    finally:data['finished']=ok;save()
    print(json.dumps({'finished':ok,'reason':data.get('reason'),'rows':[(r['app'],r['arm'],r['negative'],r['status']) for r in rows]}));return 0 if ok else 1
if __name__=='__main__':raise SystemExit(main())
