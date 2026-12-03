"""Add the released level's source-first physics coverage to its native USD stage."""
from pathlib import Path
import re
import shutil
import numpy as np
from pxr import Gf,Sdf,Tf,Usd,UsdGeom,UsdPhysics as P,UsdShade,UsdUtils
from game_world import BUILD,Z_UP
from export_world import set_matrix
from simulation.ambient_actors import actor_layer
from simulation.world_physics import author_asset,mark,bind,binding,mesh_contact
from simulation.world_objects import author_objects
from simulation.actor_contacts import authored_contacts
from simulation.release_differences import reconcile
from simulation.game_regions import author_regions

def optional_objects(stage,exporter):
    scope=UsdGeom.Xform.Define(stage,'/World/StoryProps')
    for name,mass,kind in [('pinda_camera',.31,'plastic'),('treat',.006,'food'),('leash_handle',.24,'plastic'),('ear_muffs',.13,'fabric')]:
        path=f'assets/props/{name}/PR-{name}.gltf'
        root=UsdGeom.Xform.Define(stage,'/World/StoryProps/'+name)
        root.AddTranslateOp().Set(Gf.Vec3d(-1.,-.55,.4))
        group=UsdGeom.Xform.Define(stage,root.GetPath().AppendChild('Model'))
        set_matrix(group,Z_UP);group.GetPrim().GetReferences().AddReference('./assets/'+exporter.asset(path))
        mark(root.GetPrim(),name,kind,'spawnable_story_prop')
        parts=[p for p in group.GetPrim().GetChildren() if p.GetName().startswith('GEO_')]
        owners=parts if name=='treat' else [root.GetPrim()]
        for owner in owners:
            P.RigidBodyAPI.Apply(owner);P.MassAPI.Apply(owner).CreateMassAttr(mass)
            owner.SetCustomDataByKey('massProvenance','Estimated per physical item in kg')
            for mesh in Usd.PrimRange(owner):
                if mesh.IsA(UsdGeom.Mesh):
                    mesh_contact(mesh,'convexHull');mark(mesh,name,kind,'spawnable_story_part')
                    bind(mesh,binding(stage,'/World',kind))
    scope.GetPrim().SetActive(False)

def shadow_cards(stage,exporter):
    parent=UsdGeom.Xform.Define(stage,'/World/ShadowCards')
    parent.CreatePurposeAttr('guide')
    for block in exporter.world.level.split('[node ')[1:]:
        header=block.split(']',1)[0]
        if 'parent="WorldEnvironment/ShadowCasters"' not in header: continue
        name=re.search(r'name="([^"]+)"',header)[1]
        ref=re.search(r'instance=ExtResource\("([^"]+)"\)',header)[1]
        src=re.search(r'path="res://([^"]+)" id="'+re.escape(ref)+'"',exporter.world.level)[1]
        obj=UsdGeom.Xform.Define(stage,parent.GetPath().AppendChild(Tf.MakeValidIdentifier(name)))
        set_matrix(obj,Z_UP@exporter.world.placement(name,'WorldEnvironment/ShadowCasters'))
        obj.GetPrim().GetReferences().AddReference('./assets/'+exporter.asset(str(Path(src).with_suffix('.gltf'))))
        mark(obj.GetPrim(),'shadow_card','vegetation','optical_layer')

def enrich(stage,exporter,inputs):
    out=exporter.output
    # Reuse already exported layers, including their authentic UV, albedo, cutout and normal maps.
    for f in sorted((out/'assets').glob('*.usdc')):
        a=Usd.Stage.Open(str(f));p=a.GetDefaultPrim().GetCustomDataByKey('gameSource')
        exporter.written[p]=f.name
    ambient=actor_layer(out,inputs,exporter)
    root=stage.GetRootLayer()
    root.subLayerPaths.insert(0,'./DOGWALK-wildlife.usdc')
    optional_objects(stage,exporter);shadow_cards(stage,exporter)
    for relative,filename in sorted(exporter.written.items()):
        a=Usd.Stage.Open(str(out/'assets'/filename));author_asset(a,exporter.world.asset(relative),relative)
    # Refresh any referenced layers that were not already held by this stage.
    for name,kind in [('Child','fabric'),('Dog','animal')]:
        p=stage.GetPrimAtPath('/World/Characters/'+name+'/Collision')
        mark(p,name.lower(),kind,'kinematic_character_proxy');bind(p,binding(stage,'/World',kind))
    for name in ('snow','ice'):
        p=stage.GetPrimAtPath('/World/Ground/'+name)
        mark(p,name,name,'support_surface');bind(p,binding(stage,'/World',name))
    base=stage.GetPrimAtPath('/World/Rover/Base/Chassis')
    mark(base,'rover_chassis','steel','robot_link');bind(base,binding(stage,'/World','steel'))
    for n in ('FrontLeft','FrontRight','RearLeft','RearRight'):
        tire=stage.GetPrimAtPath('/World/Rover/'+n+'/Tire')
        mark(tire,'wheel','rubber','robot_link');bind(tire,binding(stage,'/World','rubber'))
    details=author_objects(stage,exporter.world)
    details['fitted_character_contacts']=authored_contacts(stage)
    details.update(reconcile(stage,exporter,inputs))
    details.update(author_regions(stage,inputs,out))
    for path,semantic,kind in [('/World/LiveObjects/tennis_ball/Collision','tennis_ball','felt'),
             ('/World/LiveObjects/gate/GEO_fence_gate/Collision','gate','wood')]:
        p=stage.GetPrimAtPath(path);mark(p,semantic,kind,'body_proxy');bind(p,binding(stage,'/World',kind))
    root.Save()
    return {'characters_and_accessories':ambient,**details}
