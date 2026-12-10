"""Mirror scenery reactions, local lighting, ending props and disturbed snow."""
import csv
import gzip
import json

import numpy as np
from pxr import Gf, Sdf, Tf, Usd, UsdGeom, UsdLux, UsdPhysics, UsdShade

from isaac_objects import Part, Z_UP, editable_root, prepare_mesh, usd_matrix, vec3_array, z_up_transform
from simulation.paper_marks import atlas_material, paper_mesh, update_paper

# The title's logo art (title_material). The release's art licence leaves its logos out, so a player that is shared
# writes them from the game it runs (run_native_gameplay: Game.export_textures) instead of carrying them.
LOGO_TEXTURES = {"logo_letters.png": "res://assets/props/logo/textures/logo_letters.png",
                 "logo_cardboard_edge.png": "res://assets/props/logo/textures/logo_cardboard_edge.png"}


def light_colour(name,rgb,colours="rtx"):
    """An RTX light colour for a release light colour (Godot's sRGB Color value).

    "rtx": the mapping made for RTX's own tone mapping: the values as they are, with the suns' saturated
    yellow mixed 70% towards a warm white (Godot tone-maps it into pale sunlight).
    "release": the release's own colour in linear light, as Godot lights it. Measured with the release's grade
    on 18 views (look-study-20261204-b): mean error 28.7 against 27.6 with "rtx", so the player keeps "rtx".
    Godot's paper shader evidently does not light like RTX's materials."""
    rgb=np.asarray(rgb,dtype=float)
    if colours=="release":
        return np.where(rgb<=.04045,rgb/12.92,((rgb+.055)/1.055)**2.4)
    if name in ("Sun","SunSoft"):
        return .30*rgb+.70*np.array([1.,.82,.83])
    return rgb


def light_shadows(light,row):
    """Godot casts a light's shadows only with shadow_enabled set, and RTX shadows every light unless told not to.
    The release's blue fill lights (EnvironmentLights, EnvironmentLights2) have none, so their light reaches into
    every shadow; the rows from native_effects.gd carry the flag as "shadow" (older traces lack it)."""
    if "shadow" in row:
        UsdLux.ShadowAPI.Apply(light.GetPrim()).CreateShadowEnableAttr(bool(row["shadow"]))


