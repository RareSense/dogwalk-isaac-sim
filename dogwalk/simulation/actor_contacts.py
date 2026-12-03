"""Fit moving contact shapes to the released character artwork at each captured pose."""
import numpy as np
from pxr import Gf,Usd,UsdGeom,UsdPhysics as P
from simulation.world_physics import mark,bind,binding

def contact_group(actor,node):
    if actor=='Dog':
        for needle,group in [('leg_front','FrontLegs'),('leg_rear','HindLegs'),('tail','Tail'),('nose','Nose')]:
            if needle in node:return group
        return 'Body' if any(s in node for s in ('body','under_side','cape','collar','skirt')) else 'Head'
    for needle,group in [('arm','Arms'),('thumb','Hands'),('treat','Hands'),('shoe','Shoes'),('leg','Legs'),('torso','Torso'),('scarf','Torso')]:
        if needle in node:return group
    return 'Head'

CONTACT_PARTS={
 'Child':{'Head':('head','animal',False),'Torso':('torso','fabric',False),'Arms':('arm','fabric',True),
          'Hands':('thumb','fabric',True),'Legs':('leg','fabric',True),'Shoes':('shoe','rubber',True)},
 'Dog':{'Head':('head','animal',False),'Body':('under_side','animal',False),'FrontLegs':('leg_front','animal',True),
        'HindLegs':('leg_rear','animal',True),'Tail':('tail','animal',False),'Nose':('nose','animal',False)}
}
def authored_contacts(stage):
    count=0
    for actor,fields in CONTACT_PARTS.items():
        path='/World/Characters/'+actor
        old=stage.GetPrimAtPath(path+'/Collision')
        old.AddAppliedSchema('PhysxTriggerAPI')
        mark(old,actor.lower(),'animal','character_extent_trigger')
        shape_path=path+'/Poses/Pose_{:03d}/'+actor
        base=UsdGeom.Mesh.Get(stage,shape_path.format(0))
        faces=np.asarray(base.GetFaceVertexIndicesAttr().Get()).reshape(-1,3)
        initial=np.asarray(base.GetPointsAttr().Get())
        samples=[np.asarray(UsdGeom.Mesh.Get(stage,shape_path.format(i)).GetPointsAttr().Get()) for i in range(121)]
        matrices=[np.asarray(UsdGeom.XformCache(i*16).GetLocalToWorldTransform(stage.GetPrimAtPath(path))).T for i in range(121)]
        for label,(key,kind,split) in fields.items():
            name='GEO_'+('pinda_' if actor=='Child' else 'chocomel_')+key+'_Surface_0'
            subset=UsdGeom.Subset.Get(stage,base.GetPath().AppendChild(name))
            indices=np.unique(faces[np.asarray(subset.GetIndicesAttr().Get())])
            groups=[indices]
            if split:
                # Find the two separated sides in the source pose, retaining the same vertices throughout playback.
                v=initial[indices];axis=int(np.argmax([np.ptp(v[:,a]) for a in (0,1)]))
                pivots=np.array([v[v[:,axis].argmin()],v[v[:,axis].argmax()]])
                for _ in range(12):
                    ids=np.linalg.norm(v[:,None]-pivots,axis=2).argmin(axis=1)
                    pivots=np.array([v[ids==i].mean(0) for i in (0,1)])
                groups=[indices[ids==i] for i in (0,1)]
            for i,idx in enumerate(groups):
                loc=label+(str(i+1) if split else '')
                root=UsdGeom.Xform.Define(stage,'/World/CharacterContacts/'+actor+'/'+loc)
                mark(root.GetPrim(),actor.lower()+'_'+label.lower(),kind,'kinematic_body_part')
                P.RigidBodyAPI.Apply(root.GetPrim()).CreateKinematicEnabledAttr(True)
                translation=root.AddTranslateOp();direction=root.AddOrientOp()
                sizes=[];previous=None
                for j,(frame,m) in enumerate(zip(samples,matrices)):
                    verts=frame[idx]@m[:3,:3].T+m[:3,3]
                    if len(verts)<3 or np.max(np.ptp(verts,axis=0))<.001: continue
                    mean=verts.mean(0);_,axes=np.linalg.eigh(np.cov((verts-mean).T))
                    along=axes[:,-1]
                    if previous is not None and previous@along<0:along=-along
                    previous=along
                    local=(verts-mean)@axes;lo,hi=local.min(0),local.max(0)
                    center=mean+axes@((lo+hi)/2);extent=hi-lo;sizes.append(extent)
                    rot=Gf.Quatf(Gf.Rotation(Gf.Vec3d.ZAxis(),Gf.Vec3d(*along)).GetQuat())
                    translation.Set(Gf.Vec3d(*center),j*16);direction.Set(rot,j*16)
                    if j==0: translation.Set(Gf.Vec3d(*center));direction.Set(rot)
                if not sizes:raise ValueError('Missing source poses for '+str(root.GetPath()))
                dim=np.median(sizes,axis=0)
                radius=max(.012,float((dim[0]+dim[1])*.225))
                shape=UsdGeom.Capsule.Define(stage,root.GetPath().AppendChild('Shape'))
                shape.CreateAxisAttr('Z');shape.CreateRadiusAttr(radius);shape.CreateHeightAttr(max(.001,float(dim[2])-2*radius))
                shape.CreateVisibilityAttr('invisible');P.CollisionAPI.Apply(shape.GetPrim())
                mark(shape.GetPrim(),actor.lower()+'_'+label.lower(),kind,'fitted_capsule');bind(shape.GetPrim(),binding(stage,'/World',kind))
                count+=1
        # Every displayed pose uses the same contact assignment for a given original material subset.
        root=stage.GetPrimAtPath(path+'/Poses')
        defs={}
        for prim in Usd.PrimRange(root):
            if not prim.IsA(UsdGeom.Subset):continue
            node=prim.GetName().split('_Surface_')[0].lower()
            if node not in defs:
                family=contact_group(actor,node)
                targets=[q.GetPath().AppendChild('Shape') for q in stage.GetPrimAtPath('/World/CharacterContacts/'+actor).GetChildren() if q.GetName().startswith(family)]
                kind='animal'
                if actor=='Child':
                    if any(k in node for k in ('arm','hat','leg','scarf','thumb','torso')):kind='fabric'
                    if 'shoe' in node:kind='rubber'
                    if 'treat' in node:kind='food'
                cls=stage.CreateClassPrim('/CharacterSurfaceDefinitions/'+actor+'/'+node)
                mark(cls,node,kind,'attached_character_surface');bind(cls,binding(stage,'/World',kind))
                cls.CreateRelationship('sim:representedBy').SetTargets(targets);defs[node]=cls.GetPath()
            prim.GetInherits().AddInherit(defs[node])
    return count
