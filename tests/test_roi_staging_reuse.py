"""Mock-only ROI staging allocation/pixel tests: no actual device, GPU or OS capture."""
from __future__ import annotations
import ctypes
import unittest
from unittest.mock import Mock, patch
import numpy as np
from ap_map_overlay import d3d11_compositor as d3d

class FakeEngine:
    def __init__(self, reuse=True, viewport=(640,360)):
        g=self.g=object.__new__(d3d.D3D11GpuEngine)
        g._vp_size=viewport
        g._roi_stage_size=(0,0)
        g._reuse_roi_staging=False
        g.roi_staging_allocations=0
        g.tex_roi_stage=ctypes.c_void_p()
        g.tex_game_vp=ctypes.c_void_p(1)
        g.dev=ctypes.c_void_p(1001)
        g.ctx=ctypes.c_void_p(1002)
        self.buffers={};self.next=10;self.allocations=[];self.releases=[];self.copy_boxes=[]
        self.fail=False
        self.src=self.pattern(viewport)
        g._CreateTexture2D=self.create_texture
        g._CopySubresourceRegion=self.copy_region
        g._Map=self.map
        g._Unmap=Mock()
        if reuse:g.enable_roi_staging_reuse()
    @staticmethod
    def pattern(viewport):
        w,h=viewport
        a=np.empty((h,w,4),np.uint8)
        a[:,:,0]=np.arange(w,dtype=np.int32)%251
        a[:,:,1]=(np.arange(h,dtype=np.int32)%247)[:,None]
        a[:,:,2]=77
        a[:,:,3]=255
        return a
    def create_texture(self,dev,desc,unused,out):
        if self.fail:return -1
        td=ctypes.cast(desc,ctypes.POINTER(d3d.D3D11_TEXTURE2D_DESC)).contents
        w,h=int(td.Width),int(td.Height)
        channels=1 if td.Format==d3d.DXGI_FORMAT_R8_UNORM else 4
        ptr=ctypes.cast(out,ctypes.POINTER(ctypes.c_void_p))
        ident=self.next;self.next+=1;ptr.contents.value=ident
        # Nontrivial padded RowPitch, initialize deliberately stale bytes.
        pitch=w*channels+32
        self.buffers[ident]=np.full((h,pitch),0xee,np.uint8)
        self.allocations.append((w,h,ident))
        return 0
    def release(self,ptr):
        if ptr is not None and ptr.value:
            self.releases.append(ptr.value)
            self.buffers.pop(ptr.value,None)
            ptr.value=None
    def copy_region(self,ctx,dst,sub,dx,dy,dz,src,srcsub,box):
        b=ctypes.cast(box,ctypes.POINTER(d3d.D3D11_BOX)).contents
        h,w=int(b.bottom-b.top),int(b.right-b.left)
        self.copy_boxes.append((int(dx),int(dy),int(b.left),int(b.top),w,h))
        self.assert_source(src)
        self.buffers[dst.value][dy:dy+h,dx*4:(dx+w)*4]=self.src[b.top:b.bottom,b.left:b.right].reshape(h,w*4)
    def assert_source(self,src):
        assert src.value==self.g.tex_game_vp.value
    def map(self,ctx,tex,sub,mode,flags,out):
        a=self.buffers[tex.value]
        m=ctypes.cast(out,ctypes.POINTER(d3d.D3D11_MAPPED_SUBRESOURCE)).contents
        m.pData=a.ctypes.data;m.RowPitch=a.shape[1];m.DepthPitch=a.nbytes
        return 0

