"""Encode the released stop-motion poses as native USD meshes sharing their topology."""
from collections import defaultdict
import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade, Vt


def shared_topology(stage, path, meshes):
    template = UsdGeom.Mesh.Define(stage,path)
    template.GetPrim().SetSpecifier(Sdf.SpecifierClass)
    counts, indices, uv = [], [], []
    vertex_offset = 0
    for mesh in meshes:
        face_counts = list(mesh.GetFaceVertexCountsAttr().Get())
        start = len(counts)
        counts.extend(face_counts)
        indices.extend(np.asarray(mesh.GetFaceVertexIndicesAttr().Get())+vertex_offset)
        coordinates = UsdGeom.PrimvarsAPI(mesh).GetPrimvar("st").ComputeFlattened()
        uv.extend(coordinates)
        vertex_offset += len(coordinates)
        name = mesh.GetPrim().GetParent().GetName()+"_"+mesh.GetPrim().GetName()
        UsdGeom.Subset.CreateGeomSubset(template, name, "face", list(range(start,len(counts))), "sourcePart", "partition")
    template.CreateFaceVertexCountsAttr(counts)
    template.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(np.array(indices,dtype=np.int32)))
    template.CreateSubdivisionSchemeAttr("none")
    template.CreateDoubleSidedAttr(True)
    template.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    UsdGeom.PrimvarsAPI(template).CreatePrimvar("st",Sdf.ValueTypeNames.TexCoord2fArray,"vertex").Set(Vt.Vec2fArray(uv))
    return template.GetPath()


def select_pose(pose, index, times):
    # An inactive paper pose fits inside the character. A scale change also
    # updates in RTX/Fabric during physics playback, including on scrub/reset.
    scale = pose.AddScaleOp()
    on, off = Gf.Vec3f(1.), Gf.Vec3f(1.e-7)
    initial = off if index else on
    scale.Set(initial)
    scale.Set(initial,times[0])
    if index:
        scale.Set(off,times[index]-.001)
        scale.Set(on,times[index])
    if index+1 < len(times):
        end = times[index+1]
        scale.Set(on,end-.001)
        scale.Set(off,end)


def write_pose_animation(stage, times):
    # Each camera sees actual textured 3D geometry. All parts of a character
    # change pose in one transform update, independently of the PhysX body.
    stage.CreateClassPrim("/CharacterGeometry")
    for actor in ("Child","Dog"):
        actor_path = "/World/Characters/"+actor
        raw = stage.GetPrimAtPath(actor_path+"/PaperModel")
        materials = defaultdict(list)
        for prim in Usd.PrimRange(raw):
            if prim.IsA(UsdGeom.Mesh):
                mat = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()[0]
                materials[str(mat.GetPath())].append(UsdGeom.Mesh(prim))
        topology = {mat: shared_topology(stage,"/CharacterGeometry/"+actor+"/"+mat.rsplit("/",1)[-1],meshes)
                    for mat,meshes in materials.items()}
        for index,t in enumerate(times):
            pose = UsdGeom.Xform.Define(stage,actor_path+f"/Poses/Pose_{index:03}")
            select_pose(pose,index,times)
            for mat,meshes in materials.items():
                label = mat.rsplit("/",1)[-1]
                group = UsdGeom.Mesh.Define(stage,pose.GetPath().AppendChild(label))
                group.GetPrim().GetInherits().AddInherit(topology[mat])
                positions, directions = [], []
                for mesh in meshes:
                    pts = np.asarray(mesh.GetPointsAttr().Get(t),dtype=np.float32)
                    normals = np.asarray(mesh.GetNormalsAttr().Get(t),dtype=np.float32)
                    if mesh.ComputeVisibility(t)==UsdGeom.Tokens.invisible:
                        pts = np.zeros_like(pts)
                    positions.append(pts)
                    directions.append(normals)
                vertices = np.concatenate(positions)
                group.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(vertices))
                group.CreateNormalsAttr(Vt.Vec3fArray.FromNumpy(np.concatenate(directions)))
                group.CreateExtentAttr(Vt.Vec3fArray.FromNumpy(np.array([vertices.min(0),vertices.max(0)])))
                UsdShade.MaterialBindingAPI.Apply(group.GetPrim()).Bind(UsdShade.Material.Get(stage,mat))
        stage.RemovePrim(raw.GetPath())
