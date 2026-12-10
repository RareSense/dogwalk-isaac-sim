"""Physical interpretation of the original level's geometry. All coefficients are estimates."""
from pathlib import Path
import numpy as np
from pxr import Gf, Sdf, Tf, UsdGeom, UsdPhysics as P, UsdSemantics, UsdShade

# Static friction, sliding friction, restitution, and a representative bulk density in kg/m³.
PROFILES = {
    'wood': (.60,.45,.10,600), 'charred_wood': (.66,.50,.08,320), 'charcoal': (.65,.48,.06,350),
    'stone': (.75,.60,.05,2650), 'soil': (.72,.55,.03,1550), 'steel': (.48,.32,.10,7800),
    'plastic': (.52,.40,.12,1000), 'rubber': (1.,1.,0.,1100), 'felt': (.65,.50,.60,240),
    'fabric': (.60,.45,.05,280), 'paper': (.50,.38,.02,650), 'vegetation': (.48,.32,.02,520),
    'hay': (.55,.40,.02,110), 'fungus': (.55,.40,.03,680), 'animal': (.48,.33,.05,1010),
    'snow': (.65,.65,0.,380), 'ice': (.10,.10,0.,917), 'water': (0.,0.,0.,1000),
    'food': (.55,.40,.10,650), 'rope': (.55,.42,.04,1100), 'boundary': (.50,.50,0.,0),
}
INTERACTIVE={'branch','traffic_cone','tennis_ball','shovel','snowman','fence_gate'}
FAMILY={
    'bird_houses':('birdhouse','wood'),'boulders':('rock','stone'),'bushes':('bush','vegetation'),
    'fence_parts':('fence','wood'),'pine_tree_alpha':('shadow_card','vegetation'),'roots':('root','wood'),
    'shrubs_and_grass':('understorey','vegetation'),'signs':('sign','wood'),'stone_plateaus':('rock','stone'),
    'stone_walls':('wall','stone'),'tree_shrooms':('tree_fungus','fungus'),'trees':('tree','wood'),
    'bug_hotel':('insect_house','wood'),'camping_table':('table','wood'),'creek_bridge':('bridge','wood'),
    'fence_gate':('gate','wood'),'shed':('shed','wood'),'sign_board':('sign','wood'),
    'willow_tree':('willow','wood'),'snow_piles':('snow_pile','snow'),'fireplace':('fireplace','charred_wood'),
    'snowman':('snowman','snow'),'tennis_ball':('tennis_ball','felt'),'shovel':('shovel','steel'),
    'branch':('branch','wood'),'traffic_cone':('traffic_cone','plastic'),'birds':('bird','animal'),
    'fish':('fish','animal'),'leash_handle':('leash_handle','plastic'),'pinda_camera':('camera_prop','plastic'),
    'treat':('dog_treat','food'),'ear_muffs':('ear_muffs','fabric')
}
def properties(relative,node='',appearance=''):
    path=Path(relative)
    family=path.parts[2]
    name=node.lower()
    shader=appearance.lower().removeprefix('dummy-')
    stem=path.stem.lower()
    if path.parts[1]=='sets':
        if family not in {'clearing','fence','hub','world'}: raise ValueError(relative)
        if 'creek' in stem:
            if 'water_surface' in shader: return 'water_surface','water','liquid_region'
            if 'snow_edge' in name or shader=='creek_edge': return 'snow_bank','snow','support_surface'
            return 'streambed','stone','source_contact'
        if 'pond' in stem:
            if 'underwater' in name: return 'under_ice_appearance','water','optical_layer'
            if name=='geo-pond_snow_blend_02':return 'pond_snow','snow','mesh_contact'
            if 'snow' in name: return 'pond_snow','snow','support_surface'
            return 'pond_ice','ice','support_surface'
        if 'utility' in stem or 'col-bounds' in name: return 'level_boundary','boundary','boundary'
        if 'boulder' in stem: return 'rock','stone','mesh_contact'
        if 'bush' in stem: return 'bush','vegetation','soft_canopy'
        if 'path' in stem or 'patch' in name: return 'surface_mark','snow','support_surface'
        return 'terrain','snow','source_contact'
    semantic, material=FAMILY[family]
    role='mesh_contact'
    if family=='bushes': role='soft_canopy'
    if family=='shrubs_and_grass': return (shader or 'understorey'),'vegetation','touch_region'
    if family=='pine_tree_alpha': return 'shadow_card','vegetation','optical_layer'
    if family=='trees':
        if shader=='pine_tree': return 'canopy','vegetation','soft_canopy'
        if 'foliage' in stem or 'cut_patch' in stem or 'cut_tip' in stem: return 'canopy','vegetation','soft_canopy'
        if 'knothole' in stem or 'fade' in shader: return 'bark_detail','wood','attached_surface'
        if 'log_' in stem: semantic='fallen_log'
        elif 'stump' in stem: semantic='stump'
        elif 'branch' in stem: semantic='attached_branch'
    if family=='willow_tree' and 'leaves' in name: return 'willow_foliage','vegetation','soft_canopy'
    if family=='shed' and 'hay' in name: return 'hay','hay','touch_region'
    if family=='fireplace':
        if 'ground' in name or 'texture' in name: return 'ash_mark','soil','support_surface'
        return ('charcoal','charcoal','loose') if 'coal_piece' in name else ('burnt_log','charred_wood','loose')
    if family in ('birds','fish','leash_handle'): role='moving_body'
    if family in ('pinda_camera','treat','ear_muffs'): role='optional_body'
    if family in INTERACTIVE: role='interactive_body'
    if 'pebble' in name: material='stone'
    elif 'branch' in shader or 'stick_arm' in name: material='wood'
    elif any(tag in shader for tag in ('metal','nail','gate_pin','shovel_blade')) or any(tag in name for tag in ('hook','nail','gate_lock','hinge')): material='steel'
    elif 'shovel_handle' in shader: material='wood'
    elif 'plastic' in shader: material='plastic'
    elif 'snow' in shader and family not in ('branch','snowman'): material='snow'
    elif 'tape' in shader or 'board-map' in shader: material='paper'
    if family=='trees' and 'snow' in shader: semantic='stump_snow'
    if family in ('sign_board','fence_parts','trees') and ('tape' in shader or 'map' in shader): role='attached_surface'
    return semantic,material,role

