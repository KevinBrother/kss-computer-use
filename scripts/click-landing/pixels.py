"""Classify the offline fixture by visible patches only. No saved images or browser APIs."""
import numpy as np


def need(ok, code):
    if not ok: raise ValueError(code)


def inspect(im):
    # Subsample only to locate both independently colored button rectangles. Decode
    # the black/white marks at full resolution; reject any ambiguous patch.
    a = np.asarray(im.convert('RGB'))
    small=a[::2,::2].astype('int16')
    # Use the two saturated colors from an independent read-only preflight.
    masks={k:np.all(abs(small-color)<=18,axis=2) for k,color in
           [('A',(23,69,187)),('B',(179,49,123))]}
    pos, boxes, counts, hovered = {}, {}, {}, []
    for side,mask in masks.items():
        ys,xs=np.where(mask);need(len(xs)>200, 'missing_button_'+side)
        l,t=2*int(xs.min()),2*int(ys.min()); width=2*(int(xs.max()-xs.min())+1)
        s=width/256; h=2*(int(ys.max()-ys.min())+1)
        need(.35<=s<=4 and abs(h-128*s)<=4 and len(xs)*4>width*h*.86,'button_geometry_'+side)
        def bit(x,y):
            xx,yy=round(l+x*s),round(t+y*s);v=a[yy-1:yy+2,xx-1:xx+2]
            need(v.shape==(3,3,3),'outside_frame')
            if int(v.max())<=76:return 0
            if int(v.min())>=211:return 1
            raise ValueError('ambiguous_visible_patch_'+side+'_'+str((x,y)))
        need([bit(32+i*64,366) for i in range(4)]==[0,1,0,1], 'missing_identity_key_'+side)
        if bit(32,142):hovered.append(side)
        counts[side]=[sum(bit(121+i*22,176+j*48)<<i for i in range(6)) for j in range(3)]
        pos[side]=[round(l+64*s),round(t+64*s)];boxes[side]=(l,t,s)
    l,t,s=boxes['A'];ll,tt,ss=boxes['B'];need(abs(t-tt)<=3 and abs(s-ss)<.03 and abs(ll-l-384*s)<5,'panel_spacing')
    need(len(hovered)<=1,'ambiguous_hover')
    return {'counts':counts,'hover':next(iter(hovered),None)},pos