class RoiReuseTests(unittest.TestCase):
    def setup_engine(self,reuse=True,viewport=(640,360)):
        f=FakeEngine(reuse,viewport)
        self.enterContext(patch.object(d3d,'_com_release',side_effect=f.release))
        return f
    def test_alternating_capacity_vs_original(self):
        for reuse,expected in [(True,2),(False,20)]:
            f=FakeEngine(reuse)
            with patch.object(d3d,'_com_release',side_effect=f.release):
                for _ in range(10):
                    f.g._ensure_roi_staging(100,90)
                    f.g._ensure_roi_staging(155,170)
                self.assertEqual(len(f.allocations),expected)
                self.assertEqual(f.g._roi_stage_size,(155,170))
                self.assertEqual(len(f.buffers),1)
                self.assertEqual(f.g.roi_staging_allocations,2 if reuse else 0)
    def test_reuse_bound_and_no_pathological_growth(self):
        f=self.setup_engine();g=f.g
        for w,h in [(100,100),(200,90),(90,170),(110,101),(200,170)]:
            g._ensure_roi_staging(w,h)
        self.assertEqual(g._roi_stage_size,(200,170))
        self.assertEqual(len(f.allocations),3)
        for shape in [(641,1),(1,1081),(0,1),(1,0),(-1,12)]:
            with self.assertRaises(ValueError):g._ensure_roi_staging(*shape)
        self.assertEqual(g._roi_stage_size,(200,170))
        self.assertEqual(len(f.allocations),3)
    def test_transactional_allocation_failure(self):
        f=self.setup_engine();g=f.g
        g._ensure_roi_staging(100,100)
        ptr=g.tex_roi_stage.value
        f.fail=True
        with self.assertRaises(RuntimeError):g._ensure_roi_staging(200,200)
        self.assertEqual(g._roi_stage_size,(100,100))
        self.assertEqual(g.tex_roi_stage.value,ptr)
        self.assertIn(ptr,f.buffers)
        self.assertEqual(g.roi_staging_allocations,1)
    def test_real_roi_readback_exact_pixels_and_no_stale_probes(self):
        f=self.setup_engine();g=f.g
        base,p=g.gpu_read_full_minimap_roi(False)
        first=base.copy()
        self.assertEqual(p,{})
        with_probes,probes=g.gpu_read_full_minimap_roi(True)
        for key in ('boss_bar','f_prompt'):
            self.assertIn(key,probes)
        np.testing.assert_array_equal(base,with_probes)
        capacity=g._roi_stage_size
        # Check exact requested source boxes, including packed probe stride.
        for (name,array),box in zip([('mm',with_probes),*probes.items()], f.copy_boxes[-3:]):
            _,_,x,y,w,h=box
            self.assertEqual(array.shape,(h,w,4),name)
            np.testing.assert_array_equal(array,f.src[y:y+h,x:x+w],err_msg=name)
        f.src[:,:,2]=123
        fresh,none=g.gpu_read_full_minimap_roi(False)
        self.assertEqual(none,{})
        self.assertEqual(g._roi_stage_size,capacity)
        self.assertEqual(len(f.allocations),2)
        np.testing.assert_array_equal(fresh,f.src[:fresh.shape[0],:fresh.shape[1]])
        np.testing.assert_array_equal(base,first) # mapped memory does not escape
        np.testing.assert_array_equal(with_probes,first)
        self.assertTrue(np.all(fresh[:,:,2]==123))
        self.assertTrue(np.all(probes['boss_bar'][:,:,2]==77)) # previous copies independent
    def test_downsample_path_small_and_probe_shapes(self):
        f=self.setup_engine();g=f.g
        vw,vh=g._vp_size;sw,sh=vw//4,vh//4
        for attr in ('raster_state','rtv_down_rt','blend_opaque','vs_fs','ps_down4','srv_game_vp'):
            setattr(g,attr,ctypes.c_void_p(300))
        for attr in ('_RSSetState','_RSSetVP','_OMSetRT','_OMSetBlend','_IASetInputLayout',
                     '_IASetTopology','_VSSetShader','_PSSetShader','_PSSetSRV','_Draw'):
            setattr(g,attr,Mock())
        g.tex_down_rt=ctypes.c_void_p(400)
        g.tex_down_stage=ctypes.c_void_p(401)
        f.buffers[400]=np.full((sh,sw+16),19,np.uint8)
        f.buffers[401]=np.full((sh,sw+16),0xee,np.uint8)
        def gray_copy(ctx,dst,src):f.buffers[dst.value][:]=f.buffers[src.value]
        g._CopyResource=gray_copy
        # Big map fast hint uses smaller minimap shape; all reads remain exact.
        gray,fast,probes=g.gpu_downsample_and_read_minimap(big_map_fast_hint=True)
        self.assertEqual(gray.shape,(sh,sw))
        self.assertTrue(np.all(gray==19));self.assertEqual(probes,{})
        np.testing.assert_array_equal(fast,f.src[:fast.shape[0],:fast.shape[1]])
        gray,full,probes=g.gpu_downsample_and_read_minimap(read_overworld_probes=True)
        self.assertIn('boss_bar',probes);self.assertIn('f_prompt',probes)
        cap=g._roi_stage_size
        before=len(f.allocations)
        f.src[:,:,2]=99
        _,fast2,not_probes=g.gpu_downsample_and_read_minimap(big_map_fast_hint=True)
        self.assertEqual(not_probes,{})
        self.assertEqual(g._roi_stage_size,cap)
        self.assertEqual(len(f.allocations),before)
        self.assertEqual(fast.shape,fast2.shape)
        self.assertTrue(np.all(fast2[:,:,2]==99))
        self.assertTrue(np.all(full[:,:,2]==77))
        self.assertTrue(np.all(probes['f_prompt'][:,:,2]==77))

    def test_actual_viewport_resize_releases_capacity_light_only(self):
        for reuse in (True,False):
            f=FakeEngine(reuse)
            with patch.object(d3d,'_com_release',side_effect=f.release):
                g=f.g
                for key in ('surf1_game_vp','srv_game_vp','rtv_down_rt','tex_down_rt','tex_down_stage'):
                    setattr(g,key,ctypes.c_void_p())
                def fake_view(*args):
                    ctypes.cast(args[-1],ctypes.POINTER(ctypes.c_void_p)).contents.value=222
                    return 0
                g._CreateSRV=g._CreateRTV=fake_view
                g._ensure_roi_staging(155,170)
                ptr=g.tex_roi_stage.value
                g.ensure_viewport_textures(640,360)
                self.assertEqual(g.tex_roi_stage.value,ptr)
                g.ensure_viewport_textures(320,180)
                self.assertEqual(g._vp_size,(320,180))
                if reuse:
                    self.assertFalse(g.tex_roi_stage.value)
                    self.assertEqual(g._roi_stage_size,(0,0))
                    self.assertIn(ptr,f.releases)
                    g._ensure_roi_staging(80,70)
                    self.assertEqual(g._roi_stage_size,(80,70))
                else:
                    self.assertEqual(g.tex_roi_stage.value,ptr)
    def test_device_close_clears_capacity_light(self):
        f=self.setup_engine();g=f.g
        g._ensure_roi_staging(100,100)
        ptr=g.tex_roi_stage.value
        g._release_held_dupl_frame=Mock();g._wgc=None;g.atlas=Mock()
        g.close()
        self.assertFalse(g.tex_roi_stage.value)
        self.assertEqual(g._roi_stage_size,(0,0))
        self.assertIn(ptr,f.releases)

if __name__=='__main__':unittest.main()
