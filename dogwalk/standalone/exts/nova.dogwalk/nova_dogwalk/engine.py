"""Own the embedded Windows engine and its window message queue on one thread."""
from concurrent.futures import ThreadPoolExecutor
import ctypes as C
from ctypes import wintypes
import json
import os
from pathlib import Path


def separate_game_processes():
    """Record only standalone game process names while Kit's engine is running."""
    class Entry(C.Structure):
        _fields_ = [("size",wintypes.DWORD),("usage",wintypes.DWORD),("pid",wintypes.DWORD),
                    ("heap",C.c_size_t),("module",wintypes.DWORD),("threads",wintypes.DWORD),
                    ("parent",wintypes.DWORD),("priority",wintypes.LONG),("flags",wintypes.DWORD),
                    ("name",wintypes.WCHAR*260)]
    kernel = C.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateToolhelp32Snapshot(2, 0)
    if handle == C.c_void_p(-1).value:
        raise C.WinError(C.get_last_error())
    entry = Entry()
    entry.size = C.sizeof(entry)
    found = []
    try:
        for fn in (kernel.Process32FirstW, kernel.Process32NextW):
            fn.argtypes = [wintypes.HANDLE, C.POINTER(Entry)]
            fn.restype = wintypes.BOOL
        more = kernel.Process32FirstW(handle, C.byref(entry))
        if not more:
            raise C.WinError(C.get_last_error())
        while more:
            name = entry.name.casefold()
            if name.startswith(("dogwalk", "godot")) or name == "official_reference.exe":
                found.append({"name":entry.name, "pid":entry.pid})
            more = kernel.Process32NextW(handle, C.byref(entry))
    finally:
        kernel.CloseHandle(handle)
    return found


