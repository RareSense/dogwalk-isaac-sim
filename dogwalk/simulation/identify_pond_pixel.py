"""Identify what the active RTX camera actually sees at the matched pond crossing."""
import json

import numpy as np
from PIL import Image


def inspect_camera(output, original, presented):
    import omni.replicator.core as rep
    import omni.timeline
    import omni.usd
    from pxr import UsdGeom

    folder = output / "pixels"
    folder.mkdir(exist_ok=True)
    shape = original[:2]
    for name, picture in (("original",original),("presented",presented)):
        Image.frombytes("RGBA",shape,picture[2]).save(folder/(name+".png"))

    timeline = omni.timeline.get_timeline_interface()
    timeline.pause()
    timeline.commit()
    stage = omni.usd.get_context().get_stage()
    camera = UsdGeom.Camera.Get(stage,"/World/SceneCamera")
    product = rep.create.render_product(str(camera.GetPath()),shape)
    rgb = rep.AnnotatorRegistry.get_annotator("rgb")
    depth = rep.AnnotatorRegistry.get_annotator("distance_to_image_plane")
    ids = rep.AnnotatorRegistry.get_annotator("instance_id_segmentation_fast")
    for annotator in (rgb,depth,ids): annotator.attach(product)
    def photograph(name, instance_names=False):
        for _ in range(15):
            rep.orchestrator.step(rt_subframes=4,delta_time=0.,pause_timeline=False)
        color = np.asarray(rgb.get_data())
        Image.fromarray(color[:,:,:3].copy()).save(folder/(name+".png"))
        np.savez_compressed(folder/(name+".npz"),depth=np.asarray(depth.get_data()).squeeze())
        if instance_names:
            seg=ids.get_data()
            if isinstance(seg,dict) and "data" in seg:
                data=np.asarray(seg["data"]).squeeze()
                np.savez_compressed(folder/"instance-ids.npz",ids=data)
                (folder/"instances.json").write_text(json.dumps(seg.get("info",{}),default=str))

    photograph("complete",True)
    photograph("repeat")
    variants={"no-ice":["/World/Gameplay/IceLines"],"no-snow":["/World/Gameplay/SnowTrails","/World/Gameplay/SnowSpray","/World/Gameplay/Footprints"],
              "no-child":["/World/Characters/Child"],"no-leash":["/World/Characters/LeashMesh","/World/Characters/Leash","/World/Accessories/LeashHandle"],
              "no-contacts":["/World/CharacterContacts","/World/Gameplay/LeashContacts"],"no-wildlife":["/World/Wildlife"],"no-props":["/World/Gameplay/Items"],
              "no-effects":["/World/Gameplay/Lighting"],"no-gameplay":["/World/Gameplay"]}
    for name, paths in variants.items():
        originals=[]
        for path in paths:
            root=stage.GetPrimAtPath(path)
            if not root: continue
            # UsdGeom.Imageable on a typeless container cannot author visibility.
            todo=[root]
            while todo:
                prim=todo.pop()
                if prim.IsA(UsdGeom.Imageable):
                    attribute=UsdGeom.Imageable(prim).GetVisibilityAttr()
                    originals.append((attribute,attribute.Get()))
                    attribute.Set(UsdGeom.Tokens.invisible)
                else:
                    todo.extend(prim.GetChildren())
        photograph(name)
        for attr,value in originals: attr.Set(value)
    photograph("restored")
    receipt={"game_tick":4164,"resolution":shape,"variants":variants,
             "camera_matrix":np.asarray(UsdGeom.XformCache().GetLocalToWorldTransform(camera.GetPrim())).tolist(),
             "vertical_aperture":camera.GetVerticalApertureAttr().Get(),"horizontal_aperture":camera.GetHorizontalApertureAttr().Get(),
             "focal_length":camera.GetFocalLengthAttr().Get()}
    (folder/"receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
    for annotator in (ids,depth,rgb): annotator.detach(product)
    product.destroy()
    timeline.play()
    timeline.commit()
