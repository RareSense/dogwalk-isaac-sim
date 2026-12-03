import base64

import numpy as np


class NativeAnimal:
    def __init__(self,stage,key,path=None):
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

    def update(self,data):
        from pxr import Gf
        if self.previous_visible!=data['visible']:
            self.visibility.Set('inherited' if data['visible'] else 'invisible')
            self.collision.Set(data['visible'])
            self.previous_visible=data['visible']
        if not data['visible']:return None
        m=np.frombuffer(base64.b64decode(data['bones']),dtype='<f4').reshape(-1,3,4)
        bones=np.broadcast_to(np.eye(4),(len(m),4,4)).copy()
        bones[:,0]=m[:,0];bones[:,1]=-m[:,2];bones[:,2]=m[:,1]
        center=(bones[self.main]@self.anchor)[:3]
        self.translate.Set(Gf.Vec3d(*center))
        bones[:,:3,3]-=center
        values={i:Gf.Matrix4d(bones[i].T.tolist()) for i in set(entry[1] for entry in self.surfaces)}
        for _,i,attr in self.surfaces:attr.Set(values[i])
        return center
