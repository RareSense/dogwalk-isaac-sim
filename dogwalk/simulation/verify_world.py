"""Session-only whole-world checks in Isaac's solver. Runs against an extracted USD package."""
import json,math,sys,traceback
import numpy as np
from isaacsim import SimulationApp
from pathlib import Path

# The release's maximum leash length (scene value, measured 2026-12-04; see world_objects.RELEASE_LEASH_MAX_M)
# and the solver tolerance allowed on top of it.
RELEASE_LEASH_MAX_M = 6.0
LEASH_SOLVER_TOLERANCE_M = 0.03
scene=str(Path(sys.argv.pop() if len(sys.argv)>1 else Path(__file__).with_name('DOGWALK-Simulation.usda')).resolve())
app=SimulationApp({'headless':True,'hide_ui':True,'multi_gpu':False,'sync_loads':False,'create_new_stage':False,'extra_args':['--/app/settings/persistent=false']})

def inspect():
 from pxr import Usd,UsdGeom,UsdPhysics as P,Gf,PhysxSchema,PhysicsSchemaTools as Paths
 import omni.usd,omni.timeline
 from omni.physx import get_physx_interface,get_physx_simulation_interface,get_physx_scene_query_interface
 ctx=omni.usd.get_context();ctx.disable_save_to_recent_files();ctx.open_stage(scene)
 s=ctx.get_stage();s.SetEditTarget(s.GetSessionLayer());p=s.GetPrimAtPath
 inter=get_physx_simulation_interface();query=get_physx_scene_query_interface();phys=get_physx_interface();cache=UsdGeom.XformCache(0)
 def body(path):
  d=phys.get_rigidbody_transformation(path)
  if not d['ret_val']:raise ValueError(path)
  return np.asarray(d['position']),np.asarray(d['rotation'])
 def matb(path):
  xyz,q=body(path)
  rot=Gf.Quatd(float(q[3]),Gf.Vec3d(*q[:3]))
  return xyz,rot
 def joint_pose(jpath):
  j=P.Joint(p(jpath));anchors=[];rots=[]
  for rel,loc,rot in [(j.GetBody0Rel(),j.GetLocalPos0Attr(),j.GetLocalRot0Attr()),(j.GetBody1Rel(),j.GetLocalPos1Attr(),j.GetLocalRot1Attr())]:
   t=rel.GetTargets();xyz,q=matb(str(t[0])) if t else (np.zeros(3),Gf.Quatd(1))
   offset=np.asarray(q.Transform(Gf.Vec3d(loc.Get())));anchors.append(xyz+offset)
   r=rot.Get() or Gf.Quatf(1);rots.append(q*Gf.Quatd(r))
  delta=anchors[1]-anchors[0]
  ax=np.asarray(rots[0].Transform(Gf.Vec3d.XAxis()))
  q=rots[0].GetInverse()*rots[1]
  return {'slide_m':round(float(ax@delta),4),'angle_deg':round(math.degrees(2*math.atan2(q.GetImaginary()[0],q.GetReal())),2),'distance_m':round(float(np.linalg.norm(delta)),4)}
 solids={};vegetation=[];bodies=[];static_shapes=[]
 for ob in s.Traverse(Usd.TraverseInstanceProxies()):
  path=str(ob.GetPath())
  if ob.HasAPI(P.RigidBodyAPI):bodies.append(path)
  if not ob.HasAPI(P.CollisionAPI) or not P.CollisionAPI(ob).GetCollisionEnabledAttr().Get(): continue
  tag=ob.GetCustomDataByKey('dogwalkPhysics') or {}
  if ob.GetName()=='PlantTouchRegion' and not vegetation and 'grass_' in path.lower():vegetation.append(ob)
  if 'PhysxTriggerAPI' not in ob.GetAppliedSchemas():
   owner=ob
   while owner and owner.GetPath().pathString!='/':
    if owner.HasAPI(P.RigidBodyAPI):break
    owner=owner.GetParent()
   if not owner or owner.GetPath().pathString=='/':static_shapes.append(ob)
  name=tag.get('class','')
  if name in ('birdhouse','tree_fungus','rock','sign','table','tree','wall') and len(solids.get(name,[]))<4 and ob.IsA(UsdGeom.Mesh):solids.setdefault(name,[]).append(ob)
 plant=vegetation[0]
 center=np.array(cache.GetLocalToWorldTransform(plant).ExtractTranslation())
 probe='/Inspection/TouchProbe'
 ball=UsdGeom.Sphere.Define(s,probe);ball.CreateRadiusAttr(.015);op=ball.AddTranslateOp();op.Set(Gf.Vec3d(*center))
 P.CollisionAPI.Apply(ball.GetPrim());P.RigidBodyAPI.Apply(ball.GetPrim())
 PhysxSchema.PhysxRigidBodyAPI.Apply(ball.GetPrim()).CreateDisableGravityAttr(True)
 P.RigidBodyAPI(ball).CreateVelocityAttr(Gf.Vec3f(1,0,0));P.MassAPI.Apply(ball.GetPrim()).CreateMassAttr(.01)
 events=[]
 def on_trigger(e):
  if str(Paths.intToSdfPath(e.other_body_prim_id))==probe:events.append([str(e.event_type),str(Paths.intToSdfPath(e.trigger_collider_prim_id))])
 reg=inter.subscribe_physics_trigger_report_events(on_trigger)
 # Drive the real joints through travel while both ends of the shovel are raised and free to move.
 for a in ('/World/Mechanisms/ShovelHandle','/World/LiveObjects/shovel'):
  ob=p(a);v=ob.GetAttribute('xformOp:translate');v.Set(v.Get()+Gf.Vec3d(0,0,1.))
  PhysxSchema.PhysxRigidBodyAPI.Apply(ob).CreateDisableGravityAttr(True)
 loose=[path for path in bodies if path.startswith('/World/LooseProps/')]
 dropped={}
 for name in [next(v for v in loose if 'FallenLog' in v),next(v for v in loose if 'coal_piece' in v)]:
  attr=p(name).GetAttribute('xformOp:translate');raised=attr.Get()+Gf.Vec3d(0,0,.65)
  attr.Set(raised);dropped[name]=float(raised[2])
 springs={'PlankHinge':('angular',24.5),'ShovelSlide':('linear',.18),'LatchSlide':('linear',.060)}
 for n,(typ,goal) in springs.items():
  drive=P.DriveAPI(p('/World/Joints/'+n),typ)
  drive.GetTargetPositionAttr().Set(goal)
 # Place the tether handle well outside its permitted range before startup as an independent constraint test.
 hp=p('/World/Accessories/LeashHandle');hv=hp.GetAttribute('xformOp:translate');hv.Set(hv.Get()+Gf.Vec3d(0,9.,2.))
 t=omni.timeline.get_timeline_interface();t.play();t.commit()
 def advance(sec):
  until=t.get_current_time()+sec
  for _ in range(1000):
   if t.get_current_time()>=until-1.e-7:return
   app.update()
  raise TimeoutError()
 advance(.12)
 registered=[path for path in bodies if phys.get_rigidbody_transformation(path)['ret_val']]
 start_wild={path:body(path)[0] for path in bodies if path.startswith('/World/Wildlife/')}
 def ray_hits(path,start,direction,length):
  hit=[]
  def add(h):
   hit.append(str(h.collision));return True
  query.raycast_all(tuple(start),tuple(direction),float(length),add,True)
  return path in hit
 def mesh_hit(ob):
  mesh=UsdGeom.Mesh(ob);pts=np.asarray(mesh.GetPointsAttr().Get());tri=np.asarray(mesh.GetFaceVertexIndicesAttr().Get()).reshape(-1,3)
  m=np.asarray(cache.GetLocalToWorldTransform(ob)).T;xyz=pts@m[:3,:3].T+m[:3,3];v=xyz[tri]
  cross=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0]);area=np.linalg.norm(cross,axis=1);target=str(ob.GetPath())
  for fi in np.argsort(area)[-6:][::-1]:
   if area[fi]<1.e-10:continue
   n=cross[fi]/area[fi];cp=v[fi].mean(0)
   for sign in (1,-1):
    if ray_hits(target,cp+n*.025*sign,-n*sign,.06):return True
  return False
 rays={n:[{'shape':str(ob.GetPath()),'physics_ray_hit':mesh_hit(ob)} for ob in shapes] for n,shapes in solids.items()}
 # Try an actual PhysX ray for every static solid. Source face normals also cover open and thin meshes.
 bcache=UsdGeom.BBoxCache(0,['default','proxy','guide']);unchecked=[]
 for ob in static_shapes:
  found=ob.IsA(UsdGeom.Mesh) and mesh_hit(ob)
  if not found:
   bounds=bcache.ComputeWorldBound(ob).ComputeAlignedRange();c=np.asarray(bounds.GetMidpoint())
   size=np.asarray(bounds.GetSize());path=str(ob.GetPath())
   for axis in np.eye(3):
    dist=float(axis@size+.08)
    if any(ray_hits(path,c-axis*sgn*dist,axis*sgn,2*dist) for sgn in (1,-1)):
     found=True;break
  if not found:unchecked.append(str(ob.GetPath()))
 advance(2.5)
 extended={n:joint_pose('/World/Joints/'+n) for n in springs};length=joint_pose('/World/Joints/LeashLength')['distance_m']
 for n,(typ,_) in springs.items():P.DriveAPI(p('/World/Joints/'+n),typ).GetTargetPositionAttr().Set(0.)
 advance(2.5);retracted={n:joint_pose('/World/Joints/'+n) for n in springs}
 solids_checked={k:any(a['physics_ray_hit'] for a in rows) for k,rows in rays.items()}
 owned=[event for event,other in events if other==str(plant.GetPath())]
 props=[path for path in registered if path.startswith('/World/LooseProps/')]
 summary={'rigid_bodies_authored':len(bodies),'rigid_bodies_registered':len(registered),'unregistered':sorted(set(bodies)-set(registered)),
          'loose_logs_and_firepit_bodies_registered':len(props),'plant_probe':{'initial':center.tolist(),'final':body(probe)[0].tolist(),'shape':str(plant.GetPath()),'trigger_events':owned},
          'all_static_solid_query':{'shapes':len(static_shapes),'exact_physx_hits':len(static_shapes)-len(unchecked),'unconfirmed_paths':unchecked},
          'loose_body_drop_m':{n:round(z-body(n)[0][2],4) for n,z in dropped.items()},
          'wildlife_moved_over_2cm':sum(float(np.linalg.norm(body(n)[0]-v))>.02 for n,v in start_wild.items()),
          'solid_ray_tests':rays,'articulations_extended':extended,'articulations_retracted':retracted,'leash_distance_after_overextension_m':length,
          'conditions':{'all_static_solids_hit':not unchecked,'all_bodies_registered':len(registered)==len(bodies),'all_30_loose_parts_registered':len(props)==30,'loose_log_and_charcoal_fall':all(z-body(n)[0][2]>.22 for n,z in dropped.items()),'solid_families_hit':all(solids_checked.values()) and len(solids_checked)>=6,
          'vegetation_enter_exit':any('ENTER' in x for x in owned) and any('LEAVE' in x for x in owned),
          'shovel_extends_and_retracts':extended['ShovelSlide']['slide_m']>.13 and abs(retracted['ShovelSlide']['slide_m'])<.03,
          'latch_slides':extended['LatchSlide']['slide_m']>.038 and abs(retracted['LatchSlide']['slide_m'])<.024,
          'plank_swings':abs(extended['PlankHinge']['angle_deg']-24.5)<3 and abs(retracted['PlankHinge']['angle_deg'])<4,'leash_limit':0.<length<=RELEASE_LEASH_MAX_M+LEASH_SOLVER_TOLERANCE_M}}
 inter.unsubscribe_physics_trigger_report_events(reg);t.stop();t.commit()
 return summary
try:
 result=inspect();print('DOGWALK_WORLD_TESTS '+json.dumps(result),flush=True);code=0 if all(result['conditions'].values()) else 2
except Exception:traceback.print_exc();code=1
finally:app.close(exit_code=code)
sys.exit(code)