class Game:
    def __init__(self, folder, output, check="", resolution=(1280, 720), native=False):
        # Godot draws every tick it steps. Switching RenderingServer.render_loop_enabled off for unshown
        # ticks was tried (4 Dec 2026) and crashed Kit's renderer in the same process: do not retry.
        self.folder, self.output = folder, output
        self.native = native
        self.resolution = resolution
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="DOGWALK")
        self.started = self.pool.submit(self._start, check)

    def _start(self, check):
        dll = self.folder / "runtime" / "dogwalk_runtime.dll"
        pack = self.folder / "DOGWALK.pck"
        for path in (dll, pack):
            if not path.is_file():
                raise FileNotFoundError(path)
        self.lib = C.CDLL(str(dll))
        self.lib.dw_pid.restype = wintypes.DWORD
        self.lib.dw_create.argtypes = [C.c_int, C.POINTER(C.c_char_p)]
        self.lib.dw_call.argtypes = [C.c_char_p, C.c_char_p]
        self.lib.dw_call.restype = C.c_char_p
        self.lib.dw_pixels.argtypes = [C.c_int, C.POINTER(C.c_ubyte), C.c_int, C.POINTER(C.c_int), C.POINTER(C.c_int)]
        self.lib.dw_close.restype = None
        self.buffer = (C.c_ubyte * (1920 * 1080 * 4))()
        scripts = self.folder if (self.folder / "release_boot.gd").exists() else self.folder / "bridge"
        save_dir = self.output / "saves"
        save_dir.mkdir(parents=True, exist_ok=True)
        os.environ["DOGWALK_USER_DIR"] = save_dir.resolve().as_posix()
        width, height = self.resolution
        args = [dll, "--main-pack", pack, "--rendering-driver", "vulkan", "--rendering-method", "forward_plus",
                "--disable-crash-handler", "--windowed", "--resolution", f"{width}x{height}", "--disable-vsync",
                "--fixed-fps", "60", "--log-file", self.output / "game.log", "--script", scripts / "release_boot.gd",
                "res://game.tscn", "--", "--isaac-embedded", "--observer", scripts / "pond_replay.gd",
                "--game-objects", scripts / "world_objects.gd", "--character-visuals", scripts / "character_visuals.gd"]
        if self.native:
            args += ["--native-gameplay", "--native-state", scripts / "simulation/native_gameplay.gd",
                     "--wildlife-poses", scripts / "simulation/live_wildlife/wildlife_runtime.gd",
                     "--native-effects", scripts / "simulation/native_effects.gd"]
            if check in ("east","west","mouse","story-route","alternate","camera","mouse-curve","contacts"):
                args += ["--walking-test", scripts / "simulation/walking_test.gd", "--walk-route",
                         "story" if check == "story-route" else check, "--walk-output", self.output]
        if check in ("opening", "story", "story-blocking"):
            args += ["--check-gameplay", scripts / "gameplay_check.gd", "--gameplay-report", self.output / "opening.json"]
            args += ["--frame-check", scripts / "frame_check.gd", "--comparison-dir", self.output]
        if check in ("story", "story-blocking"):
            args += ["--check-quests", scripts / "quest_check.gd", "--quest-report", self.output / "story.json",
                     "--sensor-dir", self.output, "--complete-credits"]
            if check == "story-blocking":
                args += ["--robot-blocks-gate"]
        encoded = [str(a).replace("\\", "/").encode("utf-8") if isinstance(a, Path) else a.encode("utf-8") for a in args]
        status = self.lib.dw_create(len(encoded), (C.c_char_p * len(encoded))(*encoded))
        if status:
            raise RuntimeError(f"Godot initialization returned {status}. See {self.output / 'game.log'}")
        return int(self.lib.dw_pid())

    def _call(self, method, data=None):
        payload = json.dumps(data or {}, separators=(",", ":")).encode("utf-8")
        raw = self.lib.dw_call(method.encode("ascii"), payload)
        return json.loads(raw) if raw else None

    def _image(self, robot=False):
        width, height = C.c_int(), C.c_int()
        args = (C.byref(width), C.byref(height))
        size = self.lib.dw_pixels(robot, self.buffer, len(self.buffer), *args)
        if size < 0:
            self.buffer = (C.c_ubyte * -size)()
            size = self.lib.dw_pixels(robot, self.buffer, len(self.buffer), *args)
        if size > 0:
            return width.value, height.value, C.string_at(self.buffer, size)
        return None

    def _step(self, first_frame, frames, inputs, native, picture, probe, gate=None, measure=False):
        if native:
            self._call("host_pose", native)
        gate_hold = None
        if gate:
            # The physical gate as Isaac measures it (run_native_gameplay --physical-gate with a robot). The release
            # holds Pinda and the gate while her view is BLOCKED (pond_replay.gd host_gate) and says whether it does.
            gate_hold = (self._call("host_gate", gate) or {}).get("hold")
        for event in inputs:
            self._call("host_input", event)
        command = None
        for frame in range(first_frame, first_frame + frames):
            state = self.lib.dw_step()
            if state:
                return {"exit": state - 1, "info":self._call("host_info")}
            if not self.native and frame % 3 == 0:
                command = self._call("host_frame")
        if self.native:
            command = self._call("host_frame")
        return {"command":command, "image":self._image() if picture else None,
                "info":self._call("host_info") if probe else None, "gate_hold":gate_hold,
                "render_time":self._call("host_render_time") if measure else None}

    def advance(self, first_frame, frames, inputs, native, picture, probe, gate=None, measure=False):
        """`measure`: also report how long Godot took to draw its own viewport (profiling)."""
        return self.pool.submit(self._step, first_frame, frames, inputs, native, picture, probe, gate, measure)

    def save_reference(self, path):
        return self.pool.submit(self._call, "host_reference_frame", {"path":Path(path).resolve().as_posix()})

    def record_mix(self, path=None):
        argument={"path":Path(path).resolve().as_posix()} if path else {}
        return self.pool.submit(self._call,"host_record_mix",argument)

    def reference_image(self):
        def capture():
            state=self._call("host_reference_view",{"enabled":True})
            if not state or not state["ready"]:raise RuntimeError("Original camera is unavailable")
            try:return state["tick"],self._image()
            finally:self._call("host_reference_view",{"enabled":False})
        return self.pool.submit(capture)

    def camera_image(self, spec):
        def capture():
            if self._call("host_sensor", spec) is None:
                raise RuntimeError("The game camera is still loading")
            return self._image(2)
        return self.pool.submit(capture).result()

    def park(self):
        self.started.result()
        self.pool.submit(self._call, "host_park").result()

    def restart(self, output):
        self.output = output
        def reopen():
            save_dir = output / "saves"
            save_dir.mkdir(exist_ok=True)
            os.environ["DOGWALK_USER_DIR"] = save_dir.resolve().as_posix()
            result = self._call("host_restart")
            if result is None or result.get("error"):
                raise RuntimeError("Could not reopen the released game scene")
            return int(self.lib.dw_pid())
        self.started = self.pool.submit(reopen)

    def close(self):
        def dispose():
            import _ctypes
            lib = getattr(self, "lib", None)
            if lib is None:
                return
            if self.started.exception() is None:
                lib.dw_close()
            # Godot 4.4 keeps static type and rendering state until the module is
            # unloaded. ctypes.CDLL retains its Windows module reference by default.
            handle = lib._handle
            self.lib = None
            lib._handle = 0
            _ctypes.FreeLibrary(handle)
        self.pool.submit(dispose).result()
        self.pool.shutdown()
