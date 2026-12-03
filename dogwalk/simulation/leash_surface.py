import numpy as np
from pxr import Gf, Sdf, UsdGeom, UsdShade
from isaac_objects import Z_UP, vec3_array


def leash_mesh(stage):
    # Use a fixed topology so RTX can update the leash when its source line
    # gains or loses points as the dog runs. Radius is half the original width.
    mesh = UsdGeom.Mesh.Define(stage, "/World/Characters/LeashMesh")
    mesh.CreateSubdivisionSchemeAttr("none")
    # VisualLeashLine multiplies its coral vertex colour by a constant pink
    # gradient and the released ribbon is three centimetres wide.
    color=Gf.Vec3f(1.,.341333*.61,.24*.55)
    mesh.CreateDisplayColorAttr([color])
    material=UsdShade.Material.Define(stage,"/World/Gameplay/LeashPaper")
    surface=UsdShade.Shader.Define(stage,"/World/Gameplay/LeashPaper/Surface")
    surface.CreateIdAttr("UsdPreviewSurface")
    surface.CreateInput("diffuseColor",Sdf.ValueTypeNames.Color3f).Set(color)
    surface.CreateInput("roughness",Sdf.ValueTypeNames.Float).Set(1.)
    material.CreateSurfaceOutput().ConnectToSource(surface.CreateOutput("surface",Sdf.ValueTypeNames.Token))
    UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(material)
    rings, sides = 64, 6
    quads = [(r*sides+j, r*sides+(j+1)%sides, (r+1)*sides+(j+1)%sides, (r+1)*sides+j)
             for r in range(rings-1) for j in range(sides)]
    mesh.CreateFaceVertexCountsAttr([4]*len(quads))
    mesh.CreateFaceVertexIndicesAttr(np.array(quads).ravel().tolist())
    mesh.CreateDoubleSidedAttr(True)
    mesh.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    phase = np.arange(sides)*2*np.pi/sides

    def sample(points, time):
        line = np.asarray(points, dtype=float).reshape(-1,3) @ Z_UP.T
        if len(line) < 2:
            mesh.GetVisibilityAttr().Set("invisible",time)
            return
        distance = np.r_[0.,np.cumsum(np.linalg.norm(np.diff(line,axis=0),axis=1))]
        if distance[-1] < 1.e-6:
            mesh.GetVisibilityAttr().Set("invisible",time)
            return
        mesh.GetVisibilityAttr().Set("inherited",time)
        samples = np.linspace(0.,distance[-1],rings)
        centre = np.column_stack([np.interp(samples,distance,col) for col in line.T])
        tangent = np.gradient(centre,axis=0)
        tangent /= np.maximum(1.e-12,np.linalg.norm(tangent,axis=1,keepdims=True))
        ref = np.where((np.abs(tangent[:,2])>.92)[:,None],(1.,0.,0.),(0.,0.,1.))
        u = np.cross(tangent,ref)
        u /= np.maximum(1.e-12,np.linalg.norm(u,axis=1,keepdims=True))
        v = np.cross(tangent,u)
        radial = u[:,None,:]*np.cos(phase)[None,:,None]+v[:,None,:]*np.sin(phase)[None,:,None]
        verts = (centre[:,None,:]+.015*radial).reshape(-1,3)
        mesh.GetPointsAttr().Set(vec3_array(verts),time)
        mesh.CreateNormalsAttr().Set(vec3_array(radial.reshape(-1,3)),time)
        mesh.GetExtentAttr().Set(vec3_array([verts.min(0),verts.max(0)]),time)
    return sample
