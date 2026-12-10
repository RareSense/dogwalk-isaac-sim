import base64

import numpy as np


def fabric_hierarchy():
    """Kit's Fabric transform hierarchy for the open stage, to set local transforms without USD (usdrt), or None
    outside Kit. Isaac Sim's own xform utilities use the same calls."""
    try:
        import omni.usd
        import usdrt
        fabric=usdrt.Usd.Stage.Attach(omni.usd.get_context().get_stage_id())
        return usdrt.hierarchy.IFabricHierarchy().get_fabric_hierarchy(fabric.GetFabricId(),fabric.GetStageIdAsStageId())
    except Exception as error:   # outside Kit, or an older Fabric
        print("DOGWALK Fabric hierarchy unavailable:",error,flush=True)
        return None


class NativeAnimal:
    """One released animal (or the leash handle) on the stage, posed every frame from the game's bones.

    `fabric`: a Fabric hierarchy (fabric_hierarchy()) to set the parts' local transforms in Fabric only (FINAL-03:
    wildlife parts were about 250 of 530 USD changes a frame). The root's position stays in USD, where physics and
    the REF-06 world follow read it; only rendering reads the parts."""

    def __init__(self,stage,key,path=None,fabric=None):
        from pxr import Usd,UsdGeom,UsdPhysics
        self.key=key
        path=path or '/World/Wildlife/'+key
        self.root=stage.GetPrimAtPath(path)
        self.translate=self.root.GetAttribute('xformOp:translate')
        self.visibility=UsdGeom.Imageable(self.root).GetVisibilityAttr()
        self.shape=path+'/Collision'
        self.collision=UsdPhysics.CollisionAPI(stage.GetPrimAtPath(self.shape)).GetCollisionEnabledAttr()
        self.surfaces=[]
        for mesh in Usd.PrimRange(self.root):
            if not mesh.IsA(UsdGeom.Mesh) or '_Bone_' not in mesh.GetName():continue
            bone=int(mesh.GetName().rsplit('_Bone_',1)[1])
            self.surfaces.append((str(mesh.GetPath()),bone,mesh.GetAttribute('xformOp:transform')))
        primary=next((e for e in self.surfaces if 'body' in e[0].lower() or '/GEO_leash_handle/' in e[0]),self.surfaces[0])
        self.main=primary[1]
        initial=np.asarray(primary[2].Get(0)).T
        self.anchor=np.linalg.inv(initial)@np.array([0,0,0,1])
        self.previous_visible=None
        # The game's last pose (its encoded bones) and where it put the root: an unchanged pose changes nothing on
        # the stage, so it is not written again (FINAL-03: wildlife made about 300 of the 530 USD changes a frame).
        self.previous_bones=None
        self.previous_center=None
        self.fabric=fabric
        if fabric is not None:
            import usdrt
            self.Matrix=usdrt.Gf.Matrix4d
            self.fabric_paths=[(usdrt.Sdf.Path(path),bone) for path,bone,_ in self.surfaces]

    @staticmethod
    def bones_of(data):
        """The game's bone matrices (base64 3x4 float32, Y up) as 4x4 matrices in the Z-up stage."""
        m=np.frombuffer(base64.b64decode(data['bones']),dtype='<f4').reshape(-1,3,4)
        bones=np.broadcast_to(np.eye(4),(len(m),4,4)).copy()
        bones[:,0]=m[:,0];bones[:,1]=-m[:,2];bones[:,2]=m[:,1]
        return bones

    def center_of(self,data):
        """Where the animal's root goes for this game pose: the anchor point on its main bone."""
        return (self.bones_of(data)[self.main]@self.anchor)[:3]

    def update(self,data):
        self.set_visible(data['visible'])
        if not data['visible']:return None
        if data['bones']==self.previous_bones:return self.previous_center
        center=self.set_bones(self.bones_of(data))
        self.previous_bones,self.previous_center=data['bones'],center
        return center

    def set_visible(self,visible):
        visible=bool(visible)
        if self.previous_visible!=visible:
            self.visibility.Set('inherited' if visible else 'invisible')
            self.collision.Set(visible)
            self.previous_visible=visible

    def set_bones(self,bones):
        from pxr import Gf
        center=(bones[self.main]@self.anchor)[:3]
        self.translate.Set(Gf.Vec3d(*center))
        bones[:,:3,3]-=center
        if self.fabric is not None:
            values={i:self.Matrix(*bones[i].T.ravel().tolist()) for i in set(entry[1] for entry in self.surfaces)}
            for path,i in self.fabric_paths:self.fabric.set_local_xform(path,values[i])
        else:
            values={i:Gf.Matrix4d(bones[i].T.tolist()) for i in set(entry[1] for entry in self.surfaces)}
            for _,i,attr in self.surfaces:attr.Set(values[i])
        return center
