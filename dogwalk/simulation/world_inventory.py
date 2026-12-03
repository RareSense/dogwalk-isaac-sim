"""Cross-index the independently observed Godot release, authoring graph and composed native USD."""
from collections import Counter, defaultdict
from functools import lru_cache
import csv
import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil
import numpy as np
from pxr import Gf, Sdf, Tf, Usd, UsdGeom as G, UsdPhysics as P, UsdShade
from game_world import WORLD, REVISION
from simulation.world_physics import PROFILES
from simulation.game_regions import region_kind

def norm(name):return re.sub('[^a-zA-Z0-9_]','_',name).lower()

def release_key(path,include_mesh=True):
    parts=path.split('/')
    instances=[norm(parts[i-1]) for i,seg in enumerate(parts) if seg.endswith('-IMPORT')][1:]
    if include_mesh:
        name=norm(parts[-1])
        if not instances or instances[-1]!=name:instances.append(name)
    return tuple(instances)

def source_graph(world):
    render={};instances={};placed=Counter();collision_nodes={};placements=[]
    def walk(relative,key,dest):
        placements.append((relative,key,dest))
        placed[relative]+=1;instances[key]=dest
        for i,node,_ in world.asset(relative).nodes():
            name=node.get('name','Node');child=key+(norm(name),)
            target=dest+'/'+Tf.MakeValidIdentifier(name)+'_'+str(i)
            if node.get('extras',{}).get('collision_info'):collision_nodes[key,norm(name)]=target
            ref=world.reference(node)
            if ref:walk(ref,child,target)
            if 'mesh' in node and not node.get('extras',{}).get('collision_info') and not name.startswith('HLP-'):
                render[(relative,child)]=target
    walk(WORLD,(),'/World/Environment')
    return render,instances,placed,collision_nodes,placements

def godot_bounds(row):
    if 'bounds_game' not in row:return []
    x,y,z,X,Y,Z=row['bounds_game']
    return [round(v,5) for v in (x,-Z,y,X,-z,Y)]

def as_json(x):return json.dumps(x,separators=(',',':'),ensure_ascii=False)
def dump(path,data):path.write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n')
def each(root):return Usd.PrimRange(root,Usd.TraverseInstanceProxies())
def apis(p):
    s=p.GetMetadata('apiSchemas')
    return s.GetAppliedItems() if s else []
def is_on(p):return p.HasAPI(P.CollisionAPI) and P.CollisionAPI(p).GetCollisionEnabledAttr().Get()
def acsv(path,columns):
    f=gzip.open(path,'wt',newline='');w=csv.writer(f);w.writerow(columns);return f,w

