"""Decode only an already guarded, clipped, synthetic fixture frame in memory."""
import io
import re
import subprocess
import numpy as np
from PIL import Image,ImageOps
from live_guard import Stop, need

# Fixture colors only. Display P3 entries were precomputed by applying the
# system sRGB Profile.icc -> Display P3.icc (ImageCms, perceptual, RGB8)
# to all six sRGB swatches. No calibration/selection from live pixel values.
PALETTES = {
    'srgb': dict(guard=(145,53,186), target=(0,169,184), anchor=(235,129,46),
                 on=(50,183,78), off=(84,88,98), label=(255,243,176)),
    'display_p3': dict(guard=(134,59,180), target=(75,166,182), anchor=(221,134,66),
                       on=(93,180,91), off=(85,88,97), label=(253,243,184)),
    # CGDisplayCopyColorSpace(CGMainDisplayID()) -> CGColorSpaceCopyICCData;
    # ICC SHA256 719166eee047bbb8b6a834984aaa6e254ecaba8dc2575d9f2951ede1b560e76b.
    # Same independent transform/intent as Display P3, not fitted to observations.
    'display_icc_719166ee': dict(guard=(132,49,172), target=(28,158,173), anchor=(229,119,54),
                                 on=(54,173,79), off=(74,78,87), label=(255,241,173)),
}

def rect(arr,rgb,limit,code,tol=15):
    """Unique bounding box + coverage and aspect constraints, not OCR coordinates."""
    mask=np.max(np.abs(arr-np.array(rgb,dtype=np.int16)),axis=2)<=tol
    yy,xx=np.nonzero(mask);need(len(xx)>=20,code+'_missing')
    x,y,r,b=int(xx.min()),int(yy.min()),int(xx.max()+1),int(yy.max()+1)
    min_ratio,max_ratio,min_fill=limit;need(min_ratio<(r-x)/(b-y)<max_ratio and len(xx)/((r-x)*(b-y))>=min_fill,code+'_shape')
    return x,y,r,b

def inspect(im,app,negative,entry):
    arr=np.asarray(im,dtype=np.int16)
    valid=[]; failures=[]
    for mode,palette in PALETTES.items():
        diag={}
        try:
            candidate=_decode_palette(arr,im.size,app,palette,diag)
        except Stop as exc:
            failures.append((diag,exc))
        else:
            valid.append((mode,diag,candidate))
    if not valid:
        # Keep diagnostics from the furthest single attempt, not stitched evidence.
        diag,exc=max(failures,key=lambda f:len(f[0]['swatch_wh']))
        entry.update(diag)
        raise exc
    need(len(valid)==1,'ambiguous_palette_mode')
    mode,diag,(state,positions,label)=valid[0]
    entry.update(diag)
    word=read_word(im,label)  # exactly one bounded OCR, after unique complete match
    entry['palette_mode']=mode
    return state,positions,word

def _status_row(arr, palette, anchor, scale, entry):
    # 18-square ink in a 24-pitch lattice. Anchor center fixes its origin;
    # the independent long GUARD/TARGET baseline fixes pitch. Neither depends
    # on the apparent width of one small, rasterized color patch.
    ax,ay,ar,ab=anchor
    cx=(ax+ar-1)/2; cy=(ay+ab-1)/2
    flags=[]; previous_right=ar
    for i in range(1,12):
        entry['status_checked']=len(flags)
        x=cx+24*i*scale
        left,right=round(x-12*scale),round(x+12*scale)
        top,bottom=round(cy-12*scale),round(cy+12*scale)
        need(0<=left<right<=arr.shape[1] and 0<=top<bottom<=arr.shape[0],'missing_status_cell')
        cell=arr[top:bottom,left:right]; px,py=round(x),round(cy)
        patch=arr[py-2:py+3,px-2:px+3]
        need(patch.shape==(5,5,3),'missing_status_patch')
        matches=[name for name in ('on','off') if np.max(abs(patch-np.array(palette[name])))<=22]
        need(len(matches)==1,'ambiguous_status_patch')
        name=matches[0];other='off' if name=='on' else 'on'
        need(not np.any(np.max(abs(cell-np.array(palette[other])),axis=2)<=22),'mixed_status_cell')
        l,t,r,b=rect(cell,palette[name],(.78,1.28,.93),'status_ink',tol=22)
        # Require ink bounded by visible gaps, not a center vote or a fragment
        # clipped by the search cell; raster rounding (<1) + a lost edge pixel
        # on each side (2) bounds the apparent width/height error by 3px.
        need(0<l<r<right-left and 0<t<b<bottom-top,'status_cell_boundary')
        l+=left; r+=left; t+=top; b+=top
        need(abs(r-l-18*scale)<=3 and abs(b-t-18*scale)<=3 and
             abs((l+r-1)/2-x)<=1.5 and abs((t+b-1)/2-cy)<=1.5 and
             abs((l-previous_right)-6*scale)<=3,'status_cell_geometry')
        previous_right=r; flags.append(name=='on')
    entry['status_checked']=len(flags)
    return flags