def mark(prim,semantic,material,role):
    if material not in PROFILES: raise ValueError(material)
    prim.SetCustomDataByKey('dogwalkPhysics',{'class':semantic,'material':material,'role':role})
    UsdSemantics.LabelsAPI.Apply(prim,'class').CreateLabelsAttr([semantic])


def author_south_bank_rock(stage):
    """Retain the released solid volumes at the rock beside the south creek approach."""
    slabs = '/World/Environment/SE_clearing_6/SL_clearing_stone_slabs_10'
    rock = slabs + '/LI_stone_plateau_001_007_40'
    for path in (slabs, rock):
        stage.GetPrimAtPath(path).SetInstanceable(False)
    solids = ('COL_collision_primitive_1/Shape', 'COL_collision_primitive_001_2/Shape',
              'COL_collision_primitive_002_3/Shape')
    skins = ('GEO_stone_plateau_001_0/Mesh_0', 'GEO_stone_plateau_snow_001_4/Mesh_0')
    for relative in solids + skins:
        prim = stage.GetPrimAtPath(rock + '/' + relative)
        if not prim or not prim.HasAPI(P.CollisionAPI):
            raise ValueError('Missing south-bank rock collision shape: ' + relative)
        solid = relative in solids
        P.CollisionAPI(prim).CreateCollisionEnabledAttr(solid)
        prim.SetCustomDataByKey('dogwalkPhysics:role', 'source_contact' if solid else 'attached_surface')

def binding(stage,root,kind):
    path=root+'/SimMaterials/'+kind
    material=UsdShade.Material.Get(stage,path)
    if not material:
        material=UsdShade.Material.Define(stage,path)
        phys=P.MaterialAPI.Apply(material.GetPrim())
        sf,df,re,density=PROFILES[kind]
        phys.CreateStaticFrictionAttr(sf);phys.CreateDynamicFrictionAttr(df);phys.CreateRestitutionAttr(re)
        if density: phys.CreateDensityAttr(density)
        material.GetPrim().SetCustomDataByKey('provenance','Estimated effective '+kind+' properties for this game-scale environment')
        if kind in ('rubber','snow','ice'):
            material.GetPrim().AddAppliedSchema('PhysxMaterialAPI')
            material.GetPrim().CreateAttribute('physxMaterial:frictionCombineMode',Sdf.ValueTypeNames.Token,custom=False).Set('min')
    return material

def bind(prim,mat):
    UsdShade.MaterialBindingAPI.Apply(prim).Bind(mat,materialPurpose='physics')

def mesh_contact(prim,kind='none'):
    mesh=UsdGeom.Mesh(prim)
    points=np.asarray(mesh.GetPointsAttr().Get())
    if len(points)<3 or np.linalg.matrix_rank(points-points[0],tol=1e-7)<2: return False
    P.CollisionAPI.Apply(prim).CreateCollisionEnabledAttr(True)
    P.MeshCollisionAPI.Apply(prim).CreateApproximationAttr(kind)
    return True

def add_region(stage,path,points,kind,semantic):
    if not len(points): return None
    lo,hi=points.min(0),points.max(0)
    cube=UsdGeom.Cube.Define(stage,path)
    cube.CreateSizeAttr(1.);cube.AddTranslateOp().Set(Gf.Vec3d(*(.5*(lo+hi))))
    cube.AddScaleOp().Set(Gf.Vec3f(*np.maximum(hi-lo,.025).astype(float)))
    cube.CreateVisibilityAttr('invisible')
    prim=cube.GetPrim()
    P.CollisionAPI.Apply(prim);prim.AddAppliedSchema('PhysxTriggerAPI')
    mark(prim,semantic,kind,'overlap_trigger');bind(prim,binding(stage,'/Asset',kind))
    return prim

