"""Pinned local Guide height raster adapter; no fetching, no game, no writes.
Height source is a map elevation raster, not collision, a mesh or flight clearance proof.
"""
from __future__ import annotations
from collections import OrderedDict
import hashlib, io, json, math
from pathlib import Path
import numpy as np
from PIL import Image
from .mcp_static_catalog import safe_path

META_SHA='9fdc255ed2ae19a621fd88e81d99eaba2aec0c51486afc5dcceaf28a34e9a491'
MANIFEST_SHA='b15ca60fb6bfe2a5d244942b2d3e568797ad7953fbe971df3dc8d45d446f5904'
SOURCE_SHA='14453041c64ae37ba36225cf7d99371132decb4ef9df85d8b4225a8f4b171a83'
SOURCES={100000:('100','b80e9f505a4937dadfec7610877b3c3f98f0ab0111e4c86655fb31b3975cb262',287428,(11.,-44.,2100.,2100.,0.),(65.9,491.37)),
         101000:('101','ed41af1bcd41487ffa1de70b0ea4e6ed2d74526ff99f50d006caed8283aa8371',284332,(600.,600.,2500.,2500.,0.),(0.,490.81)),
         200000:('200','f5ab59e17e8e885ac540bbe4a8e35b1821d06a435a286c7e934e9175112bdba8',210028,(20.,-2.2894,350.,350.,180.),(6.,40.88))}
N=513


def _read_pinned(path,sha,limit):
    # fixed, operator-selected directory and exact pinned file names only; no arbitrary tool paths
    path=safe_path(path)
    if not path.is_file() or path.is_symlink():raise ValueError('missing or unsafe pinned asset')
    with path.open('rb') as f: raw=f.read(limit+1)
    if len(raw)>limit or hashlib.sha256(raw).hexdigest()!=sha:raise ValueError('pinned asset mismatch')
    return raw


def _unique(pairs):
    d={}
    for k,v in pairs:
        if k in d:raise ValueError('duplicate JSON key')
        d[k]=v
    return d


def _json(raw):
    def bad(s):raise ValueError('nonfinite JSON')
    return json.loads(raw,object_pairs_hook=_unique,parse_constant=bad)


def _finite(x):return type(x) in (int,float) and math.isfinite(x)


class HeightGrid:
    """One explicit square lattice, orientation per Guide locator.py 202–209.
    Source samples n×n spanning both map endpoints; no extrapolation/clamping.
    """
    def __init__(self, encoded, xf, h_range, revision, *, neighbor_margin=1):
        if not isinstance(encoded,np.ndarray) or encoded.ndim!=2 or encoded.shape[0]!=encoded.shape[1] or not 3<=encoded.shape[0]<=N or encoded.dtype!=np.uint16:raise ValueError('invalid height array')
        if len(xf)!=5 or not all(_finite(x) for x in xf) or xf[2]<=0 or xf[3]<=0:raise ValueError('invalid transform')
        if len(h_range)!=2 or not all(_finite(x) for x in h_range) or h_range[0]>h_range[1]:raise ValueError('invalid height range')
        if type(neighbor_margin) is not int or not 0<=neighbor_margin<=2:raise ValueError('invalid neighbor margin')
        self.data=encoded.copy();self.data.setflags(write=False);self.n=encoded.shape[0]
        self.xf=tuple(xf);self.low,self.high=h_range;self.revision=revision;self.margin=neighbor_margin
        self.quantum=(self.high-self.low)/65535
        a=math.radians(xf[4]);self.cs=math.cos(a);self.sn=math.sin(a)
        self.cache=OrderedDict()

    def grid_xy(self,x,z):
        if not (_finite(x) and _finite(z)):raise ValueError('nonfinite world coordinate')
        ox,oz,sw,sh,_=self.xf;a=(x-ox)/sw;b=-(z-oz)/sh
        u=a*self.cs-b*self.sn+.5;v=a*self.sn+b*self.cs+.5
        if not 0<=u<=1 or not 0<=v<=1:return None
        return u*(self.n-1),v*(self.n-1)

    def world_xz(self,u,v):
        ox,oz,sw,sh,_=self.xf;du=u-.5;dv=v-.5
        return (du*self.cs+dv*self.sn)*sw+ox, (du*self.sn-dv*self.cs)*sh+oz

    def _height(self,n):return float(n)*self.quantum+self.low

    def anchor_ground_y(self,x,z):
        xy=self.grid_xy(x,z)
        if xy is None:return None
        ix,iy=(int(round(q)) for q in xy)
        return self._height(self.data[iy,ix])

    def corridor(self,a,b):
        # The encode lattice step is one grid interval. Use equal line subdivisions
        # so every t has a sample within 0.5 Chebyshev grid intervals. Round sample
        # to nearest node: another 0.5; all four bilinear cell corner nodes ≤1 away.
        # Thus ±2 nodes includes ALL interpolating cell corners; +margin adds guard
        # cells. Refuse if expanded corridor extends beyond map: no silent clamping.
        ka=(a['x'],a['z']);kb=(b['x'],b['z']);key=tuple(sorted((ka,kb)))
        if key in self.cache:
            mx,ga,gb=self.cache[key];self.cache.move_to_end(key)
            if ka!=key[0]:ga,gb=gb,ga
            return self._answer(mx,ga,gb)
        axy=self.grid_xy(*key[0]);bxy=self.grid_xy(*key[1]);
        if axy is None or bxy is None:return {'complete':False,'reason':'outside raster'}
        x0,y0=axy;x1,y1=bxy;n=max(1,int(math.ceil(max(abs(x1-x0),abs(y1-y0)))))
        xs=np.rint(np.linspace(x0,x1,n+1)).astype(np.int32);ys=np.rint(np.linspace(y0,y1,n+1)).astype(np.int32)
        radius=2+self.margin
        if xs.min()<radius or ys.min()<radius or xs.max()+radius>=self.n or ys.max()+radius>=self.n:
            return {'complete':False,'reason':'corridor margin outside raster'}
        offsets=np.arange(-radius,radius+1,dtype=np.int32)
        # Broadcast over at most 513*7*7 nodes. uint16 data only and bounded temp arrays.
        block=self.data[ys[:,None,None]+offsets[None,:,None],xs[:,None,None]+offsets[None,None,:]]
        mx=self._height(block.max())+self.quantum # conservative one-quantization-step guard
        ga=self.anchor_ground_y(*key[0]);gb=self.anchor_ground_y(*key[1])
        self.cache[key]=(mx,ga,gb)
        if len(self.cache)>512:self.cache.popitem(last=False)
        if ka!=key[0]:ga,gb=gb,ga
        return self._answer(mx,ga,gb)

    def _answer(self,mx,ga,gb):
        return {'complete':True,'revision':self.revision,'max_ground_y':mx,'ground_a_y':ga,'ground_b_y':gb,
                'quantization_guard_m':self.quantum,'neighbor_margin_cells':self.margin}


