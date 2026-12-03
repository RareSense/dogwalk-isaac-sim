"""Recreate the released birds, carp and leash handle from the independently sampled Godot rigs."""
from collections import defaultdict
from pathlib import Path
import json
import numpy as np
from pxr import Gf, Sdf, Tf, Usd, UsdGeom, UsdPhysics as P, UsdShade, Vt
from game_world import Z_UP
from isaac_objects import usd_matrix, vec3_array, prepare_mesh
from simulation.world_physics import mark, binding, bind, properties

def affine(values):
    a=np.asarray(values,dtype=float)
    b=np.broadcast_to(np.eye(4),(*a.shape[:-1],4,4)).copy()
    b[...,:3,:]=a.reshape(*a.shape[:-1],3,4)
    return b

def apply(points,m):
    return points @ m[:3,:3].T+m[:3,3]

def names(x):
    return Tf.MakeValidIdentifier(x.replace('.','_').replace('-','_'))

def actor_layer(out,inputs,exporter):
    specs=json.loads((inputs/'release-extra-meshes.json').read_text())
    frames=[json.loads(line) for line in (inputs/'release-poses.jsonl').open()]
    stage=Usd.Stage.CreateNew(str(out/'DOGWALK-wildlife.usdc'))
    world=UsdGeom.Xform.Define(stage,'/World')
    stage.SetDefaultPrim(world.GetPrim());stage.SetTimeCodesPerSecond(240)
    UsdGeom.SetStageUpAxis(stage,'Z');UsdGeom.SetStageMetersPerUnit(stage,1.)
    groups=defaultdict(list)
    for path,s in specs['parts'].items(): groups[s['group']].append((path,s))
    refs={}
    for group,parts in groups.items():
        name=group.split('/')[-1]
        handle=group.startswith('accessories')
        semantic='leash_handle' if handle else ('bird' if group.startswith('birds') else 'fish')
        kind='plastic' if handle else 'animal'
        root='/World/'+('Accessories/' if handle else 'Wildlife/')+name
        body=UsdGeom.Xform.Define(stage,root)
        mark(body.GetPrim(),semantic,kind,'loose_tethered' if handle else 'kinematic_wildlife')
        sensor_points=[]; animations=[]
        for path,s in parts:
            relative=s['resource'].split('::')[0].removeprefix('res://')
            if relative not in refs:
                src=exporter.world.asset(relative)
                ref='/World/OriginalLooks/'+names(Path(relative).stem)
                library=UsdGeom.Scope.Define(stage,ref)
                library.GetPrim().GetReferences().AddReference('./assets/'+exporter.asset(relative),'/Asset/Looks')
                refs[relative]=(src,ref)
            src,ref=refs[relative]
            node=next(n for _,n,_ in src.nodes() if names(n['name'])==names(s['name']))
            surfaces=src.data['meshes'][node['mesh']]['primitives']
            part=UsdGeom.Xform.Define(stage,root+'/'+names(s['name']))
            part.GetPrim().SetCustomDataByKey('releasePath',path)
            bone_frames=None
            if 'skeleton' in s:
                bone_frames=np.asarray([affine(f['skeletons'][s['skeleton']])[s['bones']] for f in frames])
                skin=bone_frames[0] @ affine(s['skin'])
            else:
                rigid=np.asarray([affine(f['transforms'][path]) for f in frames])
            for i,data in enumerate(specs['geometry'][s['resource']]):
                mat_idx=surfaces[i]['material']
                mat_name=src.data['materials'][mat_idx]['name']
                mat=UsdShade.Material.Get(stage,ref+'/'+Tf.MakeValidIdentifier(mat_name)+'_'+str(mat_idx))
                if not mat: raise ValueError((relative,mat_name))
                points=np.asarray(data['points']);normals=np.asarray(data['normals']);uv=np.asarray(data['uv'])
                faces=np.asarray(data['faces']).reshape(-1,3)
                if bone_frames is not None:
                    joints=np.asarray(data['joints'],int).reshape(len(points),-1)
                    weights=np.asarray(data['weights']).reshape(joints.shape)
                    pose=np.einsum('vi,vijk->vjk',weights,skin[joints])
                    initial=np.einsum('vij,vj->vi',pose[:,:3,:3],points)+pose[:,:3,3]
                    init_n=np.einsum('vij,vj->vi',pose[:,:3,:3],normals)
                    influence=np.zeros((len(points),len(s['bones'])))
                    np.add.at(influence,(np.arange(len(points))[:,None],joints),weights)
                    ids=np.argmax(influence[faces].sum(axis=1),axis=1)
                else:
                    initial=apply(points,rigid[0]);init_n=normals@rigid[0,:3,:3].T
                    ids=np.zeros(len(faces),int)
                if ('body' in s['name'] or semantic=='fish' or s['name']=='GEO-leash_handle'):
                    sensor_points.append(apply(initial,Z_UP))
                for bone in np.unique(ids):
                    fs=faces[ids==bone];ind,ix=np.unique(fs,return_inverse=True)
                    transforms=bone_frames[:,bone] if bone_frames is not None else rigid
                    inv=np.linalg.pinv(transforms[0])
                    local=apply(initial[ind],inv); ln=init_n[ind]@transforms[0,:3,:3]
                    ln=ln/np.maximum(1e-12,np.linalg.norm(ln,axis=1,keepdims=True))
                    surface_std={'points':local,'normals':ln,'uv':uv[ind],'faces':ix.ravel()}
                    mesh,_,_,_=prepare_mesh(stage,part.GetPath().AppendChild(f'Surface_{i}_Bone_{bone}'),surface_std,mat)
                    mesh.CreatePointsAttr(vec3_array(local));mesh.CreateNormalsAttr(vec3_array(ln))
                    mesh.CreateExtentAttr(vec3_array([local.min(0),local.max(0)]))
                    mark(mesh.GetPrim(),semantic,'steel' if 'hook' in s['name'] else kind,'shares_body')
                    bind(mesh.GetPrim(),binding(stage,'/World',kind))
                    animations.append((mesh.AddTransformOp(),Z_UP@transforms))
        points=np.concatenate(sensor_points)
        lo,hi=points.min(0),points.max(0);origin=(hi+lo)*.5
        primary=next((entry for entry in animations if ('body' in str(entry[0].GetAttr().GetPath()).lower() and not handle) or ('GEO_leash_handle/' in str(entry[0].GetAttr().GetPath()) and handle)),animations[0])
        main=primary[1];anchor=apply(np.asarray([origin]),np.linalg.pinv(main[0]))[0]
        centers=np.array([apply(np.asarray([anchor]),t)[0] for t in main])
        op=body.AddTranslateOp();op.Set(Gf.Vec3d(*origin))
        P.RigidBodyAPI.Apply(body.GetPrim()).CreateKinematicEnabledAttr(not handle)
        mass=(.24 if handle else (.035 if semantic=='bird' else .65))
        P.MassAPI.Apply(body.GetPrim()).CreateMassAttr(mass)
        body.GetPrim().SetCustomDataByKey('massProvenance','Estimated mass of a dog leash handle, small bird or pond carp at game scale')
        # Cook the ellipsoid itself. PhysX would collapse a nonuniformly scaled Sphere to a sphere.
        shape=UsdGeom.Mesh.Define(stage,root+'/Collision')
        dims=np.maximum(.015,(hi-lo)*.5)
        ring_count, sides=5,12
        verts=[(0.,0.,-1.)]+[(np.sin(np.pi*r/(ring_count+1))*np.cos(2*np.pi*j/sides),
                                np.sin(np.pi*r/(ring_count+1))*np.sin(2*np.pi*j/sides),
                                -np.cos(np.pi*r/(ring_count+1))) for r in range(1,ring_count+1) for j in range(sides)]+[(0.,0.,1.)]
        faces=[]
        for j in range(sides):
            k=(j+1)%sides
            faces.extend([(0,1+k,1+j),(len(verts)-1,1+(ring_count-1)*sides+j,1+(ring_count-1)*sides+k)])
            for ring in range(ring_count-1):
                a=1+ring*sides+j;b=1+ring*sides+k
                faces.extend([(a,b,b+sides),(a,b+sides,a+sides)])
        coords=np.array(verts)*dims
        shape.CreatePointsAttr(vec3_array(coords));shape.CreateExtentAttr(vec3_array([-dims,dims]))
        shape.CreateFaceVertexCountsAttr([3]*len(faces));shape.CreateFaceVertexIndicesAttr(np.asarray(faces).ravel().tolist())
        shape.CreateSubdivisionSchemeAttr('none');shape.CreateVisibilityAttr('invisible');P.CollisionAPI.Apply(shape.GetPrim())
        P.MeshCollisionAPI.Apply(shape.GetPrim()).CreateApproximationAttr('convexHull')
        mark(shape.GetPrim(),semantic,kind,'body_proxy');bind(shape.GetPrim(),binding(stage,'/World',kind))
        for index,frame in enumerate(frames):
            if handle and index: break
            center=origin if handle else centers[index]
            t=frame['tick']
            if not handle: op.Set(Gf.Vec3d(*center),t)
            for transform,m in animations:
                matrix=m[index].copy();matrix[:3,3]-=center
                value=usd_matrix(matrix)
                if not index: transform.Set(value)
                if not handle: transform.Set(value,t)
    stage.GetRootLayer().Save()
    return dict(groups=sorted(groups),captured_samples=len(frames))