class NativeEffects:
    def __init__(self,stage,scene_folder,assets):
        self.stage=stage
        self.assets=assets
        # How release light colours become RTX colours (light_colour); look studies also try "release".
        self.light_colours="rtx"
        self.reactions={}
        self.mesh_paths={}
        with gzip.open(scene_folder/"physics/objects.csv.gz","rt",encoding="utf-8") as file:
            for record in csv.DictReader(file):
                self.mesh_paths[record["released_path"]]=json.loads(record["usd_visual_parts"])
        self.light_state={}
        self.lights={}
        self.chunks={}
        self.materials={}
        self.end_parts={}
        self.templates={}
        self.title_nodes={}
        self.title_materials={}
        self.title_skins={}
        self.emote_nodes={}
        self.emote_materials={}
        self.spray_meshes={}
        self.reset()

    def reset(self):
        for targets in self.reactions.values():
            for op,_,_ in targets:op.Set(Gf.Matrix4d(1))
        for mesh,uv in self.chunks.values():mesh.GetVisibilityAttr().Set("invisible")
        for mesh,uv in self.spray_meshes.values():mesh.GetVisibilityAttr().Set("invisible")
        self.trail_marks={}
        self.particles={}
        self.fraction={}
        self.last_tick=None
        self.random=np.random.default_rng(0)
        for part in self.end_parts.values():self.hide_ending_part(part)

    def reaction(self,key,change):
        if key not in self.reactions:
            targets=[]
            paths=set()
            for source in change["meshes"]:
                paths.update(self.mesh_paths.get(source,[]))
            for path in sorted(paths):
                prim=editable_root(self.stage,path)
                if not prim or not prim.IsA(UsdGeom.Xformable):continue
                world=np.asarray(UsdGeom.XformCache().GetLocalToWorldTransform(prim)).T.copy()
                if abs(np.linalg.det(world[:3,:3]))<1e-12:continue
                op=UsdGeom.Xformable(prim).AddTransformOp(opSuffix="gameMotion")
                targets.append((op,world,np.linalg.inv(world)))
            self.reactions[key]=targets
        delta=z_up_transform(change["m"])
        for op,base,inverse in self.reactions[key]:
            op.Set(usd_matrix(inverse @ delta @ base))

    def light(self,row):
        key=row["key"]
        if self.light_state.get(key)==row:return
        self.light_state[key]=row
        if key not in self.lights:
            if row["type"]=="DirectionalLight3D":
                light=UsdLux.DistantLight.Get(self.stage,"/World/Lighting/"+row["name"])
            else:
                path="/World/Gameplay/Lighting/"+Tf.MakeValidIdentifier(key.removeprefix("/root/Game/World/WorldEnvironment/"))
                light=UsdLux.SphereLight.Define(self.stage,path)
                light.CreateRadiusAttr(.05)
                if row["type"]=="SpotLight3D":
                    UsdLux.ShapingAPI.Apply(light.GetPrim()).CreateShapingConeAngleAttr(row["angle"])
                matrix=np.eye(4)
                matrix[:3,:]=Z_UP @ np.array(row["m"]).reshape(3,4)
                light.AddTransformOp().Set(usd_matrix(matrix))
                light.GetPrim().CreateAttribute("dogwalk:rangeM",Sdf.ValueTypeNames.Float).Set(row["range_m"])
                light.GetPrim().CreateAttribute("dogwalk:subtractive",Sdf.ValueTypeNames.Bool).Set(row["negative"])
            self.lights[key]=light
        light=self.lights[key]
        energy=row["energy"]
        light.GetPrim().CreateAttribute("dogwalk:gameEnergy",Sdf.ValueTypeNames.Float).Set(energy)
        # Godot's negative spots darken nearby paper. USD Lux has no portable
        # subtractive intensity. Keep their measured sign and range for review.
        light.CreateIntensityAttr(0 if row["negative"] else energy*650)
        light.CreateColorAttr(Gf.Vec3f(*light_colour(row["name"],row["rgb"],self.light_colours)))
        light_shadows(light,row)

    def snow_material(self,kind):
        if kind not in self.materials:
            name="snow_particles.png" if kind=="spray" else "snow_particles_"+kind+"_trail.png"
            self.materials[kind]=atlas_material(self.stage,"/World/Gameplay/SnowMaterials/"+kind,self.assets/name)
        return self.materials[kind]

    def trail(self,key,data):
        # The release recycles up to 10,000 marks per ring. Rebuild only a
        # changed group of 128 instead of copying the whole walk every frame.
        by_chunk=self.trail_marks.setdefault(key,{})
        changed=set()
        for slot,transform,seed,alpha in data["changes"]:
            number,offset=divmod(slot,128)
            by_chunk.setdefault(number,{})[offset]=(transform,seed,alpha)
            changed.add(number)
        for number,entries in list(by_chunk.items()):
            if (number+1)*128>data["visible"]:
                for offset in list(entries):
                    if number*128+offset>=data["visible"]:
                        del entries[offset]
                        changed.add(number)
        for number in sorted(changed):
            k=(key,number)
            if k not in self.chunks:
                path=f"/World/Gameplay/SnowTrails/{key}/Chunk_{number}"
                self.chunks[k]=paper_mesh(self.stage,path,self.snow_material(key.rsplit("_",1)[1]))
            update_paper(*self.chunks[k],list(by_chunk[number].values()),data["size"],3,3)

    def spray(self,key,data,tick,step):
        # Recreate the released 12 Hz paper spray from its live emitter. GPU
        # particles have independent random seeds and are not shared across APIs.
        particles=self.particles.setdefault(key,[])
        now=tick/60.
        particles[:]=[part for part in particles if now-part[0]<part[1]]
        lifetime=data["lifetime"]
        amount=self.fraction.get(key,0.)+max(0.,data["rate"])*data["amount"]*min(step,lifetime)/lifetime
        count=int(amount)
        self.fraction[key]=amount-count
        emitter=np.array(data["m"]).reshape(3,4)
        for _ in range(count):
            azimuth=self.random.uniform(0,2*np.pi)
            pitch=self.random.uniform(0,np.pi/4)
            direction=np.array([np.cos(azimuth)*np.sin(pitch),np.cos(pitch),np.sin(azimuth)*np.sin(pitch)])
            y,z=direction[1:]
            direction[1:]=[(y+z)/np.sqrt(2),(z-y)/np.sqrt(2)]
            velocity=emitter[:,:3] @ direction*self.random.uniform(1.,5.)
            particles.append((now-self.random.uniform(0,min(step,lifetime)),lifetime*self.random.uniform(.5,1.),
                              emitter[:,3].copy(),velocity,self.random.random()))
        if not particles and key not in self.spray_meshes:return
        if key not in self.spray_meshes:
            self.spray_meshes[key]=paper_mesh(self.stage,"/World/Gameplay/SnowSpray/"+key,self.snow_material("spray"))
        marks=[]
        for birth,duration,origin,velocity,seed in particles:
            age=max(0.,now-birth)
            if age>=duration:continue
            pose=np.eye(4)
            pose[:3,3]=origin+velocity*age+np.array([0,-4.9*age*age,0])
            marks.append((pose[:3,:].ravel(),seed,1.-age/duration))
        update_paper(*self.spray_meshes[key],marks,(data["size"],data["size"]),3,3)

    @staticmethod
    def hide_ending_part(part):
        part.root.GetVisibilityAttr().Set("invisible")
        for _,hull,*_ in part.surfaces:
            if hull:UsdPhysics.CollisionAPI(hull).GetCollisionEnabledAttr().Set(False)
        part.last_visibility=False

    def ending(self,data):
        if data and not self.templates:
            root=self.stage.GetPrimAtPath("/World/StoryProps")
            root.SetActive(True)
            UsdGeom.Imageable(root).CreateVisibilityAttr("invisible")
            for prim in Usd.PrimRange(root,Usd.TraverseInstanceProxies()):
                if prim.HasAPI(UsdPhysics.RigidBodyAPI):UsdPhysics.RigidBodyAPI(prim).CreateRigidBodyEnabledAttr(False)
                if prim.HasAPI(UsdPhysics.CollisionAPI):UsdPhysics.CollisionAPI(prim).CreateCollisionEnabledAttr(False)
            for group in ("pinda_camera","leash_handle","treat"):
                model=self.stage.GetPrimAtPath("/World/StoryProps/"+group+"/Model")
                self.templates[group]={p.GetName().rsplit("_",1)[0]:p for p in model.GetChildren()}
        for key,entry in data.items():
            group,name=key.split("/")
            if key not in self.end_parts:
                self.end_parts[key]=Part(self.stage,key,self.templates[group][name],entry["surfaces"],entry,
                                         root="/World/Gameplay/Ending",movable=True)
            part=self.end_parts[key]
            part.update(entry)
            x,y,z,qx,qy,qz,qw=part.pose.tolist()
            prim=part.body.GetPrim()
            prim.GetAttribute("xformOp:translate").Set(Gf.Vec3d(x,y,z))
            prim.GetAttribute("xformOp:orient").Set(Gf.Quatf(qw,qx,qy,qz))
        for key,part in self.end_parts.items():
            if key not in data and part.last_visibility:self.hide_ending_part(part)

    def title_material(self,name):
        if name in self.title_materials:return self.title_materials[name]
        path="/World/Gameplay/PaperTitle/Materials/"+name
        material=UsdShade.Material.Define(self.stage,path)
        shader=UsdShade.Shader.Define(self.stage,path+"/Surface")
        shader.CreateIdAttr("UsdPreviewSurface")
        material.CreateSurfaceOutput().ConnectToSource(shader.CreateOutput("surface",Sdf.ValueTypeNames.Token))
        color=shader.CreateInput("diffuseColor",Sdf.ValueTypeNames.Color3f)
        roughness={"strings":.783505,"logo_cardboard_inside":.957045,"logo_cardboard":.974227}[name]
        shader.CreateInput("roughness",Sdf.ValueTypeNames.Float).Set(roughness)
        if name=="strings":
            color.Set(Gf.Vec3f(.120214,.114747,.121485))
        else:
            image="logo_letters.png" if name=="logo_cardboard" else "logo_cardboard_edge.png"
            texture=UsdShade.Shader.Define(self.stage,path+"/Texture")
            texture.CreateIdAttr("UsdUVTexture")
            texture.CreateInput("file",Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath(str((self.assets/image).resolve())))
            texture.CreateInput("sourceColorSpace",Sdf.ValueTypeNames.Token).Set("sRGB")
            reader=UsdShade.Shader.Define(self.stage,path+"/UV")
            reader.CreateIdAttr("UsdPrimvarReader_float2")
            reader.CreateInput("varname",Sdf.ValueTypeNames.String).Set("st")
            texture.CreateInput("st",Sdf.ValueTypeNames.Float2).ConnectToSource(reader.CreateOutput("result",Sdf.ValueTypeNames.Float2))
            color.ConnectToSource(texture.CreateOutput("rgb",Sdf.ValueTypeNames.Float3))
        self.title_materials[name]=material
        return material

    def title(self,data):
        for key,entry in data.items():
            if key not in self.title_nodes:
                path="/World/Gameplay/PaperTitle/Letters/"+Tf.MakeValidIdentifier(key)
                root=UsdGeom.Xform.Define(self.stage,path)
                for i,surface in enumerate(entry["surfaces"]):
                    material=self.title_material(surface["material"])
                    mesh,points,normals,_=prepare_mesh(self.stage,path+f"/Surface_{i}",surface,material)
                    if "joints" in surface:
                        joints=np.asarray(surface["joints"]).reshape(len(points),-1)
                        weights=np.asarray(surface["weights"]).reshape(joints.shape)
                        self.title_skins.setdefault(key,[]).append((mesh,points,normals,joints,weights))
                    points=points @ Z_UP.T
                    mesh.CreatePointsAttr(vec3_array(points))
                    mesh.CreateNormalsAttr(vec3_array(normals @ Z_UP.T))
                    mesh.CreateExtentAttr(vec3_array([points.min(0),points.max(0)]))
                self.title_nodes[key]=(root.AddTransformOp(),root.CreateVisibilityAttr())
            transform,visibility=self.title_nodes[key]
            transform.Set(usd_matrix(z_up_transform(entry["m"])))
            visibility.Set("inherited" if entry["visible"] else "invisible")
            if "bones" in entry:
                bones=np.asarray(entry["bones"]).reshape(-1,3,4)
                for mesh,points,normals,joints,weights in self.title_skins[key]:
                    skin=np.einsum("vk,vkij->vij",weights,bones[joints])
                    pts=(np.einsum("vij,vj->vi",skin[:,:,:3],points)+skin[:,:,3]) @ Z_UP.T
                    directions=np.einsum("vij,vj->vi",skin[:,:,:3],normals) @ Z_UP.T
                    directions/=np.maximum(np.linalg.norm(directions,axis=1,keepdims=True),1e-12)
                    mesh.GetPointsAttr().Set(vec3_array(pts))
                    mesh.GetNormalsAttr().Set(vec3_array(directions))
                    mesh.GetExtentAttr().Set(vec3_array([pts.min(0),pts.max(0)]))
        for key,(_,visibility) in self.title_nodes.items():
            if key not in data and visibility.Get()!="invisible":visibility.Set("invisible")

    def emotes(self,visible):
        for key,entry in visible.items():
            image=entry["texture"]
            if image not in self.emote_materials:
                path="/World/Gameplay/CueMaterials/"+Tf.MakeValidIdentifier(image)
                material=atlas_material(self.stage,path,self.assets/"cues"/image)
                surface=UsdShade.Shader.Get(self.stage,path+"/Surface")
                surface.CreateInput("opacityThreshold",Sdf.ValueTypeNames.Float).Set(.2)
                self.emote_materials[image]=material
            if key not in self.emote_nodes:
                path="/World/Gameplay/Cues/"+Tf.MakeValidIdentifier(key)
                mesh,points,normals,_=prepare_mesh(self.stage,path,entry["surface"],None)
                points=points@Z_UP.T
                mesh.CreatePointsAttr(vec3_array(points))
                mesh.CreateNormalsAttr(vec3_array(normals@Z_UP.T))
                mesh.CreateExtentAttr(vec3_array([points.min(0),points.max(0)]))
                UsdGeom.PrimvarsAPI(mesh).CreatePrimvar("doNotCastShadows",Sdf.ValueTypeNames.Bool,"constant").Set(True)
                binding=UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim())
                self.emote_nodes[key]=(mesh.AddTransformOp(),mesh.CreateVisibilityAttr(),binding,None)
            transform,visibility,binding,previous=self.emote_nodes[key]
            transform.Set(usd_matrix(z_up_transform(entry["m"])))
            visibility.Set("inherited")
            if previous!=image:
                binding.Bind(self.emote_materials[image])
                self.emote_nodes[key]=(transform,visibility,binding,image)
        for key,(_,visibility,_,_) in self.emote_nodes.items():
            if key not in visible and visibility.Get()!="invisible":
                visibility.Set("invisible")

    def update(self,data,tick,paused):
        self.emotes(data.get("emotes",{}))
        self.title(data.get("title",{}))
        for key,entry in data.get("reactions",{}).items():self.reaction(key,entry)
        for row in data.get("lights",[]):self.light(row)
        for key,entry in data.get("trails",{}).items():self.trail(key,entry)
        if self.last_tick is None:self.last_tick=tick
        if not paused and tick//5!=self.last_tick//5:
            for key,entry in data.get("spray",{}).items():self.spray(key,entry,tick,max(0.,(tick-self.last_tick)/60.))
            self.last_tick=tick
        if paused:self.last_tick=tick
        self.ending(data.get("ending",{}))
