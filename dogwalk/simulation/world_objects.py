"""Portable native rigid bodies and mechanisms for parts that were animation or scenery in the game."""
import math
import re
import numpy as np
from pxr import Gf, Usd, UsdGeom, UsdPhysics as P, UsdShade
from export_world import array3
from isaac_objects import editable_root, usd_matrix
from simulation.world_physics import mark, bind, binding, mesh_contact, PROFILES, properties

# Maximum leash length in the shipped DOGWALK scene (release v1.0.4), measured 2026-12-04.
RELEASE_LEASH_MAX_M = 6.0

def world_matrix(prim):
    return np.asarray(UsdGeom.XformCache(0).GetLocalToWorldTransform(prim)).T

def vector_points(prim):
    points=np.asarray(UsdGeom.Mesh(prim).GetPointsAttr().Get())
    mat=world_matrix(prim)
    return points@mat[:3,:3].T+mat[:3,3]

def surfaces(root):
    return [p for p in Usd.PrimRange(root,Usd.TraverseInstanceProxies()) if p.IsA(UsdGeom.Mesh)
            and UsdGeom.Imageable(p).ComputeVisibility(0)!='invisible' and p.GetAttribute('points').Get()]

def mass_properties(prim,world_points,amount,source):
    center=world_points.mean(axis=0)
    _,axes=np.linalg.eigh(np.cov((world_points-center).T))
    if np.linalg.det(axes)<0: axes[:,0]*=-1
    local=(world_points-center)@axes
    lo,hi=local.min(0),local.max(0);dim=np.maximum(.004,hi-lo)
    center=center+axes@(.5*(lo+hi))
    mass=P.MassAPI.Apply(prim)
    mass.CreateMassAttr(float(amount))
    mass.CreateCenterOfMassAttr(Gf.Vec3f(*(center-world_matrix(prim)[:3,3])))
    mass.CreateDiagonalInertiaAttr(Gf.Vec3f(*(amount*(np.sum(dim*dim)-dim*dim)/12)))
    basis=np.eye(4);basis[:3,:3]=axes
    mass.CreatePrincipalAxesAttr(Gf.Quatf(usd_matrix(basis).ExtractRotationQuat()))
    prim.SetCustomDataByKey('massProvenance',source+'; center and principal inertias estimated with an oriented bounding box')

