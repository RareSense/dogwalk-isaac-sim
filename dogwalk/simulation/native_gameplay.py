"""Apply live released gameplay to the full native DOGWALK stage's session layer."""
import json
import math
from pathlib import Path

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade, Vt

from character_stage import CharacterModels
from isaac_objects import WorldObjects, Z_UP, usd_matrix, vec3_array, z_up_transform
from simulation.creek_flow import FLOW
from simulation.leash_surface import leash_mesh
from simulation.paper_marks import atlas_material, paper_mesh, update_paper
from simulation.native_effects import NativeEffects
from simulation.live_wildlife.native_animal import NativeAnimal

GATE = "/World/Environment/SE_fence_4/SL_fence_props_7/PR_fence_gate_1"
CHARACTERS = "/World/Characters/"
CONTACT_MESHES = {
    "Dog": {"Head":"head", "Body":"under_side", "FrontLegs":"leg_front", "HindLegs":"leg_rear",
            "Tail":"tail", "Nose":"nose"},
    "Child":{"Head":"head", "Torso":"torso", "Arms":"arm", "Hands":"thumb", "Legs":"leg", "Shoes":"shoe"},
}

def set_pose(prim, transform):
    pos = prim.GetAttribute("xformOp:translate")
    rot = prim.GetAttribute("xformOp:orient")
    pos.Set(transform.ExtractTranslation())
    rot.Set(Gf.Quatf(transform.ExtractRotationQuat()))

def split_indices(points):
    axis = np.ptp(points[:, :2], axis=0).argmax()
    centroids = points[[points[:,axis].argmin(), points[:,axis].argmax()]]
    for _ in range(12):
        labels = np.linalg.norm(points[:, None] - centroids, axis=2).argmin(axis=1)
        centroids = np.array([points[labels == i].mean(0) for i in (0,1)])
    return [np.flatnonzero(labels == i) for i in (0, 1)]

class BodyParts:
    def __init__(self, stage, actor):
        self.parts = []
        name = "chocomel" if actor=="Dog" else "pinda"
        root = stage.GetPrimAtPath("/World/CharacterContacts/"+actor)
        for kind, suffix in CONTACT_MESHES[actor].items():
            path=CHARACTERS+actor+"/PaperModel/GEO_"+name+"_"+suffix+"/Surface_0"
            mesh = UsdGeom.Mesh.Get(stage,path)
            points = np.asarray(mesh.GetPointsAttr().Get())
            targets = sorted((prim for prim in root.GetChildren() if prim.GetName().startswith(kind)),key=lambda p:p.GetName())
            if not targets:
                raise ValueError(f"No live contact for {actor}/{kind}")
            groups = split_indices(points) if len(targets)==2 else [np.arange(len(points))]
            self.parts.append((mesh.GetPointsAttr(),list(zip(targets,groups))))

    def update(self, transform):
        for attr, targets in self.parts:
            local = np.asarray(attr.Get())
            verts = local @ transform[:3,:3].T + transform[:3,3]
            for prim,indices in targets:
                subset=verts[indices]
                mean=subset.mean(0)
                centered=subset-mean
                _,axes=np.linalg.eigh(centered.T @ centered)
                coords=centered@axes
                center=mean+axes@((coords.min(0)+coords.max(0))*.5)
                prim.GetAttribute("xformOp:translate").Set(Gf.Vec3d(*center))
                direction=Gf.Rotation(Gf.Vec3d.ZAxis(),Gf.Vec3d(*axes[:,-1]))
                prim.GetAttribute("xformOp:orient").Set(Gf.Quatf(direction.GetQuat()))

class LeashContacts:
    """Allow other simulated objects to touch the original moving rope."""
    def __init__(self,stage):
        self.segments=[]
        for i in range(24):
            shape=UsdGeom.Capsule.Define(stage,f"/World/Gameplay/LeashContacts/Span_{i:02}")
            shape.CreateRadiusAttr(.009)
            shape.CreateAxisAttr("Z")
            shape.CreateVisibilityAttr("invisible")
            prim=shape.GetPrim()
            prim.SetCustomDataByKey("dogwalkObject","leash")
            UsdPhysics.RigidBodyAPI.Apply(prim).CreateKinematicEnabledAttr(True)
            contact=UsdPhysics.CollisionAPI.Apply(prim).CreateCollisionEnabledAttr(False)
            self.segments.append((shape.AddTranslateOp(),shape.AddOrientOp(),shape.CreateHeightAttr(),contact))

    def update(self,points):
        line=np.asarray(points).reshape(-1,3) @ Z_UP.T
        distances=np.concatenate(([0.],np.cumsum(np.linalg.norm(np.diff(line,axis=0),axis=1)))) if len(line)>1 else [0.]
        if distances[-1]<1e-5:
            for _,_,_,enabled in self.segments:enabled.Set(False)
            return
        t=np.linspace(0,distances[-1],len(self.segments)+1)
        centers=np.column_stack([np.interp(t,distances,x) for x in line.T])
        for a,b,(position,rotation,height,enabled) in zip(centers,centers[1:],self.segments):
            length=np.linalg.norm(b-a)
            enabled.Set(bool(length>1e-5))
            if length<=1e-5:continue
            position.Set(Gf.Vec3d(*((a+b)*.5)))
            rotation.Set(Gf.Quatf(Gf.Rotation(Gf.Vec3d.ZAxis(),Gf.Vec3d(*((b-a)/length))).GetQuat()))
            height.Set(float(length))


