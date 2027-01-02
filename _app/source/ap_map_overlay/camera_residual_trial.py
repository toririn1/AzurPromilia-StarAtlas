"""Independent experimental atlas-registered residual cone. Static/synthetic only."""
import cv2
import numpy as np
import math

ANGLES=np.deg2rad(np.arange(120,dtype=np.float32)*3)
RADII=np.arange(10,42,dtype=np.float32)[:,None]
X=61+RADII*np.sin(ANGLES)
Y=61-RADII*np.cos(ANGLES)
def bearing_delta(a,b):return (a-b+180)%360-180

def polar_gray(img):
    g=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY) if img.ndim==3 else img
    g=cv2.resize(g,(123,123),interpolation=cv2.INTER_AREA)
    g=cv2.GaussianBlur(g,(3,3),0)
    return cv2.remap(g,X,Y,cv2.INTER_LINEAR).astype(np.float32)

def robust(current,reference):
    a=polar_gray(reference)
    b=polar_gray(current)
    # Fit affine grayscale exposure, robust to positive cone contribution
    # and bounded registration/occlusion residuals.
    r=a.ravel();y=b.ravel()
    mask=np.ones(r.size,dtype=bool)
    for _ in range(2):
        rr=r[mask];yy=y[mask]
        rm=float(rr.mean());ym=float(yy.mean())
        dx=rr-rm
        gain=float(np.dot(dx,yy-ym)/max(float(np.dot(dx,dx)),1.))
        gain=float(np.clip(gain,.45,1.8));bias=ym-gain*rm
        err=y-(gain*r+bias)
        med=float(np.median(err));mad=max(3.,float(np.median(np.abs(err-med))))
        mask=(err-med>-2.5*mad)&(err-med<1.8*mad)
        if mask.sum()<r.size*.45:return None
    predicted=gain*a+bias
    alpha=(b-predicted)/np.maximum(60,255-predicted)
    # Reject opaque overlays and strong reference edges instead of retaining
    # large positive outliers as apparent whitening.
    angular_grad=np.abs(np.roll(a,-1,axis=1)-np.roll(a,1,axis=1))
    radial_grad=np.abs(np.roll(a,-1,axis=0)-np.roll(a,1,axis=0))
    good=(alpha<.33)&(alpha>-.16)&(angular_grad<22)&(radial_grad<22)
    alpha=np.where(good,alpha,0)
    # Four radial bands. A cone should remain angularly coherent as alpha fades.
    bands=np.median(alpha.reshape(4,8,120),axis=1)
    bands-=np.median(bands,axis=1,keepdims=True)
    bands=(np.roll(bands,1,axis=1)+2*bands+np.roll(bands,-1,axis=1))*.25
    tri=np.concatenate([bands,bands,bands],axis=1)
    pref=np.pad(np.cumsum(tri,axis=1),((0,0),(1,0)))
    ctr=np.arange(120)+120
    support=np.pad(np.cumsum(np.concatenate([bands>.018]*3,axis=1),axis=1),((0,0),(1,0)))
    def av(lo,hi):return (pref[:,ctr+hi]-pref[:,ctr+lo])/(hi-lo)
    best=[]
    for hw in (15,16,18):
        inside=av(-hw,hw+1)
        left=av(-hw-9,-hw-3);right=av(hw+4,hw+10)
        contrast=np.minimum(inside-left,inside-right)
        covered=(support[:,ctr+hw+1]-support[:,ctr-hw])/(2*hw+1)
        valid=(((covered>.65).sum(axis=0)>=3)&((contrast>.025).sum(axis=0)>=3))&(contrast[:2].mean(axis=0)>.055)&(contrast[:2].mean(axis=0)-contrast[-1]>.015)
        score=contrast.mean(axis=0)
        for j in np.flatnonzero(valid):best.append((float(score[j]),int(j),hw))
    if not best:return None
    best.sort(reverse=True)
    top=best[0]
    second=next((z for z in best if abs(bearing_delta(z[1]*3,top[1]*3))>=24),None)
    if second is not None and second[0]>.88*top[0]:return None
    return top[1]*3.,top[0],top[2]



# Experimental GPS-only recovery. No raw sector replacement, no actor substitution.
import os
MASK=(np.ogrid[:246,:246][1]-122.5)**2+(np.ogrid[:246,:246][0]-122.5)**2>121.5**2
HANN=cv2.createHanningWindow((246,246),cv2.CV_32F)
def qualified_candidate(disk,ref):
    if disk is None or ref is None or disk.shape[:2]!=(246,246) or ref.shape[:2]!=(246,246): return None
    m=disk[:,:,:3].copy(); r=ref[:,:,:3].copy()
    m[MASK]=0; r[MASK]=0
    a=polar_gray(r).ravel(); b=polar_gray(m).ravel()
    dx=a-a.mean(); dy=b-b.mean()
    denom=float(np.dot(dx,dx)); denb=float(np.dot(dy,dy))
    if min(denom,denb)<1: return None
    corr=float(np.dot(dx,dy)/math.sqrt(denom*denb))
    rmse=float(np.sqrt(np.mean((dy-dx*(np.dot(dx,dy)/denom))**2)))
    if corr<.88 or rmse>16: return None
    rg=cv2.cvtColor(r,cv2.COLOR_BGR2GRAY).astype(np.float32)
    mg=cv2.cvtColor(m,cv2.COLOR_BGR2GRAY).astype(np.float32)
    shift,response=cv2.phaseCorrelate(rg,mg,HANN)
    if not all(map(math.isfinite,(*shift,response))) or response<.60 or max(map(abs,shift))>1.: return None
    result=robust(m,r)
    return result[0] if result is not None and result[1]>=.085 else None

class ResidualGate:
    def __init__(self):
        self.reset()
    def reset(self):
        self.context=None
        self.anchor=None
        self.pending=None
        self.last_sample=-math.inf
        self.result=None
    def view_at(self,now):
        return self.result[0] if self.result and 0<=now-self.result[1]<=.25 else None
    def observe(self, *, context, now, raw, raw_accepted, fixed, candidate_factory):
        if context!=self.context:
            self.reset();self.context=context
        if not fixed or not math.isfinite(now):
            self.reset();return None
        if raw is not None:
            self.pending=self.result=None
            if raw_accepted and math.isfinite(raw):self.anchor=(raw%360.,now)
            else:self.anchor=None
            return None
        if self.anchor is None or not 0<=now-self.anchor[1]<=1.5:
            self.pending=self.result=None;return None
        if now-self.last_sample<.15: return self.view_at(now)
        self.last_sample=now
        candidate=candidate_factory()
        if candidate is None or not math.isfinite(candidate) or abs(bearing_delta(candidate,self.anchor[0]))>25.:
            self.pending=self.result=None;return None
        old=self.pending;self.pending=(candidate,now)
        if old is None or not 0<now-old[1]<=.6 or abs(bearing_delta(candidate,old[0]))>15.:
            self.result=None;return None
        self.result=(candidate,now)
        return candidate

def residual_gate_from_environment():
    return ResidualGate() if os.environ.get("AP_CAMERA_RESIDUAL_TRIAL")=="1" and os.environ.get("AP_DIAGNOSTIC_DRIVE","").upper()=="F:" else None