class GuideTerrain:
    """Explicit trusted local source root; metadata/hash pinned, lazy per area, no I/O per edge after load."""
    def __init__(self,root,atlas_root):
        self.root=safe_path(Path(root));self.atlas=safe_path(Path(atlas_root))
        self.meta=_json(_read_pinned(self.root/'guide-map-height-meta.json',META_SHA,16384))
        self.manifest=_json(_read_pinned(self.root/'height-raster-manifest.json',MANIFEST_SHA,16384))
        if self.meta.get('source_sha256')!=SOURCE_SHA or self.manifest.get('meta_sha')!=SOURCE_SHA:raise ValueError('source revision mismatch')
        self.grids={}

    def load(self,area):
        if area in self.grids:return self.grids[area]
        if area not in SOURCES:raise ValueError('unsupported area')
        gid,sha,size,xf,hr=SOURCES[area]
        meta=next((m for m in self.meta['maps'] if m['id']==gid),None)
        rec=next((m for m in self.manifest['results'] if m['id']==gid),None)
        if meta is None or rec is None or tuple(meta['xf'])!=xf or (meta['h']['min'],meta['h']['max'])!=hr or meta['h']['n']!=N:raise ValueError('metadata mismatch')
        if rec['sha256']!=sha or rec['bytes']!=size or rec['size']!=[N,N] or rec['mode']!='RGB' or rec['chunk']!='VP8L' or rec['lossless_marker'] is not True:raise ValueError('raster manifest mismatch')
        # Native public atlas metadata only. Verify all coordinate transform parameters,
        # dimensions, area ID and top_left origin; no game files/private profiles.
        f=safe_path(self.atlas/str(area)/'map.json')
        if not f.is_file() or f.is_symlink():raise ValueError('native atlas metadata missing')
        with f.open('rb') as stream: native_raw=stream.read(128*1024+1)
        if len(native_raw)>128*1024:raise ValueError('native atlas metadata too large')
        nat=_json(native_raw)
        if (nat['area_id']!=area or nat['coordinate_origin']!='top_left' or
            tuple(nat['map_offset']+nat['scene_size']+[nat['map_rotation']])!=xf or
            nat['width']!=meta['tex'] or nat['height']!=meta['tex']):raise ValueError('native atlas transform mismatch')
        raw=_read_pinned(self.root/f'guide-h-{gid}.webp',sha,size)
        if len(raw)!=size or raw[0:4]!=b'RIFF' or raw[8:12]!=b'WEBP' or raw[12:16]!=b'VP8L':raise ValueError('wrong lossless WebP header')
        with Image.open(io.BytesIO(raw)) as im:
            if im.format!='WEBP' or im.mode!='RGB' or im.size!=(N,N) or getattr(im,'n_frames',1)!=1:raise ValueError('wrong raster format')
            arr=np.asarray(im,dtype=np.uint8)
            values=(arr[...,0].astype(np.uint16)<<8)|arr[...,1].astype(np.uint16)
        self.grids[area]=HeightGrid(values,xf,hr,sha,neighbor_margin=1)
        return self.grids[area]

    def __call__(self,a,b):
        if a['area_id']!=b['area_id']:return {'complete':False,'reason':'cross-region'}
        try:return self.load(a['area_id']).corridor(a,b)
        except (OSError,ValueError,KeyError,TypeError):return {'complete':False,'reason':'missing or invalid pinned terrain'}