class GroundMarks:
    def __init__(self,stage,assets):
        self.meshes={}
        for actor,character in (("Dog","chocomel"),("Child","pinda")):
            path="/World/Gameplay/Footprints/"+actor
            material=atlas_material(stage,path+"Material",assets/("footsteps_"+character+".png"))
            mesh,uv=paper_mesh(stage,path,material)
            # These are translucent imprints on the snow. A shadow from the
            # support quad creates a solid tile that the source never draws.
            UsdGeom.PrimvarsAPI(mesh).CreatePrimvar("doNotCastShadows",Sdf.ValueTypeNames.Bool,"constant").Set(True)
            self.meshes[actor]=(mesh,uv,3 if actor=="Dog" else 2)
        self.ice=UsdGeom.BasisCurves.Define(stage,"/World/Gameplay/IceLines")
        self.ice.CreateTypeAttr("linear")
        self.ice.CreateWidthsAttr([.02])
        self.ice.SetWidthsInterpolation("constant")
        self.ice.CreateDisplayColorAttr([(.82,.91,.98)])

    def update(self,data):
        for actor,(mesh,uv,columns) in self.meshes.items():
            marks=data.get(actor,{}).get("marks",[])
            update_paper(mesh,uv,marks,data.get(actor,{}).get("size",(0,0)),columns,6//columns)
        lines=[np.array(line) @ Z_UP.T for line in data.get("ice",[]) if len(line)>=2]
        self.ice.GetVisibilityAttr().Set("inherited" if lines else "invisible")
        if lines:
            points=np.concatenate(lines)
            self.ice.CreatePointsAttr(vec3_array(points))
            self.ice.CreateCurveVertexCountsAttr([len(l) for l in lines])
            self.ice.CreateExtentAttr(vec3_array([points.min(0),points.max(0)]))

class NativeGameplay:
    def __init__(self,stage,scene_folder,assets,first):
        self.stage=stage
        self.assets=Path(assets)
        self.scene_folder=Path(scene_folder)
        stage.SetEditTarget(stage.GetSessionLayer())
        # The offline scene stays intact. The two sets of dynamic bodies must
        # never contact or appear on top of one another during a player session.
        # In gameplay the stock rope solver drives both ends. PhysX rejects
        # the base robotics joint when both the handle and dog are kinematic.
        for path in ("LiveObjects","Mechanisms","GateHinge","Joints/PlankHinge","Joints/LatchSlide","Joints/ShovelSlide","Joints/LeashLength"):
            stage.GetPrimAtPath("/World/"+path).SetActive(False)
        # Park the base scene's rover. Its sensor remains available for an
        # independent view without showing the extra vehicle in the story.
        rover=stage.GetPrimAtPath("/World/Rover")
        UsdGeom.Imageable(rover).GetVisibilityAttr().Set("invisible")
        for prim in Usd.PrimRange(rover):
            if prim.IsA(UsdPhysics.Joint):UsdPhysics.Joint(prim).CreateJointEnabledAttr(False)
            if prim.HasAPI(UsdPhysics.RigidBodyAPI):UsdPhysics.RigidBodyAPI(prim).CreateRigidBodyEnabledAttr(False)
            if prim.HasAPI(UsdPhysics.CollisionAPI):UsdPhysics.CollisionAPI(prim).CreateCollisionEnabledAttr(False)
        for name in ("COL_collision_primitive_CLOSED_1","COL_collision_primitive_OPEN_2"):
            stage.GetPrimAtPath(GATE+"/"+name).SetActive(True)
        for actor in ("Dog","Child"):
            stage.GetPrimAtPath(CHARACTERS+actor+"/Poses").SetActive(False)
        stage.GetPrimAtPath(CHARACTERS+"Leash").SetActive(True)
        characters=json.loads((self.assets/"DOGWALK-characters.json").read_text())["parts"]
        self.models=CharacterModels(stage,characters,author=True,model_group="PaperModel")
        self.models.leash.GetVisibilityAttr().Set("invisible")
        materials=stage.GetPrimAtPath(CHARACTERS+"Materials")
        for prim in Usd.PrimRange(materials):
            attr=prim.GetAttribute("inputs:file")
            if attr and attr.Get():
                path=self.scene_folder/"characters"/Path(attr.Get().path).name
                if not path.is_file():raise FileNotFoundError(path)
                attr.Set(Sdf.AssetPath(str(path.resolve())))
        self.leash=leash_mesh(stage)
        self.leash_contacts=LeashContacts(stage)
        self.actor_roots={a:stage.GetPrimAtPath(CHARACTERS+a) for a in ("Dog","Child")}
        self.props=WorldObjects(stage,self.assets/"DOGWALK-interactions.json",first["world"],root="/World/Gameplay")
        self.prop_bodies=self.props.physics_parts()
        self.marks=GroundMarks(stage,self.assets)
        self.effects=NativeEffects(stage,self.scene_folder,self.assets)
        self.creek_offset = stage.GetAttributeAtPath(FLOW + ".inputs:translation")
        self.previous_creek_v = None
        self.camera=UsdGeom.Camera.Get(stage,"/World/SceneCamera")
        self.camera_transform=self.camera.GetOrderedXformOps()[0]
        self.wildlife={key:NativeAnimal(stage,key) for key in first["wildlife"]}
        self.handle=NativeAnimal(stage,"LeashHandle","/World/Accessories/LeashHandle")
        UsdPhysics.RigidBodyAPI(self.handle.root).CreateKinematicEnabledAttr(True)
        self.body_parts={}
        self.epoch=None
        self.update(first)
        self.body_parts={key:BodyParts(stage,key) for key in self.actor_roots}
        for actor,fit in self.body_parts.items():
            fit.update(z_up_transform(first["actors"][actor]["m"]))

    def update(self,frame):
        if not frame: return
        if self.epoch!=frame["epoch"]:
            self.models.states.clear()
            self.effects.reset()
            self.epoch=frame["epoch"]
        camera=frame["camera"]
        matrix=np.eye(4)
        matrix[:3,:]=Z_UP @ np.asarray(camera["m"]).reshape(3,4)
        with Sdf.ChangeBlock():
            # The source material clock also accounts for menu pauses, variable
            # frame times and restarting a game in the same process.
            creek_v = frame.get("creek_v")
            if self.creek_offset and creek_v is not None and creek_v != self.previous_creek_v:
                self.creek_offset.Set(Gf.Vec2f(0., -creek_v))
                self.previous_creek_v = creek_v
            self.camera_transform.Set(usd_matrix(matrix))
            vertical=self.camera.GetVerticalApertureAttr().Get()
            horizontal=vertical*camera.get("aspect",16/9)
            self.camera.GetHorizontalApertureAttr().Set(horizontal)
            aperture=horizontal if camera.get("keep_width") else vertical
            self.camera.GetFocalLengthAttr().Set(float(aperture/(2*math.tan(math.radians(camera["fov"])/2))))
            self.camera.GetClippingRangeAttr().Set(Gf.Vec2f(camera["near"],camera["far"]))
            self.models.update(frame["characters"],actor_frames=frame["actors"])
            self.leash(frame["characters"]["leash"],Usd.TimeCode.Default())
            self.leash_contacts.update(frame["characters"]["leash"])
            for actor,root in self.actor_roots.items():
                transform=z_up_transform(frame["actors"][actor]["m"])
                set_pose(root,usd_matrix(transform))
                if actor in self.body_parts:
                    self.body_parts[actor].update(transform)
            self.props.update(frame["world"])
            for part in self.prop_bodies.values():
                x,y,z,qx,qy,qz,qw=part.pose.tolist()
                prim=part.body.GetPrim()
                prim.GetAttribute("xformOp:translate").Set(Gf.Vec3d(x,y,z))
                prim.GetAttribute("xformOp:orient").Set(Gf.Quatf(qw,qx,qy,qz))
            for key,pose in frame["wildlife"].items():
                self.wildlife[key].update(pose)
            self.handle.update(frame["handle"])
            self.marks.update(frame["marks"])
        self.effects.update(frame.get("effects",{}),frame["tick"],frame["paused"])