def author_asset(stage,asset,relative):
    """Work on definitions only. A change then reaches every placed instance of this asset."""
    root=stage.GetDefaultPrim()
    family=Path(relative).parts[2]
    base=properties(relative)
    mark(root,*base)
    sensors=[]
    for i,node,local in asset.nodes():
        name=node.get('name','Node')
        npath='/Asset/'+Tf.MakeValidIdentifier(name)+'_'+str(i)
        parent=stage.GetPrimAtPath(npath)
        if not parent or parent.IsInstance(): continue
        info=node.get('extras',{}).get('collision_info')
        for prim in parent.GetChildren():
            if info and prim.HasAPI(P.CollisionAPI):
                semantic,kind,role=properties(relative,name)
                if family in ('boulders','stone_plateaus','fireplace'):
                    # Replace broad obstacles with the actual rock skins or independently movable firewood.
                    P.CollisionAPI(prim).CreateCollisionEnabledAttr(False);role='replaced_proxy'
                if family=='bushes':
                    prim.AddAppliedSchema('PhysxTriggerAPI');role='overlap_trigger'
                if family=='trees' and 'LI-log_' in relative:
                    P.CollisionAPI(prim).CreateCollisionEnabledAttr(False);role='replaced_proxy'
                if family=='fence_gate' and 'plank' in name.lower():
                    P.CollisionAPI(prim).CreateCollisionEnabledAttr(False);role='replaced_proxy'
                if family=='fence_parts' and Path(relative).stem.startswith('LI-fence_plank'):
                    # The coarse box fills the air above the board and blocks the adjoining lifting plank.
                    # The wood and snow surfaces on the same asset supply its solid collision shape.
                    P.CollisionAPI(prim).CreateCollisionEnabledAttr(False);role='replaced_proxy'
                if role=='boundary' and 'creek' not in relative: kind='boundary'
                mark(prim,semantic,kind,role);bind(prim,binding(stage,'/Asset',kind))
                continue
            if not prim.IsA(UsdGeom.Mesh) or 'mesh' not in node: continue
            j=int(prim.GetName().rsplit('_',1)[1])
            part=asset.data['meshes'][node['mesh']]['primitives'][j]
            appearance=asset.data['materials'][part['material']]['name'] if 'material' in part else ''
            semantic,kind,role=properties(relative,name,appearance)
            if role=='mesh_contact':
                if not mesh_contact(prim): role='attached_surface'
            elif role in ('touch_region','soft_canopy','liquid_region'):
                pts=np.asarray(UsdGeom.Mesh(prim).GetPointsAttr().Get())
                pts=pts @ local[:3,:3].T+local[:3,3]
                if role=='liquid_region':
                    # Convex trigger prisms follow the banks. A single box around a winding creek would include dry land.
                    faces=np.asarray(UsdGeom.Mesh(prim).GetFaceVertexIndicesAttr().Get()).reshape(-1,3)
                    for index,face in enumerate(faces):
                        tri=pts[face]
                        if np.linalg.norm(np.cross(tri[1]-tri[0],tri[2]-tri[0]))<1.e-7: continue
                        vs=np.vstack([tri,tri-[0,.35,0]])
                        sh=UsdGeom.Mesh.Define(stage,'/Asset/WaterVolumes/'+parent.GetName()+'_'+str(index))
                        sh.CreatePointsAttr([Gf.Vec3f(*a) for a in vs]);sh.CreateFaceVertexCountsAttr([3,3,4,4,4])
                        sh.CreateFaceVertexIndicesAttr([0,1,2,3,5,4,0,3,4,1,1,4,5,2,2,5,3,0]);sh.CreateSubdivisionSchemeAttr('none')
                        sh.CreateExtentAttr([Gf.Vec3f(*vs.min(0)),Gf.Vec3f(*vs.max(0))]);sh.CreateVisibilityAttr('invisible')
                        mesh_contact(sh.GetPrim(),'convexHull');sh.GetPrim().AddAppliedSchema('PhysxTriggerAPI')
                        mark(sh.GetPrim(),'creek_water','water','overlap_trigger');bind(sh.GetPrim(),binding(stage,'/Asset','water'))
                elif family!='bushes' or (family=='bushes' and not any(n.get('extras',{}).get('collision_info') for _,n,_ in asset.nodes())):
                    sensors.append((pts,semantic,kind))
            mark(prim,semantic,kind,role);bind(prim,binding(stage,'/Asset',kind))
    if sensors:
        points=np.concatenate([s[0] for s in sensors])
        add_region(stage,'/Asset/PlantTouchRegion',points,sensors[0][2],sensors[0][1])
    stage.GetRootLayer().Save()