def move_meshes(stage,newpath,originals,semantic,kind,mass=None):
    """Bake authored instance transforms into metre-scale body-local vertices before applying physics."""
    originals=list(originals)
    visible=[p for obj in originals for p in surfaces(obj)]
    data=[(p,vector_points(p),UsdShade.MaterialBindingAPI(p).ComputeBoundMaterial()[0]) for p in visible]
    if not data: raise ValueError('No renderable geometry at '+str(originals[0].GetPath()))
    full=np.concatenate([points for _,points,_ in data])
    center=(full.min(0)+full.max(0))*.5
    body=UsdGeom.Xform.Define(stage,newpath)
    body.AddTranslateOp().Set(Gf.Vec3d(*center));body.AddOrientOp().Set(Gf.Quatf(1))
    P.RigidBodyAPI.Apply(body.GetPrim());mark(body.GetPrim(),semantic,kind,'dynamic')
    for index,(original,points,colour) in enumerate(data):
        old=UsdGeom.Mesh(original)
        mesh=UsdGeom.Mesh.Define(stage,newpath+f'/Part_{index:02}')
        mesh.CreatePointsAttr(array3(points-center));mesh.CreateExtentAttr(array3([points.min(0)-center,points.max(0)-center]))
        mesh.CreateFaceVertexCountsAttr(old.GetFaceVertexCountsAttr().Get())
        mesh.CreateFaceVertexIndicesAttr(old.GetFaceVertexIndicesAttr().Get());mesh.CreateSubdivisionSchemeAttr('none')
        mesh.CreateDoubleSidedAttr(old.GetDoubleSidedAttr().Get())
        matrix=world_matrix(original)[:3,:3]
        if np.linalg.det(matrix)<0: mesh.CreateOrientationAttr('leftHanded' if old.GetOrientationAttr().Get()=='rightHanded' else 'rightHanded')
        normals=old.GetNormalsAttr().Get()
        if normals:
            n=np.asarray(normals)@np.linalg.pinv(matrix);n/=np.maximum(1e-12,np.linalg.norm(n,axis=1,keepdims=True))
            mesh.CreateNormalsAttr(array3(n));mesh.SetNormalsInterpolation(old.GetNormalsInterpolation())
        for var in UsdGeom.PrimvarsAPI(old).GetPrimvarsWithValues():
            if var.GetPrimvarName() not in ('st','st1','displayColor','displayOpacity'):continue
            pv=UsdGeom.PrimvarsAPI(mesh).CreatePrimvar(var.GetPrimvarName(),var.GetTypeName(),var.GetInterpolation())
            pv.Set(var.ComputeFlattened())
        if colour:UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(colour)
        old_tag=original.GetCustomDataByKey('dogwalkPhysics') or {}
        material=old_tag.get('material',kind)
        mark(mesh.GetPrim(),semantic,material,'rigid_part');bind(mesh.GetPrim(),binding(stage,'/World',material))
        mesh_contact(mesh.GetPrim(),'convexHull')
        mesh.GetPrim().SetCustomDataByKey('sourcePrim',str(original.GetPath()))
    for obj in originals:
        path=str(obj.GetPath())
        shapes=[str(p.GetPath()) for p in Usd.PrimRange(obj,Usd.TraverseInstanceProxies()) if p.HasAPI(P.CollisionAPI)]
        for sh in shapes: P.CollisionAPI(editable_root(stage,sh)).CreateCollisionEnabledAttr(False)
        src=editable_root(stage,path)
        UsdGeom.Imageable(src).CreateVisibilityAttr('invisible')
        src.CreateRelationship('sim:representedBy').SetTargets([body.GetPath()])
    if mass is None:
        _,axes=np.linalg.eigh(np.cov(full.T));size=np.ptp(full@axes,axis=0)
        mass=max(.002,float(np.prod(size)*math.pi/6*PROFILES[kind][3]))
        origin='Estimated from game dimensions, ellipsoid volume and '+str(PROFILES[kind][3])+' kg/m³ bulk density'
    else: origin='Estimated game-scale mass in kg'
    mass_properties(body.GetPrim(),full,mass,origin)
    bind(body.GetPrim(),binding(stage,'/World',kind))
    return body.GetPrim()

def make_joint(stage,path,parent,child,anchor,axis,limits,slide=False,stiffness=0.,damping=1.):
    joint=(P.PrismaticJoint if slide else P.RevoluteJoint).Define(stage,path)
    joint.CreateAxisAttr('X')
    joint.CreateLowerLimitAttr(limits[0]);joint.CreateUpperLimitAttr(limits[1])
    direction=Gf.Vec3d(*axis).GetNormalized()
    rotation=Gf.Rotation(Gf.Vec3d.XAxis(),direction)
    for owner,rel,point,orient in [(parent,joint.CreateBody0Rel(),joint.CreateLocalPos0Attr(),joint.CreateLocalRot0Attr()),
                                   (child,joint.CreateBody1Rel(),joint.CreateLocalPos1Attr(),joint.CreateLocalRot1Attr())]:
        mat=UsdGeom.XformCache(0).GetLocalToWorldTransform(owner) if owner else Gf.Matrix4d(1)
        if owner: rel.SetTargets([owner.GetPath()])
        point.Set(Gf.Vec3f(mat.GetInverse().Transform(Gf.Vec3d(*anchor))))
        orient.Set(Gf.Quatf(mat.ExtractRotationQuat().GetInverse()*rotation.GetQuat()))
    joint.CreateCollisionEnabledAttr(False)
    drive=P.DriveAPI.Apply(joint.GetPrim(),'linear' if slide else 'angular')
    drive.CreateTypeAttr('force');drive.CreateTargetPositionAttr(0)
    drive.CreateStiffnessAttr(stiffness);drive.CreateDampingAttr(damping);drive.CreateMaxForceAttr(45. if slide else 12.)
    joint.GetPrim().SetCustomDataByKey('provenance','Pivot and direction from the displayed parts; travel, drive, and friction are simulation estimates')
    return joint

def center(prim):
    return np.asarray(UsdGeom.BBoxCache(0,['default']).ComputeWorldBound(prim).ComputeAlignedRange().GetMidpoint())

