"""Compare the installed ice mark and release-matched material profiles on actual RTX."""
import argparse
import json
import math
import sys
import traceback
from pathlib import Path
import numpy as np


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate",type=Path)
    parser.add_argument("fixture",type=Path)
    parser.add_argument("--installed",action="store_true")
    args=parser.parse_args()
    root=args.candidate.resolve();out=args.fixture.resolve()
    ref=json.loads((out/"line-material.json").read_text()); pose=json.loads((out/"line-pose.json").read_text())
    sys.path.insert(0,str(root));sys.argv=sys.argv[:1]
    import robots
    from isaacsim import SimulationApp
    app=SimulationApp({"headless":True,"multi_gpu":False,"sync_loads":True,"create_new_stage":False,"extra_args":["--/app/settings/persistent=false"]})
    success=False
    try:
        import omni.usd,omni.replicator.core as rep,omni.timeline
        from PIL import Image
        from pxr import Gf,Sdf,UsdGeom,UsdShade,Vt
        from isaac_objects import Z_UP,usd_matrix
        from simulation.native_gameplay import GroundMarks
        ctx=omni.usd.get_context(); ctx.disable_save_to_recent_files()
        folder=root/"DOGWALK-Simulation"; assert ctx.open_stage(str(folder/"pond-preview/DOGWALK-World.usda"))
        stage=ctx.get_stage(); stage.SetEditTarget(stage.GetSessionLayer())
        marks=GroundMarks(stage,root/"data")
        marks.update(pose["marks"])
        for path in ("/World/Characters","/World/Rover","/World/Accessories/LeashHandle"):
            prim=stage.GetPrimAtPath(path)
            if prim:UsdGeom.Imageable(prim).MakeInvisible()
        cam=UsdGeom.Camera.Define(stage,"/World/Cameras/IceSurfaceStudy"); matrix=np.eye(4)
        matrix[:3]=Z_UP@np.array(ref["camera"]["m"]).reshape(3,4)
        cam.AddTransformOp().Set(usd_matrix(matrix))
        cam.CreateHorizontalApertureAttr(36.);cam.CreateVerticalApertureAttr(20.25)
        cam.CreateFocalLengthAttr(20.25/(2*math.tan(math.radians(ref["camera"]["fov_y"])/2)))
        cam.CreateClippingRangeAttr(Gf.Vec2f(.05,150.))
        timeline=omni.timeline.get_timeline_interface()
        timeline.play();timeline.commit()
        for _ in range(100):app.update()
        timeline.pause();timeline.commit()
        product=rep.create.render_product(str(cam.GetPath()),(640,360))
        rgb=rep.AnnotatorRegistry.get_annotator("rgb");rgb.attach(product)
        depth=rep.AnnotatorRegistry.get_annotator("distance_to_image_plane");depth.attach(product)
        observed_depth={}
        def shot(name):
            for i in range(80):
                rep.orchestrator.step(rt_subframes=4,delta_time=0.,pause_timeline=False)
                if i<10:continue
                pixels=np.asarray(rgb.get_data())
                dist=np.asarray(depth.get_data()).squeeze()
                if pixels.shape[:2]==(360,640) and dist.shape==(360,640):break
            else:raise RuntimeError("No native camera pixels for "+name)
            valid=np.isfinite(dist)&(dist>.05)&(dist<150)
            assert valid.mean()>.25,name
            observed_depth[name]=float(np.median(dist[valid]))
            Image.fromarray(pixels[:,:,:3].copy()).save(out/(name+".png"))
            print("ICE_IMAGE",name,observed_depth[name],flush=True)
        ice=marks.ice
        shot("native");shot("native-repeat")
        ice.GetVisibilityAttr().Set("invisible")
        shot("without");shot("without-repeat")
        if args.installed:
            rover_ref=json.loads((out/"rover-camera.json").read_text())
            if robots.on_stage(stage) is not robots.ROVER:
                raise RuntimeError("This check reproduces the in-game rover camera: build the stage with rover_world.py --robot rover")
            base=stage.GetPrimAtPath("/World/Rover/Base")
            base.GetAttribute("xformOp:translate").Set(Gf.Vec3d(*rover_ref["base_zup"]))
            base.GetAttribute("xformOp:orient").Set(Gf.Quatf(Gf.Rotation(Gf.Vec3d.ZAxis(),90.).GetQuat()))
            rover_cam=UsdGeom.Camera.Get(stage,"/World/Rover/Base/FrontCamera")
            actual=np.array(UsdGeom.XformCache().GetLocalToWorldTransform(rover_cam.GetPrim())).T
            reference=np.eye(4)
            reference[:3]=Z_UP@np.array(rover_ref["camera"]["m"]).reshape(3,4)
            assert np.abs(actual-reference).max()<.00001
            rgb.detach(product);depth.detach(product)
            robot_product=rep.create.render_product(str(rover_cam.GetPath()),(640,360))
            rgb=rep.AnnotatorRegistry.get_annotator("rgb");rgb.attach(robot_product)
            depth=rep.AnnotatorRegistry.get_annotator("distance_to_image_plane");depth.attach(robot_product)
            shot("rover-without");shot("rover-without-repeat")
            ice.GetVisibilityAttr().Set("inherited")
            shot("rover");shot("rover-repeat")
            samples=[q for line in ref["lines"] for q in line["points"]]
            rgba=np.column_stack((np.asarray(marks.ice_colors.Get()),np.asarray(marks.ice_alpha.Get())))
            width_error=float(np.max(np.abs(np.asarray(marks.ice_widths.Get())-[q["width_m"] for q in samples])))
            colour_error=float(np.max(np.abs(rgba-[q["colour"] for q in samples])))
            assert width_error<1.e-7 and colour_error<1.e-6
            result={"candidate":json.loads((root/"candidate.json").read_text())["build_id"],"points":len(samples),
                    "width_error_m":width_error,"rgba_error":colour_error,"camera_depth_m":observed_depth,
                    "secondary_camera":str(rover_cam.GetPath()),"camera_matrix_max_error":float(np.abs(actual-reference).max()),
                    "method":"Installed GroundMarks. Frozen geometry from an ordinary recorded walk. The actual rover front sensor remains at its authored mount on the repositioned base."}
            (out/"installed-probe.json").write_text(json.dumps(result,indent=2)+"\n")
            success=True
            return
        # Material reads per-vertex opacity and color for both rendering tests.
        path="/World/IceProfileStudy/Material"
        mat=UsdShade.Material.Define(stage,path)
        surface=UsdShade.Shader.Define(stage,path+"/Surface");surface.CreateIdAttr("UsdPreviewSurface")
        surface.CreateInput("roughness",Sdf.ValueTypeNames.Float).Set(1.)
        surface.CreateInput("metallic",Sdf.ValueTypeNames.Float).Set(0.)
        for key,name,kind,tp in (("displayColor","diffuseColor","float3",Sdf.ValueTypeNames.Float3),("displayOpacity","opacity","float",Sdf.ValueTypeNames.Float)):
            read=UsdShade.Shader.Define(stage,path+"/"+key)
            read.CreateIdAttr("UsdPrimvarReader_"+kind);read.CreateInput("varname",Sdf.ValueTypeNames.Token).Set(key)
            read.CreateOutput("result",tp)
            surface.CreateInput(name,Sdf.ValueTypeNames.Color3f if kind=="float3" else tp).ConnectToSource(read.ConnectableAPI(),"result")
        mat.CreateSurfaceOutput().ConnectToSource(surface.ConnectableAPI(),"surface")
        ribbons=ref["lines"];centers=[];width=[];colors=[];alphas=[];groups=[];vertices=[];mesh_colors=[];mesh_alpha=[];faces=[]
        for ribbon in ribbons:
            samples=ribbon["points"];start=len(vertices);groups.append(len(samples))
            for i,row in enumerate(samples):
                center=Z_UP@np.array(row["point"]); tangent=Z_UP@np.array(row["shader_tangent"])
                sideways=np.cross(center-matrix[:3,3],tangent);sideways/=max(np.linalg.norm(sideways),1e-9)
                half=sideways*row["width_m"]*.5; c=row["colour"]
                centers.append(center);width.append(row["width_m"]);colors.append(c[:3]);alphas.append(c[3])
                vertices.extend((center-half,center,center+half));mesh_colors.extend([c[:3]]*3);mesh_alpha.extend([c[3]]*3)
                if i:
                    k=start+(i-1)*3;faces.extend([k,k+3,k+1,k+1,k+3,k+4,k+1,k+4,k+2,k+2,k+4,k+5])
        vecs=lambda v:Vt.Vec3fArray.FromNumpy(np.ascontiguousarray(v,dtype=np.float32))
        def appearance(prim,c,a):
            prim.CreateDisplayColorPrimvar(UsdGeom.Tokens.vertex).Set(vecs(c))
            prim.CreateDisplayOpacityPrimvar(UsdGeom.Tokens.vertex).Set(Vt.FloatArray(a))
            UsdShade.MaterialBindingAPI.Apply(prim.GetPrim()).Bind(mat)
            UsdGeom.PrimvarsAPI(prim.GetPrim()).CreatePrimvar("doNotCastShadows",Sdf.ValueTypeNames.Bool,"constant").Set(True)
        curves=UsdGeom.BasisCurves.Define(stage,"/World/IceProfileStudy/Curves")
        curves.CreateTypeAttr("linear");curves.CreateCurveVertexCountsAttr(groups);curves.CreatePointsAttr(vecs(centers))
        curves.CreateWidthsAttr(Vt.FloatArray(width));curves.SetWidthsInterpolation(UsdGeom.Tokens.vertex)
        appearance(curves,colors,alphas)
        shot("profile-curves");shot("profile-curves-repeat")
        curves.GetVisibilityAttr().Set("invisible")
        mesh=UsdGeom.Mesh.Define(stage,"/World/IceProfileStudy/Ribbon")
        mesh.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none);mesh.CreateDoubleSidedAttr(True)
        mesh.CreatePointsAttr(vecs(vertices));mesh.CreateFaceVertexIndicesAttr(faces);mesh.CreateFaceVertexCountsAttr([3]*(len(faces)//3))
        mesh.CreateNormalsAttr(vecs([[0,0,1]]*len(vertices)));mesh.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
        appearance(mesh,mesh_colors,mesh_alpha)
        shot("profile-ribbon");shot("profile-ribbon-repeat")
        # Save the editable native diagnostic separately from the installed world.
        isolated=Sdf.Layer.CreateNew(str(out/"ice-ribbon.usda"))
        Sdf.CreatePrimInLayer(isolated,Sdf.Path("/World"))
        Sdf.CopySpec(stage.GetSessionLayer(),Sdf.Path("/World/IceProfileStudy"),isolated,Sdf.Path("/World/IceProfileStudy"))
        isolated.defaultPrim="World"; isolated.Save()
        report={"candidate":json.loads((root/"candidate.json").read_text())["build_id"],"tick":ref["tick"],
                "release_points":sum(groups),"native_ribbon_vertices":len(vertices),"triangle_count":len(faces)//3,
                "images":["native","without","profile-curves","profile-ribbon"],"release_widths_m":[max(width),min(width)],"release_alphas":[max(alphas),min(alphas)],"median_depth_m":observed_depth}
        (out/"native-profile.json").write_text(json.dumps(report,indent=2)+"\n")
        success=True
    except Exception:
        traceback.print_exc()
        sys.stderr.flush()
    finally:app.close(exit_code=0 if success else 2)


if __name__=="__main__":main()
