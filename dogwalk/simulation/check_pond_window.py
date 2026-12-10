"""Run an ordinary installed player through one matched pond clip and then exit."""
import argparse
from concurrent.futures import Future
import importlib.util
import json
from pathlib import Path
import sys

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("candidate",type=Path);parser.add_argument("output",type=Path)
parser.add_argument("--hide-ice",action="store_true")
parser.add_argument("--seed-curve",action="store_true")
parser.add_argument("--identify",action="store_true")
args=parser.parse_args()
root=args.candidate.resolve();out=args.output.resolve()
sys.path[:0]=[str(root),str(root/"host")]
import engine

spec=importlib.util.spec_from_file_location("installed_native_player",root/"simulation/run_native_gameplay.py")
runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)
baseline=runner.ComparisonClip
finished=False

class Window(baseline):
    def frame(self,tick,original,presented):
        if args.identify and tick==4164:
            from identify_pond_pixel import inspect_camera
            inspect_camera(out,original,presented)
        super().frame(tick,original,presented)

    def close(self):
        global finished
        result=super().close()
        if result:
            finished=True
            data={"candidate":json.loads((root/"candidate.json").read_text())["build_id"],"ticks":self.ticks,
                  "only_visual_override":"IceLines invisible" if args.hide_ice else "Initial invisible two-point ribbon" if args.seed_curve else None,"normal_input_route":"alternate",
                  "scope":"The observer intentionally ends this short walk after the requested eight-second window."}
            (out/"window-result.json").write_text(json.dumps(data,indent=2)+"\n")
        return result

runner.ComparisonClip=Window
original_advance=engine.Game.advance
def advance(self,*pos,**kw):
    if finished:
        future=Future();future.set_result({"exit":0});return future
    return original_advance(self,*pos,**kw)
engine.Game.advance=advance
if args.seed_curve:
    import isaacsim
    start=isaacsim.SimulationApp
    def start_with_seed(*pos,**kwargs):
        app=start(*pos,**kwargs)
        from pxr import Gf,UsdGeom
        from simulation.native_gameplay import GroundMarks
        init=GroundMarks.__init__
        def initialize(self,stage,assets):
            init(self,stage,assets)
            self.ice.CreateCurveVertexCountsAttr([2])
            self.ice.CreatePointsAttr([Gf.Vec3f(0),Gf.Vec3f(.001,0,0)])
            self.ice_widths.Set([.04,0.])
            self.ice_colors.Set([Gf.Vec3f(.564706,.866667,1.),Gf.Vec3f(1)])
            self.ice_alpha.Set([.070588,0.])
            self.ice.GetVisibilityAttr().Set(UsdGeom.Tokens.invisible)
        GroundMarks.__init__=initialize
        return app
    isaacsim.SimulationApp=start_with_seed
if args.hide_ice:
    # Apply this single visibility override after Kit has imported its own USD
    # bindings, just before the frame is submitted to the two native cameras.
    original_reference=runner.composite
    def composite(color,overlay):
        import omni.usd
        from pxr import UsdGeom
        stage=omni.usd.get_context().get_stage()
        prim=stage.GetPrimAtPath("/World/Gameplay/IceLines") if stage else None
        if prim and not getattr(composite,"attached",False):
            from simulation.native_gameplay import GroundMarks
            apply=GroundMarks.update
            def suppress(self,data):
                apply(self,data)
                self.ice.GetVisibilityAttr().Set(UsdGeom.Tokens.invisible)
            GroundMarks.update=suppress
            composite.attached=True
        return original_reference(color,overlay)
    runner.composite=composite
sys.argv=[str(root/"simulation/run_native_gameplay.py"),"--headless","--check","alternate","--compare-seconds","66","74","--output",str(out)]
runner.main()
