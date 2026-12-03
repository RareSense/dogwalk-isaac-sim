// In-process host for the unmodified DOGWALK release pack. Built with Godot 4.4.
#include "core/io/image.h"
#include "core/os/main_loop.h"
#include "main/main.h"
#include "platform/windows/os_windows.h"
#include "scene/main/scene_tree.h"
#include "scene/main/window.h"
#include "scene/resources/texture.h"
#include "servers/display_server.h"

#include <windows.h>
#include <algorithm>
#include <cstring>
#include <string>
#include <vector>

#define DW_API extern "C" __declspec(dllexport)

static OS_Windows *engine = nullptr;
static HWND host_window = nullptr;
static std::string reply;
static bool initialized = false;
static bool quit_requested = false;
static int requested_code = 0;

// A game menu's Quit action belongs to the host. Keeping the message loop
// alive lets Kit reopen the stage without destroying and recreating Vulkan.
void dogwalk_request_exit(int code) {
	quit_requested = true;
	requested_code = code;
}

DW_API unsigned long dw_pid() {
	return GetCurrentProcessId();
}

DW_API void dw_close() {
	if (engine) {
		if (initialized) {
			engine->get_main_loop()->finalize();
			Main::cleanup();
		}
		delete engine;
		engine = nullptr;
	}
	initialized = false;
	quit_requested = false;
	if (host_window) {
		DestroyWindow(host_window);
		host_window = nullptr;
	}
}

DW_API int dw_create(int argc, const char **argv) {
	if (argc < 1 || engine) {
		return -1;
	}
	host_window = CreateWindowExW(WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, L"STATIC", L"DOGWALK render target",
			WS_POPUP, 0, 0, 1280, 720, nullptr, nullptr, GetModuleHandleW(nullptr), nullptr);
	if (!host_window) {
		return -2;
	}
	std::vector<std::string> words = {argv[0], "--wid", std::to_string(reinterpret_cast<uintptr_t>(host_window))};
	for (int i = 1; i < argc; ++i) {
		words.emplace_back(argv[i]);
	}
	std::vector<char *> args;
	for (std::string &word : words) {
		args.push_back(word.data());
	}
	args.push_back(nullptr);
	engine = new OS_Windows(nullptr);
	Error error = Main::setup(args[0], int(words.size()) - 1, args.data() + 1);
	if (error != OK) {
		dw_close();
		return 100 + int(error);
	}
	if (Main::start() != EXIT_SUCCESS || !engine->get_main_loop()) {
		Main::cleanup();
		dw_close();
		return -3;
	}
	engine->get_main_loop()->initialize();
	HWND child = reinterpret_cast<HWND>(DisplayServer::get_singleton()->window_get_native_handle(
			DisplayServer::WINDOW_HANDLE, DisplayServer::MAIN_WINDOW_ID));
	if (child) {
		SetWindowPos(child, nullptr, 0, 0, 1280, 720, SWP_NOZORDER | SWP_NOACTIVATE);
	}
	initialized = true;
	return 0;
}

DW_API int dw_step() {
	if (!initialized) {
		return -1;
	}
	DisplayServer::get_singleton()->process_events();
	bool finished = Main::iteration();
	return quit_requested ? 1 + requested_code : finished ? 1 + engine->get_exit_code() : 0;
}

DW_API const char *dw_call(const char *method, const char *payload) {
	SceneTree *tree = SceneTree::get_singleton();
	if (!initialized || !tree || !tree->get_root()) {
		return nullptr;
	}
	Node *bridge = tree->get_root()->get_node_or_null(NodePath("PondReplay"));
	if (!bridge) {
		return nullptr;
	}
	if (std::strcmp(method, "host_restart") == 0) {
		quit_requested = false;
		requested_code = 0;
	}
	const String result = bridge->call(StringName(method), String::utf8(payload));
	reply = result.utf8().get_data();
	return reply.c_str();
}

DW_API int dw_pixels(int robot, unsigned char *target, int capacity, int *width, int *height) {
	SceneTree *tree = SceneTree::get_singleton();
	if (!initialized || !tree || !tree->get_root()) {
		return 0;
	}
	Viewport *view = tree->get_root();
	if (robot) {
		const char *path = robot == 2 ? "PondReplay/MappedSensorViewport" : "PondReplay/RobotSensorViewport";
		view = Object::cast_to<Viewport>(view->get_node_or_null(NodePath(path)));
	}
	if (!view || view->get_texture().is_null()) {
		return 0;
	}
	Ref<Image> frame = view->get_texture()->get_image();
	if (frame.is_null() || frame->is_empty()) {
		return 0;
	}
	if (frame->get_format() != Image::FORMAT_RGBA8) {
		frame->convert(Image::FORMAT_RGBA8);
	}
	*width = frame->get_width();
	*height = frame->get_height();
	const int bytes = *width * *height * 4;
	if (capacity < bytes || !target) {
		return -bytes;
	}
	std::memcpy(target, frame->ptr(), bytes);
	return bytes;
}