def inventory(stage,world,out,inputs,details):
    target=out/'physics';target.mkdir(exist_ok=True)
    attempts=[inputs/name/'release-nodes.jsonl' for name in ('full-run','through-credits')]+[inputs/'release-nodes.jsonl']
    available=[a for a in attempts if a.is_file()]
    # Use the completed, most inclusive path census. A title-return contributes additional menu nodes.
    original=max(available,key=lambda f:f.stat().st_size)
    rows={r['path']:r for line in original.open() if (r:=json.loads(line))}
    with original.open('rb') as source,gzip.open(target/'runtime-nodes.jsonl.gz','wb') as dest:shutil.copyfileobj(source,dest)
    render,instances,placed,collision_nodes,placements=source_graph(world)
    tags={};shapes={};groups=defaultdict(list);regions={};exact={};moved={};actors=defaultdict(dict)
    bodies={};joints={};mat_counts=Counter()
    scope=lambda path:path.rsplit('/',1)[0]
    gpath=stage.GetPrimAtPath;box=G.BBoxCache(0,['default','guide','proxy']);matcache={}
    def prop(p,key):
        a=p.GetAttribute(key);x=a.Get() if a else None
        if x is None or isinstance(x,(str,float,int,bool)): return x
        if isinstance(x,(Gf.Quatf,Gf.Quatd)):return [x.GetReal(),*x.GetImaginary()]
        return list(x)
    def material(p):
        m=UsdShade.MaterialBindingAPI(p).ComputeBoundMaterial('physics')[0]
        if not m or not m.GetPrim().HasAPI(P.MaterialAPI):raise ValueError('Missing physics material at '+str(p.GetPath()))
        key=str(m.GetPath())
        if key not in matcache:
            mat=P.MaterialAPI(m.GetPrim());matcache[key]=(m.GetPrim().GetName().removeprefix('Physics_'),float(mat.GetStaticFrictionAttr().Get()),float(mat.GetDynamicFrictionAttr().Get()),float(mat.GetRestitutionAttr().Get()))
        return matcache[key]
    for p in stage.Traverse(Usd.TraverseInstanceProxies()):
        path=str(p.GetPath());tag=p.GetCustomDataByKey('dogwalkPhysics')
        if tag:tags[path]=tag
        src=p.GetCustomDataByKey('sourcePrim')
        if src:moved[src]=path
        src=p.GetCustomDataByKey('releasePath')
        if src:exact[src]=path
        src=p.GetCustomDataByKey('releaseRegionPath')
        if src:regions[src]=path
        if '/Poses/Pose_000/' in path and p.IsA(G.Subset):
            actor=path.split('/')[3];actors[actor][norm(p.GetName().rsplit('_Surface_',1)[0])]=path
        if p.HasAPI(P.RigidBodyAPI):
            bodies[path]={'kinematic':bool(P.RigidBodyAPI(p).GetKinematicEnabledAttr().Get()),'mass_kg':prop(p,'physics:mass'),
                'mass_origin':p.GetCustomDataByKey('massProvenance') or 'Geometry and material estimate or existing authored robot model',
                'center_of_mass_local_m':prop(p,'physics:centerOfMass') if p.GetAttribute('physics:centerOfMass').HasAuthoredValueOpinion() else None,
                'principal_inertia_kg_m2':prop(p,'physics:diagonalInertia') if p.GetAttribute('physics:diagonalInertia').HasAuthoredValueOpinion() else None}
        if p.IsA(P.Joint):
            joints[path]={'type':str(p.GetTypeName()),'body0':[str(a) for a in P.Joint(p).GetBody0Rel().GetTargets()],'body1':[str(a) for a in P.Joint(p).GetBody1Rel().GetTargets()]}
            for a in p.GetAttributes():
                n=a.GetName()
                if n.startswith(('physics:','drive:')) and a.HasAuthoredValueOpinion():joints[path][n]=prop(p,n)
        if is_on(p):
            trigger='PhysxTriggerAPI' in apis(p);m=material(p)
            meta=tag
            a=p
            while not meta and a and a.GetPath()!=Sdf.Path.absoluteRootPath:
                a=a.GetParent();meta=tags.get(str(a.GetPath()))
            parent=path
            while parent and parent not in bodies:parent=scope(parent)
            shapes[path]=('overlap' if trigger else 'solid',meta['class'] if meta else p.GetName(),*m,str(p.GetTypeName()),str(P.MeshCollisionAPI(p).GetApproximationAttr().Get() or '') if p.IsA(G.Mesh) else '',parent)
            mat_counts[m]+=1
            if '/GameRegions/' not in path:
                groups[scope(path)].append(path);groups[scope(scope(path))].append(path)
    outf,wr=acsv(target/'colliders.csv.gz',['usd_shape','interaction','class','material','static_friction','sliding_friction','restitution','shape','mesh_approximation','moving_body'])
    for a,desc in shapes.items():wr.writerow([a,*desc])
    outf.close()
    role_counts=Counter();mesh_matches=Counter();covered=set();no_repr=[];game_only=Counter()
    def tree_shapes(root):return [str(o.GetPath()) for o in each(gpath(root)) if str(o.GetPath()) in shapes] if gpath(root) else []
    def layer_shapes(root,trigger=None):
        return [x for x in groups[root] if trigger is None or (shapes[x][0]=='overlap')==trigger]
    # Terrain/paint can cover several native triangles. Use actual projected mesh triangles here to identify support.
    ground=[]
    for path,desc in shapes.items():
        if desc[0]!='solid' or (not path.startswith('/World/Ground/') and '/COL_terrain_' not in path and '/COL_creek_' not in path):continue
        ob=gpath(path)
        if not ob.IsA(G.Mesh):continue
        mesh=G.Mesh(ob);points=np.asarray(mesh.GetPointsAttr().Get());idx=np.asarray(mesh.GetFaceVertexIndicesAttr().Get())
        if not len(idx) or any(i!=3 for i in mesh.GetFaceVertexCountsAttr().Get()):continue
        mat=np.asarray(G.XformCache(0).GetLocalToWorldTransform(ob)).T
        geo=(points@mat[:3,:3].T+mat[:3,3])[idx.reshape(-1,3)]
        ground.append((path,geo,geo.min(axis=(0,1)),geo.max(axis=(0,1))))
    def support(bounds):
        pt=(np.array(bounds[:3])+bounds[3:])/2
        best=[]
        for path,tri,lo,hi in ground:
            if np.any(pt[:2]<lo[:2]-.01) or np.any(pt[:2]>hi[:2]+.01):continue
            a,b,c=tri[:,0],tri[:,1],tri[:,2];u=b-a;v=c-a;dx=pt[0]-a[:,0];dy=pt[1]-a[:,1];det=u[:,0]*v[:,1]-v[:,0]*u[:,1]
            mask=np.abs(det)>1.e-9;den=np.where(mask,det,1.)
            x=(dx*v[:,1]-dy*v[:,0])/den;y=(u[:,0]*dy-u[:,1]*dx)/den
            inside=mask&(x>=-.001)&(y>=-.001)&(x+y<=1.001)
            if np.any(inside):best.append((np.min(np.abs((a[:,2]+u[:,2]*x+v[:,2]*y)[inside]-pt[2])),path))
        return [min(best)[1]] if best else []
    def real_surface(path):return moved.get(path,path)
    def part_surfaces(parent):
        return [real_surface(str(n.GetPath())) for n in gpath(parent).GetChildren() if n.IsA(G.Mesh) and n.GetName()!='Collision'] if gpath(parent) else []
    def candidate_shape(meshes,container):
        selected=[]
        for path in meshes:
            if path in shapes and shapes[path][0]=='solid':selected.append(path)
        return selected or layer_shapes(container,False)
    def positionshape(candidates,bounds):
        if not candidates:return []
        center=.5*(np.array(bounds[:3])+bounds[3:])
        def distance(path):
            b=box.ComputeWorldBound(gpath(path)).ComputeAlignedRange()
            return np.linalg.norm(np.asarray(b.GetMidpoint())-center)
        return [min(candidates,key=distance)]
    def live(name,node):
        if node=='geo_gate_lock':return '/World/Mechanisms/Latch'
        base='/World/LiveObjects/'+name
        return next((str(a.GetPath()) for a in gpath(base).GetChildren() if norm(a.GetName())==node),base)
    def materials(meshes,fallback):
        return sorted({tags[path]['material'] for path in meshes if path in tags} or {fallback})
    templates={}
    with Usd.EditContext(stage,stage.GetSessionLayer()):
        # Briefly compose the optional templates for a per-part audit, then restore their distributed state.
        story=gpath('/World/StoryProps');story.SetActive(True)
        for group in story.GetChildren():
            for part in group.GetChild('Model').GetChildren():
                if not part.GetName().startswith('GEO_'):continue
                key=(group.GetName(),norm(part.GetName().rsplit('_',1)[0]))
                templates[key]=([str(x.GetPath()) for x in part.GetChildren() if x.IsA(G.Mesh)],
                                [str(x.GetPath()) for x in each(part) if is_on(x)])
        story.SetActive(False)
    outobj,wr=acsv(target/'objects.csv.gz',['id','released_path','released_resource','game_visible_when_observed','bounds_in_isaac_m','match','semantic_classes','physical_assignment','material_profiles','usd_visual_parts','usd_contact_shapes_or_groups'])
    for path,r in rows.items():
        if r['type'] not in ('MeshInstance3D','MultiMeshInstance3D','GPUParticles3D','GPUParticlesCollisionBox3D'):continue
        src=r.get('mesh','').split('::')[0].removeprefix('res://');node=norm(path.split('/')[-1]);bounds=godot_bounds(r)
        mesh=[];contacts=[];match='';role='';classes=[];mats=[];key=(src,release_key(path))
        if path in exact:
            root=exact[path];mesh=part_surfaces(root);match='release_geometry'
            if root.startswith('/World/ReleasePlacements/'):
                role=tags[root]['role'];contacts=support(bounds) if role=='support_surface' else ['/World/ReleasePlacements/BushletTouch'];classes=[tags[root]['class']];mats=[tags[root]['material']]
            else:
                owning=scope(root);contacts=[owning+'/Collision'];role='kinematic_wildlife' if '/Wildlife/' in root else 'rigid_tether_handle';classes=[tags[owning]['class']];mats=materials(mesh,tags[owning]['material'])
        elif key in render and '/SE-world/' in path:
            orig=render[key];covered.add(key);mesh=part_surfaces(orig);match='source_mesh_exact_instance'
            if (src.endswith('PR-snowman.gltf') or src.endswith('PR-fence_gate.gltf')) and node.startswith('geo_'):
                name='snowman' if 'snowman' in src else 'gate';dest=live(name,node);mesh=part_surfaces(dest)
                contacts=candidate_shape(mesh,dest)
                if name=='gate' and not contacts:contacts=['/World/LiveObjects/gate/GEO_fence_gate/Collision']
                if not contacts:contacts=layer_shapes(scope(orig),False)
                role='gate_mechanism' if name=='gate' else 'fixed_snowman'
            else:
                ass=[tags[x] for x in mesh if x in tags];roles={v['role'] for v in ass}
                role='+'.join(sorted(roles));container=scope(orig)
                contacts=candidate_shape(mesh,orig)
                if 'rigid_part' in roles:contacts=[x for x in mesh if x in shapes]
                elif roles & {'touch_region','soft_canopy'}:
                    options=layer_shapes(container,True)
                    for o in gpath(container).GetChildren():
                        rel=o.GetRelationship('sim:representedBy')
                        if rel and o.GetName()=='PlantTouchRegion':options+=list(map(str,rel.GetTargets()))
                    if not options:
                        original_touch=gpath(container+'/PlantTouchRegion')
                        if original_touch:options+=list(map(str,original_touch.GetRelationship('sim:representedBy').GetTargets()))
                    contacts+=options
                if 'liquid_region' in roles:contacts+=[container+'/WaterVolumes']
                if roles & {'source_contact','support_surface','attached_surface','boundary'} and not contacts:
                    if 'attached_surface' in roles:contacts=layer_shapes(container,False) or layer_shapes(scope(container),False)
                    if not contacts:contacts=support(bounds) or layer_shapes(container,False)
            classes=sorted({tags[x]['class'] for x in mesh if x in tags});mats=materials(mesh,'snow')
        elif path.startswith('/root/Game/World/SE-world/') and node in ('delete','delete2'):
            dest=instances[release_key(path,False)];raw=[x for x in layer_shapes(dest,False) if '/COL_' in x];contacts=positionshape(raw,bounds) or support(bounds)
            mesh=contacts;match='importer_collision_geometry';role='source_collider_alias';classes=['terrain' if 'terrain' in src else 'wall'];mats=[shapes[c][2] for c in contacts]
        elif '/WorldEnvironment/ShadowCasters/' in path:
            root='/World/ShadowCards/'+Tf.MakeValidIdentifier(path.split('/ShadowCasters/')[1].split('/')[0]);mesh=[root];match='original_shadow_card';role='optical_guide';classes=['shadow_card']
        elif '/Items/' in path and '/emote_bubble/' not in src:
            name=src.split('/')[-2];root=live(name,node);mesh=part_surfaces(root);contacts=candidate_shape(mesh,root)
            if not contacts:contacts=layer_shapes('/World/LiveObjects/'+name,False)
            match='interactive_part';role='rigid_tool_part';classes=[name];mats=materials(mesh,'wood')
        elif '/Ending/' in path and '/emote_bubble/' not in src:
            name=src.split('/')[-2];mesh,contacts=templates[(name,node)]
            match='released_ending_prop';role='spawnable_rigid';classes=[name];mats=['food' if name=='treat' else 'plastic']
        elif src.startswith(('assets/char/pinda/','assets/char/chocomel/')):
            actor='Child' if '/pinda/' in src else 'Dog';subset=actors[actor][node];mesh=[subset];match='original_character_faces';role='attached_character_surface';classes=[node]
            contacts=list(map(str,gpath(subset).GetRelationship('sim:representedBy').GetTargets()))
            mats=[tags[subset]['material']]
        elif '/Leash/' in path and node in ('line3d','visualleashline'):
            mesh=['/World/Characters/LeashMesh'];contacts=['/World/Joints/LeashLength'];role='recorded_cable_and_endpoint_constraint';classes=['leash'];mats=['rope'];match='release_procedural'
        elif 'emote' in src or '/logo/' in src or node=='debugradius' or '/Debug' in path:
            role='game_only_ui' if 'emote' in src or '/logo/' in src else 'game_debug_display';classes=['title' if '/logo/' in src else 'emote' if 'emote' in src else 'debug'];match='nonphysical_display'
        elif any(v in path for v in ('Trail','Footstep','SnowInteraction','IceInteraction')):
            role='game_only_surface_effect';classes=['snow_or_ice_effect'];match='nonphysical_effect'
        else:raise ValueError('Unclassified release mesh '+path)
        if not role:raise ValueError('Uninterpreted physical role '+path)
        if not contacts and role not in ('game_only_ui','game_debug_display','optical_layer','optical_guide','game_only_surface_effect','under_ice_appearance'):
            no_repr.append((path,role,mesh))
        if not mesh:game_only[role]+=1
        missing=[v for v in mesh+contacts if not v.startswith('/World/StoryProps/') and not gpath(v)]
        if missing:raise ValueError(('Invalid reference',path,missing))
        role_counts[role]+=1;mesh_matches[match]+=1
        wr.writerow([hashlib.sha256(path.encode()).hexdigest()[:20],path,src,r.get('visible',''),as_json(bounds),match,as_json(classes),role,as_json(mats),as_json(mesh),as_json(list(dict.fromkeys(contacts)))])
    outobj.close()
    # Inventory every source file, including the assets never placed in this release.
    assets,rw=acsv(target/'source-library.csv.gz',['source_asset','world_graph_placements','released_mesh_references'])
    resource_counts=Counter(r.get('mesh','').split('::')[0].removeprefix('res://') for r in rows.values() if 'mesh' in r)
    for f in sorted((world.root/'assets').rglob('*.gltf')):
        rel=f.relative_to(world.root).as_posix();rw.writerow([rel,placed[rel],resource_counts[rel]])
    assets.close()
    original_reg=[json.loads(line) for line in (inputs/'release-regions.jsonl').open()]
    if {r['path'] for r in original_reg if r['owner_type']=='Area3D'}!=set(regions):raise ValueError('Missing source detection region')
    zonef,zw=acsv(target/'game-regions.csv.gz',['release_path','original_owner_type','original_shape','originally_disabled','native_shapes_or_groups','mapping','original_transform_game_Y_up'])
    source_contact_methods=Counter();missing_source=[]
    for r in original_reg:
        path=r['path'];targets=[];method=''
        if path in regions:targets=[regions[path]];method=region_kind(path)
        elif '/SE-world/' in path:
            key=release_key(path,False);container=instances.get(key,'');name=norm(path.split('/')[-1])
            candidates=[name,norm(path.split('/')[-2])]
            dest=next((collision_nodes[(key,n)] for n in candidates if (key,n) in collision_nodes),'')
            if dest:targets=layer_shapes(dest,False)
            if targets:method='original_collider'
            elif '/PR-fence_gate-IMPORT/' in path and any(x in path for x in ('CLOSED','OPEN','plank')):
                targets=['/World/Mechanisms/LoosePlank' if 'plank' in path else '/World/LiveObjects/gate/GEO_fence_gate/Collision'];method='native_gate_mechanism'
            elif container:
                actual=gpath(container);rel=actual.GetRelationship('sim:representedBy') if actual else None
                if rel:targets=list(map(str,rel.GetTargets()));method='native_movable_prop'
                if not targets:
                    targets=layer_shapes(container,False);method='same_asset_solid_parts'
                if not targets and '/PR-fireplace-IMPORT/' in path:
                    targets=[a for a in bodies if a.startswith('/World/LooseProps/') and not a.startswith('/World/LooseProps/FallenLog_')];method='individual_firepit_pieces'
                if not targets and any(v in path.lower() for v in ('pond','terrain','col-ground-')):
                    targets=['/World/Ground/snow','/World/Ground/ice'];method='native_partitioned_ground'
                if not targets:
                    targets=layer_shapes(container,True);method='native_soft_region'
        elif '/Player/' in path:
            actor='Child' if '/Pinda/' in path else 'Dog'
            targets=['/World/CharacterContacts/'+actor];method='moving_character_contacts'
        if not targets:missing_source.append(path)
        source_contact_methods[method]+=1
        zw.writerow([path,r['owner_type'],r['shape'],r['disabled'],as_json(sorted(set(targets))),method,as_json(r['m'])])
    zonef.close()
    pf,pw=acsv(target/'source-placements.csv.gz',['original_area_or_prop','source_asset','original_nested_instance','usd_placement','present_in_release'])
    for rel,parts,dest in placements:
        pw.writerow([Path(rel).stem,rel,'/'.join(parts),dest,not any(dest.startswith(a) for a in details['source_only_placements_disabled'])])
    pf.close()
    dump(target/'bodies-and-joints.json',{'active_scene_bodies':bodies,'native_joints':joints})
    counts=Counter(r['type'] for r in rows.values())
    coverage={'release':'DOGWALK 1.0.4','source_revision':REVISION,'units':{'length':'metres','mass':'kg','up':'Z'},
              'recorded_runtime_paths':len(rows),'runtime_node_types':dict(counts.most_common()),'release_render_mesh_nodes':counts['MeshInstance3D'],'additional_effect_emitters_and_helpers':sum(counts[k] for k in ('MultiMeshInstance3D','GPUParticles3D','GPUParticlesCollisionBox3D')),
              'source_world_placements_including_nested_collections':sum(placed.values()),'source_world_mesh_nodes':len(render),'exact_environment_mesh_matches':len(covered),
              'source_only_meshes':[render[k] for k in sorted(render.keys()-covered)],'release_matches':dict(mesh_matches),'assignments':dict(role_counts),'exclusively_game_display_or_effect':dict(game_only),
              'source_shape_mapping':dict(source_contact_methods),'unmapped_original_shapes':missing_source,'all_original_collision_shapes':len(original_reg),'original_overlap_areas_by_shape':len(regions),'active_solid_shapes':sum(d[0]=='solid' for d in shapes.values()),'active_overlap_shapes':sum(d[0]=='overlap' for d in shapes.values()),
              'enabled_without_resolved_physics_material':0,'active_dynamic_bodies':sum(not b['kinematic'] for b in bodies.values()),'active_kinematic_bodies':sum(b['kinematic'] for b in bodies.values()),'active_joints':len(joints),
              'objects_without_contact_assignment':len(no_repr),'unresolved_contact_rows':no_repr,
              'build_details':details,'material_profiles':{k:dict(zip(('static_friction','sliding_friction','restitution','bulk_density_kg_m3'),v)) for k,v in PROFILES.items()},
              'interpretation':['The register starts from actual released-game node paths observed from initial load through the ending and credits. Imported glTF geometry is matched using its complete nested instance path.',
              'A single object may use multiple materials and shapes. Attached painted marks share supporting geometry. Plant and creek regions report overlaps. Original game proximity zones also remain independently addressable.',
              'Mass, inertia, contact coefficients, articulated travel and contact proxies are estimates unless a source parameter is identified. Physical validation samples representative interactions. It does not calibrate every object to a real specimen.',
              'Snow and ice use rigid surfaces; vegetation has overlap envelopes; creek has detection volumes. Footprints, fluid dynamics, stem bending, independent animal AI, breakage and continuous rope wrapping are outside this physical model.',
              'Game title and emote graphics, debug guides and transient snow effects are classified separately. Ending items are spawnable templates. Recorded poses cover eight seconds; original story logic runs in the playable edition.']}
    dump(target/'coverage.json',coverage)
    if no_repr:raise ValueError(('World objects missing physical assignments',len(no_repr),no_repr[:3]))
    if missing_source:raise ValueError(('Unmapped original shapes',len(missing_source),missing_source[:6]))
    return coverage
