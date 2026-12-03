"""Place the released paper sprite atlases in the simulation's world coordinates."""
import numpy as np
from pxr import Sdf, UsdGeom, UsdShade, Vt

from isaac_objects import Z_UP, vec3_array


def atlas_material(stage, path, atlas):
    if not atlas.is_file():
        raise FileNotFoundError(atlas)
    material=UsdShade.Material.Define(stage,path)
    shader=UsdShade.Shader.Define(stage,path+"/Surface")
    shader.CreateIdAttr("UsdPreviewSurface")
    material.CreateSurfaceOutput().ConnectToSource(shader.CreateOutput("surface",Sdf.ValueTypeNames.Token))
    texture=UsdShade.Shader.Define(stage,path+"/Atlas")
    texture.CreateIdAttr("UsdUVTexture")
    texture.CreateInput("file",Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath(str(atlas.resolve())))
    texture.CreateInput("sourceColorSpace",Sdf.ValueTypeNames.Token).Set("sRGB")
    for axis in ("wrapS","wrapT"):texture.CreateInput(axis,Sdf.ValueTypeNames.Token).Set("clamp")
    reader=UsdShade.Shader.Define(stage,path+"/UV")
    reader.CreateIdAttr("UsdPrimvarReader_float2")
    reader.CreateInput("varname",Sdf.ValueTypeNames.String).Set("st")
    texture.CreateInput("st",Sdf.ValueTypeNames.Float2).ConnectToSource(reader.CreateOutput("result",Sdf.ValueTypeNames.Float2))
    shader.CreateInput("diffuseColor",Sdf.ValueTypeNames.Color3f).ConnectToSource(texture.CreateOutput("rgb",Sdf.ValueTypeNames.Float3))
    shader.CreateInput("opacity",Sdf.ValueTypeNames.Float).ConnectToSource(texture.CreateOutput("a",Sdf.ValueTypeNames.Float))
    shader.CreateInput("ior",Sdf.ValueTypeNames.Float).Set(1.)
    shader.CreateInput("roughness",Sdf.ValueTypeNames.Float).Set(.85)
    return material


def paper_mesh(stage,path,material):
    mesh=UsdGeom.Mesh.Define(stage,path)
    mesh.CreateSubdivisionSchemeAttr("none")
    mesh.CreateDoubleSidedAttr(True)
    UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(material)
    pvs=UsdGeom.PrimvarsAPI(mesh)
    uv=pvs.CreatePrimvar("st",Sdf.ValueTypeNames.TexCoord2fArray,"vertex")
    return mesh,uv


def update_paper(mesh,uv,marks,size,columns,rows):
    count=len(marks)
    mesh.GetVisibilityAttr().Set("inherited" if count else "invisible")
    if not count:return
    w,h=size
    corners=np.array([[-w/2,0,-h/2,1],[w/2,0,-h/2,1],[w/2,0,h/2,1],[-w/2,0,h/2,1]])
    matrices=np.asarray([mark[0] for mark in marks]).reshape(-1,3,4)
    pts=(np.einsum("nij,kj->nki",matrices,corners) @ Z_UP.T).reshape(-1,3)
    mesh.CreatePointsAttr(vec3_array(pts))
    mesh.CreateExtentAttr(vec3_array([pts.min(0),pts.max(0)]))
    mesh.CreateFaceVertexCountsAttr(Vt.IntArray(count,4))
    mesh.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(np.arange(count*4,dtype=np.int32)))
    seeds=np.asarray([mark[1] for mark in marks],dtype=np.float32)
    noise=np.sin(seeds*np.float32(127.1)+seeds*np.float32(311.7))*np.float32(43758.5453123)
    tile=np.trunc(((noise-np.floor(noise))*2-1)*(rows*columns-1)).astype(int)
    # Godot's integer division truncates toward zero, including negative tiles.
    row=np.trunc(tile/columns).astype(int)
    # Godot repeats the source texture for negative tile numbers. Wrap within
    # the original atlas before selecting the native opacity band.
    offset=np.column_stack(((tile-row*columns)%columns,row%rows))
    fade=np.rint(np.clip([mark[2] for mark in marks],0.,1.)*7).astype(int)
    band=np.column_stack((fade%4,fade//4))
    st=(offset[:,None,:]+np.array([[0,0],[1,0],[1,1],[0,1]]))/[columns,rows]
    st=(band[:,None,:]+st)/[4,2]
    st[:,:,1]=1-st[:,:,1]
    uv.Set(Vt.Vec2fArray.FromNumpy(np.ascontiguousarray(st.reshape(-1,2),dtype=np.float32)))
