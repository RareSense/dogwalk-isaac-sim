"""Reconcile original release meshes and empty placements with the published authoring revision."""
import json
from pathlib import Path
import numpy as np
from pxr import Gf, Sdf, Tf, Usd, UsdGeom, UsdPhysics as P, UsdShade
from export_world import T
from game_world import Z_UP, WORLD
from isaac_objects import prepare_mesh, usd_matrix, vec3_array, editable_root
from simulation.ambient_actors import affine
from simulation.world_physics import mark,bind,binding

def reconcile(stage,exporter,inputs):
    data=json.loads((inputs/'release-recovered.json').read_text())
    vegetation=[]
    for no,(path,row) in enumerate(sorted(data.items())):
        trail='tennisball_trail' in path
        semantic='snow_track' if trail else 'understorey'
        kind='snow' if trail else 'vegetation'
        root=UsdGeom.Xform.Define(stage,'/World/ReleasePlacements/'+Tf.MakeValidIdentifier(path.split('/')[-1])+str(no))
        root.GetPrim().SetCustomDataByKey('releasePath',path)
        mark(root.GetPrim(),semantic,kind,'support_surface' if trail else 'touch_region')
        for i,s in enumerate(row['surfaces']):
            # The material bitmap comes from the original released mesh's shader.
            texpath=exporter.world.root/s['texture'].removeprefix('res://')
            if texpath.is_file():
                texfile=exporter.texture(texpath).replace('../textures/','./textures/')
            else:
                from shutil import copyfile
                recovered=inputs/texpath.name
                copyfile(recovered,exporter.textures/texpath.name)
                texfile='./textures/'+texpath.name
            at=str(root.GetPath())+'/Look'
            mat=UsdShade.Material.Define(stage,at);shader=UsdShade.Shader.Define(stage,at+'/Shader');shader.CreateIdAttr('UsdPreviewSurface')
            tex=UsdShade.Shader.Define(stage,at+'/Texture');tex.CreateIdAttr('UsdUVTexture');tex.CreateInput('file',T.Asset).Set(Sdf.AssetPath(texfile))
            uv=UsdShade.Shader.Define(stage,at+'/UV');uv.CreateIdAttr('UsdPrimvarReader_float2');uv.CreateInput('varname',T.Token).Set('st')
            tex.CreateInput('st',T.Float2).ConnectToSource(uv.CreateOutput('result',T.Float2))
            shader.CreateInput('diffuseColor',T.Color3f).ConnectToSource(tex.CreateOutput('rgb',T.Float3))
            shader.CreateInput('opacity',T.Float).ConnectToSource(tex.CreateOutput('a',T.Float));shader.CreateInput('opacityThreshold',T.Float).Set(.3)
            mat.CreateSurfaceOutput().ConnectToSource(shader.CreateOutput('surface',T.Token))
            mesh,pts,normals,_=prepare_mesh(stage,root.GetPath().AppendChild('Surface_'+str(i)),s,mat)
            matrix=Z_UP@affine(row['transform']);world=pts@matrix[:3,:3].T+matrix[:3,3];n=normals@np.linalg.pinv(matrix[:3,:3]);n/=np.maximum(1e-12,np.linalg.norm(n,axis=1,keepdims=True))
            mesh.CreatePointsAttr(vec3_array(world));mesh.CreateNormalsAttr(vec3_array(n));mesh.CreateExtentAttr(vec3_array([world.min(0),world.max(0)]))
            mark(mesh.GetPrim(),semantic,kind,'support_surface' if trail else 'touch_region');bind(mesh.GetPrim(),binding(stage,'/World',kind))
            if not trail: vegetation.append(world)
    if vegetation:
        vs=np.concatenate(vegetation);lo,hi=vs.min(0),vs.max(0)
        sh=UsdGeom.Cube.Define(stage,'/World/ReleasePlacements/BushletTouch')
        sh.CreateSizeAttr(1);sh.AddTranslateOp().Set(Gf.Vec3d(*((lo+hi)*.5)));sh.AddScaleOp().Set(Gf.Vec3f(*np.maximum(.025,hi-lo)))
        sh.CreateVisibilityAttr('invisible');P.CollisionAPI.Apply(sh.GetPrim());sh.GetPrim().AddAppliedSchema('PhysxTriggerAPI')
        mark(sh.GetPrim(),'understorey','vegetation','overlap_trigger');bind(sh.GetPrim(),binding(stage,'/World','vegetation'))
    dormant=[];reflected=[]
    for p in stage.Traverse(Usd.TraverseInstanceProxies()):
        if p.GetName().startswith('LI_bush_small_003_003_') and '/SL_clearing_bushes_' in str(p.GetPath()):dormant.append(str(p.GetPath()))
        if p.IsA(UsdGeom.Cube) and 'PhysxTriggerAPI' in p.GetMetadata('apiSchemas').GetAppliedItems():
            matrix=np.asarray(UsdGeom.XformCache(0).GetLocalToWorldTransform(p)).T
            if np.linalg.det(matrix[:3,:3])<0:reflected.append((str(p.GetPath()),matrix,p.GetCustomDataByKey('dogwalkPhysics')))
    for path in dormant:
        obj=editable_root(stage,path);obj.SetCustomDataByKey('releaseStatus','Absent from the released game placement');obj.SetActive(False)
    for i,(path,m,tag) in enumerate(reflected):
        original=editable_root(stage,path);P.CollisionAPI(original).CreateCollisionEnabledAttr(False)
        clone=UsdGeom.Cube.Define(stage,'/World/ReleasePlacements/MirroredTouch'+str(i))
        clone.CreateSizeAttr(1);m[:3,0]*=-1;clone.AddTransformOp().Set(usd_matrix(m))
        clone.CreateVisibilityAttr('invisible');P.CollisionAPI.Apply(clone.GetPrim());clone.GetPrim().AddAppliedSchema('PhysxTriggerAPI')
        mark(clone.GetPrim(),tag['class'],tag['material'],'overlap_trigger');bind(clone.GetPrim(),binding(stage,'/World',tag['material']))
        original.CreateRelationship('sim:representedBy').SetTargets([clone.GetPath()])
        original.SetActive(False)
    # Keep authored but empty positions inspectable. These identifiers have no geometry in the release either.
    empty=[]
    def walk(relative,place):
        for _,n,m in exporter.world.asset(relative).nodes():
            aid=n.get('extras',{}).get('instance_asset_id')
            if not aid:continue
            target=exporter.world.reference(n)
            if target: walk(target,place@m)
            else:
                loc=UsdGeom.Xform.Define(stage,'/World/EmptyGamePlacements/Marker_'+str(len(empty)))
                loc.AddTransformOp().Set(usd_matrix(place@m));loc.GetPrim().SetCustomDataByKey('sourceAssetId',aid)
                loc.GetPrim().SetCustomDataByKey('sourceNode',n['name']);empty.append(n['name'])
    walk(WORLD,Z_UP@exporter.world.placement('SE-world','.'))
    return {'supplemental_release_meshes':len(data),'source_only_placements_disabled':dormant,'corrected_mirrored_triggers':len(reflected),'empty_release_markers':empty}
