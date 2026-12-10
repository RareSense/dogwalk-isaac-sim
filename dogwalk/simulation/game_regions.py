"""Reproduce the released game's sensory areas, including those omitted by a collider-only export."""
import json
import math
import numpy as np
from pxr import Gf, Usd, UsdGeom, UsdPhysics as P
from game_world import Z_UP
from isaac_objects import usd_matrix, vec3_array
from simulation.ambient_actors import affine
from simulation.world_physics import mark, binding, bind

def region_kind(path):
    if '/WorldEnvironment/' in path: return 'light_zone'
    if '/MagnetZones/' in path: return 'camera_zone'
    if '/MusicZones/' in path: return 'music_zone'
    if '/Items/' in path: return 'pickup_zone'
    if '/Player/' in path: return 'character_interest'
    if '/BushArea/' in path: return 'bush_zone'
    if 'Spot/' in path: return 'gate_interaction'
    if 'snow_patch' in path: return 'snow_patch'
    if 'ice_detection' in path: return 'ice_zone'
    if 'boulder' in path: return 'rock_proximity'
    return 'game_proximity'

def convex(stage,path,xyz,faces):
    center=(xyz.min(0)+xyz.max(0))*.5
    mesh=UsdGeom.Mesh.Define(stage,path);mesh.AddTranslateOp().Set(Gf.Vec3d(*center))
    xyz=xyz-center
    mesh.CreatePointsAttr(vec3_array(xyz));mesh.CreateExtentAttr(vec3_array([xyz.min(0),xyz.max(0)]))
    mesh.CreateFaceVertexCountsAttr([len(f) for f in faces]);mesh.CreateFaceVertexIndicesAttr([v for f in faces for v in f])
    mesh.CreateSubdivisionSchemeAttr('none');P.MeshCollisionAPI.Apply(mesh.GetPrim()).CreateApproximationAttr('convexHull')
    return mesh

def author_regions(stage,inputs,out):
    # Keep this independent layer inspectable without adding thousands of specifications to the entry file.
    rows=[json.loads(line) for line in (inputs/'release-regions.jsonl').open()]
    regions=Usd.Stage.CreateNew(str(out/'DOGWALK-game-regions.usdc'))
    root=UsdGeom.Xform.Define(regions,'/World');regions.SetDefaultPrim(root.GetPrim())
    UsdGeom.SetStageUpAxis(regions,'Z');UsdGeom.SetStageMetersPerUnit(regions,1.)
    lookup=stage.GetPrimAtPath
    material=binding(regions,'/World','boundary')
    faces_box=[[0,1,3,2],[4,6,7,5],[0,4,5,1],[2,3,7,6],[1,5,7,3],[0,2,6,4]]
    cube=np.array([[x,y,z] for x in (-.5,.5) for y in (-.5,.5) for z in (-.5,.5)])
    # 32 sides, 64 vertices: PhysX's default convex hull limit. Its rim lies at most 1.4 cm inside a 3 m
    # cylinder (16 sides: 5.8 cm, which map-03-contacts-7 saw as release-only light-area cells).
    sides=32
    rings=np.array([[math.cos(2*math.pi*i/sides),y,math.sin(2*math.pi*i/sides)] for y in (-.5,.5) for i in range(sides)])
    caps=[list(range(sides)),list(reversed(range(sides,sides*2)))]
    cyl=caps+[[i,sides+i,sides+(i+1)%sides,(i+1)%sides] for i in range(sides)]
    prism=[[0,1,2],[5,4,3],[0,3,4,1],[1,4,5,2],[2,5,3,0]]
    groups=shapes=0
    for r in rows:
        if r['owner_type']!='Area3D':continue
        p=r['path'];kind=region_kind(p);parent='/World/GameRegions/'+kind
        mat=Z_UP@affine(r['m'])
        if kind=='pickup_zone' or kind=='character_interest':
            if kind=='pickup_zone': base='/World/LiveObjects/'+p.split('/Items/PR-')[1].split('/')[0]
            else: base='/World/Characters/Child'
            parent=base+'/GameRegions'
            pose=np.asarray(UsdGeom.XformCache(0).GetLocalToWorldTransform(lookup(base))).T
            mat=np.linalg.inv(pose)@mat
        anchor=UsdGeom.Xform.Define(regions,parent+'/Region_'+str(groups))
        anchor.GetPrim().SetCustomDataByKey('releaseRegionPath',p)
        anchor.GetPrim().SetCustomDataByKey('sourceShape',r['shape'])
        mark(anchor.GetPrim(),kind,'boundary','game_overlap_region')
        anchor.CreateVisibilityAttr('invisible')
        path=str(anchor.GetPath());lines=[]
        def transform(points):return points@mat[:3,:3].T+mat[:3,3]
        if r['shape']=='BoxShape3D':
            lines=[convex(regions,path+'/Shape',transform(cube*r['size']),faces_box)]
        elif r['shape']=='CylinderShape3D':
            lines=[convex(regions,path+'/Shape',transform(rings*[r['radius'],r['height'],r['radius']]),cyl)]
        elif r['shape']=='SphereShape3D':
            sphere=UsdGeom.Sphere.Define(regions,path+'/Shape')
            sphere.CreateRadiusAttr(r['radius']);sphere.AddTransformOp().Set(usd_matrix(mat));lines=[sphere]
        elif r['shape']=='ConcavePolygonShape3D':
            # PhysX cannot use a triangle mesh as a trigger, and PhysX shapes collide from both sides, while Godot's
            # concave shapes collide from their front faces only (Face3 plane: normal (v0-v2) x (v0-v1)). Each
            # triangle becomes a 3 cm slab on its front side only, so a body inside a closed shell (the clearing's
            # snow mounds, whose fronts face out) does not touch it, as in the release (map-03-contacts-7: 2,941
            # cells). A body whose centre is just inside but which pokes out still touches the slab; Godot's does not.
            triangles=transform(np.array(r['points'])).reshape(-1,3,3)
            for i,tri in enumerate(triangles):
                front=np.cross(tri[0]-tri[2],tri[0]-tri[1]);length=np.linalg.norm(front)
                if length<1.e-8:continue
                lines.append(convex(regions,path+'/Face_'+str(i),np.vstack([tri,tri+.03*front/length]),prism))
        else:raise ValueError(r['shape'])
        for geom in lines:
            pr=geom.GetPrim();P.CollisionAPI.Apply(pr).CreateCollisionEnabledAttr(not r['disabled'])
            pr.AddAppliedSchema('PhysxTriggerAPI');bind(pr,material)
        groups+=1;shapes+=len(lines)
    regions.GetRootLayer().Save()
    stage.GetRootLayer().subLayerPaths.insert(0,'./DOGWALK-game-regions.usdc')
    return {'original_game_overlap_regions':groups,'game_overlap_shapes_in_usd':shapes}