def _chrome_challenge(arr, rgb, ax, guard_y, scale):
    # .token and #bits start at main's left edge. Above the marker center are
    # its half-height, input, two-line label, row margin and 40px token label.
    # Scope to the 9-character token strip, excluding app bar and field chrome.
    h,w=arr.shape[:2]
    l=max(0,round(ax-10*scale)); r=min(w,round(ax+332*scale))
    t=max(0,round(guard_y-280*scale)); b=min(h,round(guard_y-120*scale))
    need(r>l and b>t,'challenge_region_missing')
    roi=arr[t:b,l:r]
    x,y,e,f=rect(roi,rgb,(2.5,8,.50),'challenge_label',tol=18)
    need(0<x<e<r-l and 0<y<f<b-t,'challenge_clipped')
    # 8px vertical / 18px horizontal padding encloses the glyphs. An inner
    # ring must be continuous, so two plausible rectangles cannot be merged
    # as one by their joint aspect ratio and fill fraction.
    inset=max(1,round(3*scale)); mask=np.max(abs(roi[y:f,x:e]-np.array(rgb)),axis=2)<=18
    need(min(mask.shape)>2*inset+1,'challenge_label_shape')
    inner=mask[inset:-inset,inset:-inset]
    need(all(np.all(edge) for edge in (inner[0],inner[-1],inner[:,0],inner[:,-1])),
         'challenge_label_not_single')
    return l+x,t+y,l+e,t+f

def _chrome_anchor(arr, rgb, guard, target):
    # #bits starts at the same x as the 380px GUARD column, whose mark is
    # centered; the second column is 428px away. Below the marks are the two
    # 18px text rows (10px top margins) and #bits' 12px margin. Allow two
    # extra wrapped lines, not a fixed y or a fallback to the rest of the frame.
    gx,_,gr,gb=guard; tx,_,tr,_=target; scale=((tx+tr)-(gx+gr))/(2*428)
    need(.6<scale<2.4,'fixture_long_baseline')
    origin=(gx+gr)/2-190*scale
    l=max(0,round(origin-14*scale)); r=min(arr.shape[1],round(origin+32*scale))
    t=max(0,round(gb+50*scale)); b=min(arr.shape[0],round(gb+153*scale))
    need(r>l and b>t,'anchor_region_missing')
    # All matching ink in this band must form one bounded square. Never pick
    # the first candidate or stop after finding any plausible status bits.
    x,y,e,f=rect(arr[t:b,l:r],rgb,(.84,1.18,.93),'anchor',tol=22)
    need(0<x<e<r-l and 0<y<f<b-t,'anchor_clipped')
    return l+x,t+y,l+e,t+f

