"""Build the Windows runtime from a fresh official Godot 4.4-stable source tree."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def replace_once(file, old, new):
    data = file.read_text(encoding="utf-8")
    if new in data:
        return
    if data.count(old) != 1:
        raise ValueError(f"Unexpected Godot source in {file}. Use tag 4.4-stable.")
    file.write_text(data.replace(old, new), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("mingw", type=Path)
    parser.add_argument("--jobs", type=int, default=min(os.cpu_count() or 4, 10))
    parser.add_argument("--output", type=Path, default=HERE.parents[1] / "build" / "runtime")
    args = parser.parse_args()
    source = args.source.resolve()
    # New libc++ versions require an explicit declaration of std::back_inserter.
    clipper = source / "thirdparty/clipper2/include/clipper2/clipper.core.h"
    replace_once(clipper, "#include <algorithm>", "#include <algorithm>\n#include <iterator>")
    manifold = source / "thirdparty/manifold/src/vec.h"
    replace_once(manifold, "#include <vector>", "#include <cstdlib>\n#include <vector>")
    jolt = source / "thirdparty/jolt_physics/Jolt/Jolt.h"
    replace_once(jolt, "#include <Jolt/Core/Core.h>", "#include <type_traits>\n#include <Jolt/Core/Core.h>")
    embree = source / "thirdparty/embree/common/sys/vector.h"
    replace_once(embree, "#include <algorithm>", "#include <algorithm>\n#include <type_traits>")
    scheduler = source / "thirdparty/embree/common/tasking/taskschedulerinternal.h"
    replace_once(scheduler, '#include "../sys/platform.h"', '#include <exception>\n#include "../sys/platform.h"')
    for file in (source / "thirdparty/thorvg/src").rglob("*.cpp"):
        contents = file.read_text(encoding="utf-8")
        if re.search(r"\b(malloc|realloc|calloc|free)\s*\(", contents) and "#include <cstdlib>" not in contents:
            file.write_text("#include <cstdlib>\n" + contents, encoding="utf-8")
    windows = source / "platform" / "windows"
    build = windows / "SCsub"
    shutil.copyfile(HERE / "dogwalk_runtime.cpp", windows / "dogwalk_runtime.cpp")
    replace_once(build, '"godot_windows.cpp",', '"dogwalk_runtime.cpp",')
    replace_once(build, 'prog = env.add_program("#bin/godot", sources, PROGSUFFIX=env["PROGSUFFIX"])',
                 'env.Append(LINKFLAGS=["-shared", "-Wl,--exclude-all-symbols"])\n'
                 'prog = env.add_program("#bin/dogwalk_runtime", sources, PROGSUFFIX=".dll")')
    display = windows / "display_server_windows.cpp"
    # The hidden child belongs to the game. Input and fullscreen belong to Kit.
    signature = "void DisplayServerWindows::_set_mouse_mode_impl(MouseMode p_mode) {"
    replace_once(display, signature, signature + "\n\tif (Engine::get_singleton()->is_embedded_in_editor()) { return; }")
    signature = "void DisplayServerWindows::window_set_mode(WindowMode p_mode, WindowID p_window) {"
    replace_once(display, signature, signature + "\n\tif (Engine::get_singleton()->is_embedded_in_editor()) { p_mode = WINDOW_MODE_WINDOWED; }")
    signature = "String OS_Windows::get_user_data_dir(const String &p_user_dir) const {"
    replace_once(windows / "os_windows.cpp", signature, signature +
                 '\n\tif (has_environment("DOGWALK_USER_DIR")) { return get_environment("DOGWALK_USER_DIR"); }')
    signature = "void SceneTree::quit(int p_exit_code) {"
    replace_once(source / "scene/main/scene_tree.cpp", signature, signature +
                 "\n\tif (Engine::get_singleton()->is_embedded_in_editor()) {\n"
                 "\t\textern void dogwalk_request_exit(int);\n\t\tdogwalk_request_exit(p_exit_code);\n\t\treturn;\n\t}")
    cmd = [sys.executable, "-m", "SCons", f"-j{args.jobs}", "platform=windows",
           "target=template_release", "arch=x86_64", "use_mingw=yes", "use_llvm=yes", "lto=none",
           "windows_subsystem=console", "d3d12=no", "module_openxr_enabled=no", "opengl3=yes",
           f"mingw_prefix={args.mingw.resolve()}"]
    env = dict(os.environ, MINGW_PREFIX=str(args.mingw.resolve()))
    env["PATH"] = str(args.mingw.resolve() / "bin") + os.pathsep + env["PATH"]
    subprocess.run(cmd, cwd=source, env=env, check=True)
    args.output.mkdir(parents=True, exist_ok=True)
    dll, = (source / "bin").glob("dogwalk_runtime*.dll")
    shutil.copy2(dll, args.output / "dogwalk_runtime.dll")
    for name in ("LICENSE.txt", "COPYRIGHT.txt"):
        shutil.copy2(source / name, args.output / ("GODOT-" + name))


if __name__ == "__main__":
    main()