def plank_motion(world):
    from game_world import node_matrix
    path='assets/props/fence_gate/PR-fence_gate.gltf'
    asset=world.asset(path);data=asset.data
    place=next(m for p,m in world.placed_assets() if p==path)
    def pose(name):
        nodes=[item.copy() for item in data['nodes']]
        anim=next(a for a in data['animations'] if a['name']==name)
        for channel in anim['channels']:
            sampler=anim['samplers'][channel['sampler']];target=channel['target']
            nodes[target['node']][target['path']]=asset.array(sampler['output'])[0]
        def visit(i,parent):
            node=nodes[i];m=parent@node_matrix(node)
            if node['name']=='P-plank':return m
            for child in node.get('children',[]):
                result=visit(child,m)
                if result is not None:return result
        for i in data['scenes'][data.get('scene',0)]['nodes']:
            found=visit(i,place)
            if found is not None:return found
        raise ValueError('Plank bone missing')
    closed,opened=pose('RESET'),pose('opened')
    rotation=Gf.Rotation(usd_matrix(opened@np.linalg.inv(closed)).ExtractRotationQuat())
    return closed[:3,3],np.asarray(rotation.GetAxis()),rotation.GetAngle()

def author_objects(stage,world):
    roots=[]
    fire=None
    for p in stage.Traverse(Usd.TraverseInstanceProxies()):
        source=p.GetCustomDataByKey('gameSource')
        if not source or not str(p.GetPath()).startswith('/World/Environment/'):continue
        if re.search(r'/LI-log_00[123]\.gltf$',source): roots.append(str(p.GetPath()))
        if source.endswith('/PR-fireplace.gltf'): fire=str(p.GetPath())
    for i,path in enumerate(sorted(roots)):
        move_meshes(stage,f'/World/LooseProps/FallenLog_{i+1:02}',[stage.GetPrimAtPath(path)],'fallen_log','wood')
    if not fire: raise ValueError('Missing firepit')
    pieces=[str(p.GetPath()) for p in stage.GetPrimAtPath(fire).GetChildren() if 'burnt_log' in p.GetName() or 'coal_piece' in p.GetName()]
    for path in pieces:
        char='coal_piece' in path
        move_meshes(stage,'/World/LooseProps/'+path.rsplit('/',1)[1],[stage.GetPrimAtPath(path)],'charcoal' if char else 'burnt_log','charcoal' if char else 'charred_wood')
    live='/World/LiveObjects/'
    for group in ('branch','shovel','traffic_cone','tennis_ball','gate','snowman'):
        for part in stage.GetPrimAtPath(live+group).GetChildren():
            for mesh in surfaces(part):
                mat=UsdShade.MaterialBindingAPI(mesh).ComputeBoundMaterial()[0]
                shader=mat.GetPrim().GetName().rsplit('_',1)[0] if mat else ''
                family='fence_gate' if group=='gate' else group
                sem,kind,_=properties('assets/props/'+family+'/live',part.GetName(),shader)
                mark(mesh,sem,kind,'shares_body' if group!='snowman' else 'fixed_decoration')
                bind(mesh,binding(stage,'/World',kind))
                if group=='snowman' or (group=='gate' and part.GetName() in ('GEO_fence_gate_hinge','GEO_fence_nail_04')):
                    mesh_contact(mesh,'convexHull')
    plank=stage.GetPrimAtPath(live+'gate/GEO_fence_plank_05')
    pivot,axis,travel=plank_motion(world)
    moving=move_meshes(stage,'/World/Mechanisms/LoosePlank',[plank],'fence_plank','wood',1.3)
    hinge=make_joint(stage,'/World/Joints/PlankHinge',None,moving,pivot,axis,(0.,travel),stiffness=6.,damping=.4)
    hinge.GetPrim().SetCustomDataByKey('provenance','Axis, pivot and travel from the original P-plank bone in the RESET and opened animations. Mass and motor response are estimates.')
    leaf=stage.GetPrimAtPath(live+'gate/GEO_fence_gate')
    # The game embeds both ends of the loose board in its supports, and the gate hinge inside its post.
    # Exclude each attached member's own mounting wood from its sweep. Each post still stops other bodies.
    from simulation.build_scene import GATE
    # The released open pose also overlaps the fixed upper slat. Keep both boards solid to robots
    # while allowing this specific original pair to reach the artist's opening angle.
    for body, mounts in ((leaf,('LI_fence_pole_01_12',)),
                         (moving,('LI_fence_pole_01_001_13','LI_fence_pole_02_002_14','LI_fence_plank_06_004_11'))):
        filtered=P.FilteredPairsAPI.Apply(body).CreateFilteredPairsRel()
        for mount in mounts:
            post=stage.GetPrimAtPath(GATE+'/'+mount)
            for shape in Usd.PrimRange(post,Usd.TraverseInstanceProxies()):
                if shape.HasAPI(P.CollisionAPI) and P.CollisionAPI(shape).GetCollisionEnabledAttr().Get():
                    filtered.AddTarget(shape.GetPath())
    for body,name in ((leaf,'GEO_fence_gate_hinge'),(moving,'GEO_fence_nail_04')):
        linked=P.FilteredPairsAPI.Apply(body).CreateFilteredPairsRel()
        for shape in stage.GetPrimAtPath(live+'gate/'+name).GetChildren():
            if shape.HasAPI(P.CollisionAPI):linked.AddTarget(shape.GetPath())
    latch=stage.GetPrimAtPath(str(leaf.GetPath())+'/Latch')
    at=center(latch)
    points=np.concatenate([vector_points(p) for p in surfaces(latch)])
    _,axes=np.linalg.eigh(np.cov(points.T));axis=axes[:,-1]
    if axis[2]<0:axis=-axis
    pin=move_meshes(stage,'/World/Mechanisms/Latch',[latch],'gate_pin','steel',.12)
    make_joint(stage,'/World/Joints/LatchSlide',leaf,pin,at,axis,(0.,.065),True,600.,3.)
    shovel=stage.GetPrimAtPath(live+'shovel')
    handle=stage.GetPrimAtPath(live+'shovel/GEO_shovel_handle')
    tip=center(handle);blade=center(stage.GetPrimAtPath(live+'shovel/GEO_shovel_blade'))
    moving=[shovel.GetChild('GEO_shovel_'+s) for s in ('handle','base_handle','base_retractable')]
    slide=move_meshes(stage,'/World/Mechanisms/ShovelHandle',moving,'telescoping_handle','steel',.18)
    P.MassAPI(shovel).CreateMassAttr(.37)
    make_joint(stage,'/World/Joints/ShovelSlide',shovel,slide,tip,tip-blade,(0.,.20),True,35.,3.)
    # Original retractable leash pays out while its handle lies on the ground in the opening.
    handle=stage.GetPrimAtPath('/World/Accessories/LeashHandle')
    dog=stage.GetPrimAtPath('/World/Characters/Dog')
    import json
    from game_world import BUILD, Z_UP
    first=json.loads((BUILD/'native-motion.jsonl').open().readline())
    ends=np.asarray(first['leash'])[[0,-1]]@Z_UP[:3,:3].T
    tether=P.DistanceJoint.Define(stage,'/World/Joints/LeashLength')
    for owner,rel,att,pos in ((handle,tether.CreateBody0Rel(),tether.CreateLocalPos0Attr(),ends[0]),
                              (dog,tether.CreateBody1Rel(),tether.CreateLocalPos1Attr(),ends[1])):
        rel.SetTargets([owner.GetPath()])
        att.Set(Gf.Vec3f(UsdGeom.XformCache(0).GetLocalToWorldTransform(owner).GetInverse().Transform(Gf.Vec3d(*pos))))
    # The shipped scene overrides the player script's 6.5 m default with 6.0 m, measured in the running
    # release (build/native-gameplay-check/leash-reference). The release treats the leash as taut from 5.25 m.
    tether.CreateMinDistanceAttr(0.);tether.CreateMaxDistanceAttr(RELEASE_LEASH_MAX_M)
    tether.GetPrim().SetCustomDataByKey('provenance',f'{RELEASE_LEASH_MAX_M} m maximum read from the running release '
                                        '(scene value; the script default is 6.5 m); native endpoint constraint')
    mark(stage.GetPrimAtPath('/World/Characters/LeashMesh'),'leash','rope','recorded_cable_with_endpoint_constraint')
    return {'fallen_logs':len(roots),'firepit_pieces':len(pieces)}
