"""Native-YUV helpers for difficult fixed, semi-transparent white video marks.
Use clean.py for detection, stream handling, verification and normal cases.
Inputs are cropped Y, U, V arrays of shape (frames, height, width) in 8-bit 4:2:0.
"""
import cv2
import numpy as np

def bl(a,s):
    return cv2.GaussianBlur(a,(0,0),s)
def norm(a,weight,s=7):
    return bl(a*weight,s)/np.maximum(bl(weight,s),1e-6)
def clip(a):
    return np.rint(np.clip(a,0,255)).astype('uint8')
def gate(a,l,h):
    b=np.clip((a-l)/(h-l),0,1)
    return b*b*(3-2*b)

def edge(im,s=1.3):
    return np.sqrt(np.maximum(0,bl(im**2,s)-bl(im,s)**2))
def stdev(im,w,s):
    m=norm(im,w,s)
    return m,np.sqrt(np.maximum(0,norm(im**2,w,s)-m*m))
def down(a):
    return cv2.resize(a,(a.shape[1]//2,a.shape[0]//2),interpolation=cv2.INTER_AREA)
def weightmask(i,a):
    # suppress source samples near the heavy strokes, including codec ringing
    sig=.7 if i in [1,2] else .9
    aa=bl(np.maximum(a,0),sig)
    wt=gate(aa,.09,.013)*gate(a,.08,.015)
    if i in [1,2]:
        # The lower line is very dense on 720p portrait clips.
        wt*=gate(aa,.070,.018)
    return wt


def prepare(z, reference, calibration_ids=None, *, compact=True, bright=False):
    """Fit a fixed overlay to a luma crop using a representative smooth background.
    reference is a 2D median or low percentile image containing the watermark.
    Prefer flat dark frames for reference. calibration_ids selects frames of
    different brightness; for very bright, uniform ceilings use bright=True.
    """
    b=np.asarray(reference,dtype='float32')
    if b.ndim!=2 or b.shape!=z.shape[1:] or min(b.shape)<12:
        raise ValueError("reference must match the cropped native luma plane")
    base=np.median(np.r_[b[:4].ravel(),b[-4:].ravel()])
    for _ in range(4):
        d=(b-base)/np.maximum(235-base,16.)
        base=norm(b,gate(d,.10,.025),6 if compact else 9)
    a=((b-base)/np.maximum(235-base,16.)).clip(-.02,.82)
    wt=weightmask(1 if compact else 3,a)
    pre=(1-a).clip(.20,1.015)
    bias=b-base*pre
    if bright:
        return parameters(pre,bias,a,wt,compact)
    inds=calibration_ids if calibration_ids is not None else np.unique(
        np.linspace(0,len(z)-1,min(len(z),180)).astype(int))
    # Fit y_out=offset+transmission*y_scene for each pixel.
    vs=[np.zeros_like(a) for t in range(5)]
    denom=bl(wt,4)
    for n in inds:
        f=z[n].astype('float32')
        est=(f-bias)/pre
        d=norm(est,wt,4)
        std=np.sqrt(np.maximum(0,norm(est*est,wt,4)-d*d))
        w=gate(std,14,3)*gate(denom,.004,.18)
        # Avoid contaminating calibration with small bright features.
        w*=gate(abs(bl(est,1.6)-d),26,8)
        for v,p in zip(vs,[w,w*d,w*f,w*d*d,w*d*f]):v+=p
    S,X,Z,XX,XZ=vs
    S0=S+.0001
    vx=np.maximum(0,XX-X*X/S0)
    cov=XZ-X*Z/S0
    k=((cov+pre*12000)/(vx+12000)).clip(.17,1.03)
    k=np.maximum(pre-.075,np.minimum(pre+.075,k))
    bias=(Z-k*X+3*(b-k*base))/(S+3)
    eff=gate(a,.01,.13)
    k=k*eff+(1.-eff)
    bias=bias*eff
    return parameters(k,bias,a,wt,compact)


def parameters(k,bias,a,wt,compact):
    # Luma and subsampled chroma have different edge spread
    soft=bl(np.maximum(a,0),1.0)
    core=bl(gate(soft,.006,.066),1.15)
    # work through a soft support including glyph outskirts
    halo=bl(cv2.dilate(gate(a,.1,.3),np.ones((7,7),np.uint8)),1.16)
    mask=np.maximum(core,halo)
    if compact:
        mask=np.maximum(mask,bl(cv2.dilate(gate(a,.1,.3),np.ones((5,5),np.uint8)),1.02))
    w1=wt*.92+.08*k*k
    w2=(k**1.62)*.82+.18
    # Chroma watermark spreads over adjacent subsampled pixels.
    c=down(bl(a.clip(0,1),.7))
    c=cv2.warpAffine(c,np.array([[1,0,.2],[0,1,0]],np.float32),(c.shape[1],c.shape[0]))
    cweight=gate(bl(c,.77),.065,.004)
    calpha=bl(down(mask),.75)
    return k,bias,a,wt,mask,w1,w2,c,cweight,calpha

def lum(f,params,compact,bright,fabric):
    k,bias,a,wt,mask,w1,w2,c,cweight,calpha=params
    raw=((f-bias)/k).clip(13,239)
    # Flat areas rely on intact samples. Recover the semi-transparent layer at edges.
    mid=norm(raw,w2,1.20)
    coarse=norm(raw,w1,2.9 if compact else 3.6)
    fine=norm(raw,w2,.71)
    contrast=edge(mid,2.5)
    edgeamt=gate(contrast,4.,15.)
    if bright:edgeamt=gate(contrast,1.7,8.)
    # Tukey-style suppression of amplified compression errors
    w3=gate(abs(raw-mid),32+contrast*2,6+contrast*1.1)
    midd=norm(raw,w2*(.12+.88*w3),1.09)
    broad=norm(raw,wt+.0005,4.8 if not compact else 4.)
    base=coarse+(broad-coarse)*gate(contrast,6,1.3)*.92
    high=midd+(fine-midd)*gate(contrast,5.,24.)*.81
    if fabric:high+=gate(contrast,12.,47.)*(raw-fine)*.39
    rec=base+(high-base)*edgeamt
    return f+mask*(rec-f),raw,contrast

def chrom(f,p,y,compact):
    k,bias,a,wt,mask,w1,w2,c,cweight,calpha=p
    z=f-128
    g=down(y)
    gc=gate(bl(c,1.0),.005,.18)
    normw=cweight+.002
    pre=(z/(1.-np.minimum(.64,c))).clip(-95,95)
    # Use clean local brightness/chroma relation when a colored edge crosses.
    scale=3.6
    m=norm(g,normw,scale)
    v=np.maximum(0,norm(g*g,normw,scale)-m*m)
    cm=norm(z,normw,scale)
    slope=((norm(z*g,normw,scale)-m*cm)/(v+38.)).clip(-.78,.78)
    pred=cm+slope*(g-m)
    if compact:
        w=cweight+(1.-c)**3*.56
        init=norm(pre,w,.86)
        noise=gate(edge(init,2.3),2.2,9)
        pred=pred+(init-pred)*noise*.75
    else:
        w=cweight+.3*(1-c)**2
        init=norm(pre,w,.9)
        pred+=gate(edge(init,2.3),4.,13.)*(init-pred)*.42
    return f+np.clip(calpha*1.33,0,1)*(pred-z)
def mapf(z,x,y):
    return cv2.remap(z,x.astype('float32'),y.astype('float32'),cv2.INTER_CUBIC,borderMode=cv2.BORDER_REPLICATE)

def line_filter(f,mask):
    # Smoothing along the local edge direction avoids crossing a ceiling beam or a light.
    s=bl(f,1.03)
    dx=cv2.Sobel(s,cv2.CV_32F,1,0,ksize=3)
    dy=cv2.Sobel(s,cv2.CV_32F,0,1,ksize=3)
    angle=cv2.phase(bl(dx*dx-dy*dy,2.35),bl(2*dx*dy,2.35))*.5
    x,y=np.sin(angle),-np.cos(angle)
    gy,gx=np.indices(f.shape,dtype='float32')
    total=1.25*f
    weight=np.full_like(f,1.25)
    for dist,k in ((1.,1.),(-1.,1.),(2.,.83),(-2.,.83),(3.,.63),(-3.,.63),(4.,.32),(-4.,.32)):
        g=mapf(f,gx+x*dist,gy+y*dist)
        w=gate(abs(g-f),44,8)*k
        total+=w*g
        weight+=w
    return f+(total/weight-f)*mask


def repair(planes, params, *, compact=True, bright=False, fabric=False, lines=False):
    """Return repaired YUV crops. Keep the source planes unchanged."""
    output=tuple(np.empty_like(a) for a in planes)
    for j,frame in enumerate(planes[0]):
        y,_,_=lum(frame.astype('float32'),params,compact,bright,fabric)
        if lines:
            y=line_filter(y,params[4])
        output[0][j]=clip(y)
        for k in (1,2):
            output[k][j]=clip(chrom(planes[k][j].astype('float32'),params,y,compact))
    return output


def stabilize(src, region, params, ranges, *, offsets=(-1,1,-3,3,-5,5), ctx=32):
    """Fuse optical-flow-aligned neighbors within supplied half-open shot ranges.
    src contains full context around the repaired crop. region is a pair of
    slices locating that crop. Coordinates and context size must be even.
    """
    dst=tuple(a.copy() for a in src)
    H,W=src[0].shape[1:]
    sy,sx=region
    p=params
    which=[(n,start,end) for start,end in ranges for n in range(start,end)]
    ax,bx=max(0,sx.start-ctx),min(W,sx.stop+ctx)
    ay,by=max(0,sy.start-ctx),min(H,sy.stop+ctx)
    rect=np.s_[ay:by,ax:bx]
    sy2,sx2=np.s_[sy.start-ay:sy.stop-ay,sx.start-ax:sx.stop-ax]
    chroma=np.s_[sy.start//2:sy.stop//2,sx.start//2:sx.stop//2]
    win=np.s_[sy,sx]
    weight=np.ones((H,W),np.float32)
    mask=p[4]
    weight[win]=.10+.9*(p[3]**1.1)*(1.-.65*mask)
    soft=bl(cv2.dilate(mask,np.ones((3,3),np.uint8)),1.2).clip(0,1)
    flow=cv2.DISOpticalFlow_create(cv2.DISOpticalFlow_PRESET_FAST)
    flow.setFinestScale(0)
    flow.setVariationalRefinementIterations(2)
    yy,xx=np.mgrid[sy,sx].astype('float32')
    for n,start,end in which:
        a=src[0][n]
        target=a[win].astype('float32')
        # Each estimate is downweighted at an occlusion, cut, or covered donor.
        den=1.1+1.7*weight[win]
        acc=den*target
        cd=down(den)
        col=[cd*src[m][n][chroma].astype('float32') for m in (1,2)]
        c=src[0][n][rect]
        texture=edge(target,1.4)
        for d in offsets:
            k=n+d
            if k<start or k>=end:continue
            b=src[0][k][rect]
            mad=cv2.absdiff(c,b).mean()
            if mad>36 or mad<.25:continue
            vec=flow.calc(c.copy(),b.copy(),None)[sy2,sx2]
            rx=xx+vec[:,:,0]
            ry=yy+vec[:,:,1]
            good=(rx>0)&(rx<W-1)&(ry>0)&(ry<H-1)
            ref=mapf(src[0][k],rx,ry).astype('float32')
            diff=abs(ref-target)
            err=bl(diff,2.1)
            sim=gate(err,14.+.33*texture,3.+.13*texture)*gate(diff,26.+.50*texture,7.+.12*texture)
            rel=cv2.remap(weight,rx,ry,cv2.INTER_LINEAR)
            dist=gate(np.sqrt((rx-xx)**2+(ry-yy)**2),.6,4)
            w=good*sim*dist*(.21+2.25*rel)
            acc+=w*ref
            den+=w
            rw=down(w)
            dx=down(vec[:,:,0])*.5+xx[::2,::2]*.5
            dy=down(vec[:,:,1])*.5+yy[::2,::2]*.5
            cd+=rw
            for j in range(2):
                col[j]+=rw*mapf(src[1+j][k],dx,dy)
        restored=acc/den
        dst[0][n][win]=clip(target+soft*(restored-target))
        for j in range(2):
            z=src[1+j][n][chroma].astype('float32')
            dst[1+j][n][chroma]=clip(z+down(soft)*(col[j]/cd-z))
    return dst

def normcorr(a,b):
    return (a*b).sum()/max(np.sqrt((a*a).sum()*(b*b).sum()),.001)
def der_slope(z):
    gx=cv2.Sobel(z,cv2.CV_32F,1,0)
    gy=cv2.Sobel(z,cv2.CV_32F,0,1)
    return -(gx*gy).sum()/max(.01,(gx*gx).sum())

def surf(a,yy,offset):
    xx=np.arange(a.shape[1],dtype='float32')[None,:]
    y=np.arange(-4,5,dtype='float32')[:,None]
    return np.median(mapf(a,xx+offset*y,yy+y+xx*0),axis=0)
def estimate(a):
    z=bl(a,.65)
    # infer the groove inclination from the intact top and lower strips
    s1=der_slope(z[1:21,164:393])
    s2=der_slope(z[89:139,164:393])
    slope=(s1*.38+s2*.62)
    profile=surf(a,15,slope)
    profile2=surf(a,96,slope)
    f=profile-bl(profile[None,:],3.6)[0]
    g=profile2-bl(profile2[None,:],3.6)[0]
    d0=round(slope*81)
    def find(l,r):
        shifts=np.arange(d0-5,d0+6)
        m=min(r,len(f)-max(shifts))
        scores=np.array([normcorr(f[l:m],g[l+dx:m+dx]) for dx in shifts])
        j=scores.argmax()
        shift=float(shifts[j])
        if j>0 and j<len(shifts)-1:
            u,v,w=scores[j-1:j+2]
            shift+=.5*(w-u)/max(2*v-w-u,1e-5)
        return shift,float(scores[j])
    return slope,find(158,388),find(158,280),find(270,388)


def stripes(frame, box):
    """Return candidate luma and blend weight on the original grid for vertical ribbing.
    Estimate the slope on intact strips, align both sides by phase and interpolate.
    The canonical grid normalizes the header to 185x57, independent of source size.
    Returns None for weak matches. Keep a feathered support when blending.
    """
    x,y,w,h=box
    yy,xx=np.indices((150,400),dtype='float32')
    base=mapf(frame.astype('float32'),x+(xx-188)*w/185,y+(yy-26)*h/57)
    slope,(m,score),(left,ls),(right,rs)=estimate(base)
    if score < .58 or abs(m)>27:
        return None
    if ls<.62 or abs(left-m)>2:left=m
    if rs<.62 or abs(right-m)>2:right=m
    dx=(.9*((left+right)*.5+(np.arange(400,dtype='float32')[None,:]-273)*
             (right-left)/116)+.1*m)/81
    up=surf(base,15,dx)
    down_profile=surf(base,96,dx)
    top=mapf(up[None,:],xx+(15-yy)*dx,yy*0)
    bottom=mapf(down_profile[None,:],xx+(96-yy)*dx,yy*0)
    pred=top+((yy-15)/81)*(bottom-top)
    gy,gx=np.indices(frame.shape,dtype='float32')
    u,v=(gx-x)*185/w+188,(gy-y)*57/h+26
    support=gate(u,178,185)*gate(u,384,376)*gate(v,16,23)*gate(v,94,86)
    return mapf(pred,u,v),support