def _decode_palette(arr,size,app,palette,entry):
    box={}
    # Keep non-content swatch evidence on stops; no screenshots or cropped text retained.
    swatches={};entry['swatch_wh']=swatches
    for k in ('guard','target','anchor'):
        color=palette[k]
        # Diagnostic only: with guard located, sample the expected synthetic target swatch.
        # Does not influence acceptance or yield any text/image; invalid/ambiguous still stops.
        if k=='target':
            l,t,r,b=box['guard'];unit=(r-l+b-t)/68
            x=round((l+r-1)/2+(440 if app=='AppKit' else 428)*unit);y=round((t+b-1)/2)
            if 2<=x<size[0]-2 and 2<=y<size[1]-2:
                patch=arr[y-2:y+3,x-2:x+3];flat=bool(np.all(patch==patch[0,0]));entry['expected_target_patch_flat']=flat
                if flat:entry['expected_target_patch_rgb']=patch[0,0].tolist()
        # Closest two TARGET templates differ by 28 (max-channel distance).
        # Disjoint component bounds prevent a single swatch serving two modes;
        # if two different TARGETs both yield complete decodes, inspect refuses.
        if app=='Chrome' and k=='anchor':
            box[k]=_chrome_anchor(arr,color,box['guard'],box['target'])
        else:
            box[k]=rect(arr,color,(.84,1.18,.93),k,tol=12 if k=='target' else 22)
        x,y,r,b=box[k];swatches[k]=[r-x,b-y]
    entry['swatch_wh']=swatches;gx,gy,gr,gb=box['guard'];tx,ty,tr,tb=box['target'];ax,ay,ar,ab=box['anchor']
    scale=((gr-gx)+(gb-gy)+(tr-tx)+(tb-ty))/(4*34);sx=(ar-ax)/18;sy=(ab-ay)/18
    need(.6<scale<2.4 and abs(sx-scale)<.11*scale and abs(sy-scale)<.11*scale and abs(gy-ty)<3*scale and 350*scale<tx-gx<550*scale and ay>gb,'fixture_layout_mismatch')
    span={'AppKit':440,'Chrome':428}.get(app);need(span,'unknown_fixture_layout')
    scale=((tx+tr)-(gx+gr))/(2*span)
    # A rectangular 34px marker and an 18px lattice anchor must agree with
    # long-baseline scale to within raster rounding and two antialiased edges.
    need(.6<scale<2.4 and all(abs(d-34*scale)<=3 for d in (gr-gx,gb-gy,tr-tx,tb-ty))
         and all(abs(d-18*scale)<=3 for d in (ar-ax,ab-ay)),'fixture_long_baseline')
    flags=_status_row(arr,palette,box['anchor'],scale,entry)
    fg,ft,pg,pt,firstok,firstfail,clean,match,ge,te,down=flags
    need(sum((fg,ft))<=1 and sum((pg,pt))<=1 and sum((firstok,firstfail))<=1 and not(match and te) and not(clean and not ge),'inconsistent_status')
    # These are emptiness bits and a mouse-down latch, not exact character or event counts.
    state=dict(focus='GUARD' if fg else 'TARGET' if ft else 'OTHER',pointer='GUARD' if pg else 'TARGET' if pt else 'OTHER',first='OK' if firstok else 'FAIL' if firstfail else 'PENDING',guard_clean=clean,target_match=match,guard_empty=ge,target_empty=te,target_down=down)
    positions={k:[round((x+r-1)/2),round(y-6*scale-20*scale)] for k,(x,y,r,b) in box.items() if k!='anchor'}
    if app=='Chrome':
        label=_chrome_challenge(arr,palette['label'],ax,(gy+gb-1)/2,scale)
    else:
        label=rect(arr,palette['label'],(2.5,8,.50),'challenge_label',tol=18)
    need(label[3]<gy and label[0]<gx,'wrong_challenge_layout')
    return state,positions,label

def read_word(im,box):
    # Only the unique owned challenge-label patch, never full-screen OCR. No tmp image.
    x,y,r,b=box;patch=ImageOps.grayscale(im.crop((x+2,y+2,r-2,b-2)));patch=patch.point(lambda v: 255 if v>=145 else 0);patch=ImageOps.expand(patch,border=10,fill=255)
    data=io.BytesIO();patch.save(data,format='PNG');out=subprocess.run(['tesseract','stdin','stdout','--psm','7','-l','eng','-c','tessedit_char_whitelist=BCDFGHJKLMNPQRSTVWXZ0123456789-'],input=data.getvalue(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=4)
    word=out.stdout.decode('ascii','ignore').strip();need(out.returncode==0 and re.fullmatch('[BCDFGHJKLMNPQRSTVWXZ]{4}-[1-9][0-9]{3}',word),'challenge_not_legible');return word
