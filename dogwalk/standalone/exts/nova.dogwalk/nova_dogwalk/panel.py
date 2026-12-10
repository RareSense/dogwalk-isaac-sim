import ctypes
from collections import deque

import carb.input
import carb.windowing
import omni.appwindow
import omni.ui as ui


class GamePanel:
    def __init__(self, emit, capture_pointer=True):
        self.emit = emit
        self.capture_pointer = capture_pointer
        self.cursor_owner = False
        self.pointer_armed = False
        self.wants_relative = False
        self.last_relative = None
        self.backing = deque(maxlen=3)
        self.provider = ui.ByteImageProvider()
        self.provider.set_bytes_data([0,0,0,255], [1,1])
        self.window = ui.Window("DOGWALK", width=1000, height=600)
        self.window.set_focused_changed_fn(self.focus_changed)
        self.hovered = False
        self.mouse_buttons = set()
        self.last_mouse = None
        self.size = (1280, 720)
        with self.window.frame:
            self.image = ui.ImageWithProvider(self.provider, width=ui.Fraction(1), height=ui.Fraction(1),
                fill_policy=ui.IwpFillPolicy.IWP_PRESERVE_ASPECT_FIT, mouse_pressed_fn=self.button_down,
                mouse_released_fn=self.button_up, mouse_hovered_fn=self.hover, explicit_hover=True)
        self.input = carb.input.acquire_input_interface()
        app_window = omni.appwindow.get_default_app_window()
        self.host = app_window.get_window()
        self.windowing = carb.windowing.acquire_windowing_interface()
        self.keyboard = app_window.get_keyboard()
        self.mouse = app_window.get_mouse()
        self.key_subscription = self.input.subscribe_to_keyboard_events(self.keyboard, self.key)
        self.mouse_subscription = self.input.subscribe_to_mouse_events(self.mouse, self.captured_button)
        self.window.focus()

    def status(self, text):
        """A line in the window's title bar (run_native_gameplay --encounter: how the attempt is going)."""
        title = "DOGWALK   |   " + text
        if self.window.title != title:
            self.window.title = title

    def present(self, image):
        width, height, pixels = image
        self.size = (width, height)
        buf = ctypes.c_char_p(pixels)
        capsule = ctypes.pythonapi.PyCapsule_New
        capsule.restype = ctypes.py_object
        capsule.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p]
        self.backing.append(pixels)
        # Updating the provider marks the image dirty; the window redraws it on its next UI pass.
        # Forcing a synchronous draw here (prepare_draw plus invalidate_raster) stalled the loop for
        # about 44 ms per frame while the GPU was busy with the RTX render.
        self.provider.set_raw_bytes_data(capsule(ctypes.cast(buf, ctypes.c_void_p), None, None), [width, height])

    def present_gpu(self, pointer, size):
        """Show an RGBA8 picture that is already in GPU memory (simulation/gpu_present.py). The caller
        keeps the buffer alive and unchanged until the next frame is presented."""
        self.size = tuple(size)
        self.provider.set_bytes_data_from_gpu(pointer, list(size))

    def hover(self, state):
        self.hovered = state
        if not state:
            self.last_mouse = None

    def point(self, x, y):
        w, h = self.image.computed_width, self.image.computed_height
        scale = min(w / self.size[0], h / self.size[1])
        if scale <= 0:
            return None
        iw, ih = self.size[0]*scale, self.size[1]*scale
        u = (x - self.image.screen_position_x - (w-iw)/2) / iw
        v = (y - self.image.screen_position_y - (h-ih)/2) / ih
        return (max(0., min(1., u)), max(0., min(1., v)))

    def poll_mouse(self):
        take = self.capture_pointer and self.host and self.wants_relative and self.pointer_armed and self.window.focused
        if take and not self.cursor_owner:
            self.old_cursor_mode = self.windowing.get_cursor_mode(self.host)
            self.windowing.set_cursor_mode(self.host, carb.windowing.CursorMode.DISABLED)
            self.cursor_owner = True
            self.last_relative = None
        if self.cursor_owner:
            if not take:
                self.release_pointer()
            else:
                x,y = self.windowing.get_cursor_position(self.host)
                if self.last_relative is not None:
                    px,py = self.last_relative
                    if (px,py) != (x,y):
                        scale = min(self.image.computed_width/self.size[0],self.image.computed_height/self.size[1])
                        scale *= ui.Workspace.get_dpi_scale()
                        if scale > 0:
                            # dx/dy: the move as a fraction of the shown picture (the game's viewport motion).
                            # screen_dx/dy: the same move in screen pixels, which the release steers by
                            # (input_controller.gd: screen_relative / 1920 x 2 x sensitivity), so the mouse
                            # feels the same however large the panel is.
                            self.emit({"kind":"relative","dx":(x-px)/(scale*self.size[0]),"dy":(y-py)/(scale*self.size[1]),
                                       "screen_dx":x-px,"screen_dy":y-py})
                self.last_relative = x,y
                return
        if not self.hovered or not self.window.focused:
            return
        x, y = self.input.get_mouse_coords_pixel(self.mouse)
        scale = ui.Workspace.get_dpi_scale()
        point = self.point(x / scale, y / scale)
        if point and point != self.last_mouse:
            self.emit({"kind":"motion", "x":point[0], "y":point[1]})
            self.last_mouse = point

    def button_down(self, x, y, button, modifier):
        self.window.focus()
        self.pointer_armed = True
        self.button(x, y, button, True)

    def button_up(self, x, y, button, modifier):
        self.button(x, y, button, False)

    def button(self, x, y, button, down):
        point = self.point(x, y)
        if not self.cursor_owner and point and button in (0, 1, 2):
            self.emit({"kind":"button", "button":(1,2,3)[button], "pressed":down, "x":point[0], "y":point[1]})
            if down:
                self.mouse_buttons.add(button)
            else:
                self.mouse_buttons.discard(button)

    def captured_button(self, event, *unused):
        if not self.cursor_owner:
            return True
        buttons = {"LEFT_BUTTON_DOWN":(1,True),"LEFT_BUTTON_UP":(1,False),"RIGHT_BUTTON_DOWN":(2,True),
                   "RIGHT_BUTTON_UP":(2,False),"MIDDLE_BUTTON_DOWN":(3,True),"MIDDLE_BUTTON_UP":(3,False)}
        action = buttons.get(event.type.name)
        if action:
            button,pressed = action
            self.emit({"kind":"button","button":button,"pressed":pressed,"x":.5,"y":.5})
            if pressed:
                self.mouse_buttons.add(button-1)
            else:
                self.mouse_buttons.discard(button-1)
        return False

    def release_pointer(self):
        if self.cursor_owner:
            self.windowing.set_cursor_mode(self.host, self.old_cursor_mode)
            self.cursor_owner = False
            self.last_relative = None
            self.last_mouse = None

    def click_at_uv(self, u, v, pressed):
        w, h = self.image.computed_width, self.image.computed_height
        scale = min(w / self.size[0], h / self.size[1])
        x = self.image.screen_position_x + (w-self.size[0]*scale)/2 + u*self.size[0]*scale
        y = self.image.screen_position_y + (h-self.size[1]*scale)/2 + v*self.size[1]*scale
        if pressed:
            self.button_down(x, y, 0, 0)
        else:
            self.button_up(x, y, 0, 0)

    def key(self, event, *unused):
        if not self.window.focused:
            return True
        kind = carb.input.KeyboardEventType
        if event.type not in (kind.KEY_PRESS, kind.KEY_RELEASE, kind.KEY_REPEAT):
            return True
        name = event.input.name
        name = {"ESCAPE":"Escape", "ENTER":"Enter", "UP":"Up", "DOWN":"Down", "LEFT":"Left", "RIGHT":"Right",
                "SPACE":"Space", "TAB":"Tab", "BACKSPACE":"Backspace"}.get(name, name)
        self.emit({"kind":"key", "name":name, "pressed":event.type != kind.KEY_RELEASE, "repeat":event.type == kind.KEY_REPEAT})
        return False

    def focus_changed(self, focused):
        """Losing focus lets go of everything the game holds: the pointer (until the next click in the
        panel), any pressed mouse buttons (released where the pointer last was) and any pressed keys."""
        if not focused:
            u,v = self.last_mouse or (.5,.5)  # read before release_pointer() forgets it
            self.pointer_armed = False
            self.release_pointer()
            for button in tuple(self.mouse_buttons):
                self.emit({"kind":"button","button":button+1,"pressed":False,"x":u,"y":v})
            self.mouse_buttons.clear()
            self.emit({"kind":"release"})

    def close(self):
        self.release_pointer()
        self.input.unsubscribe_to_mouse_events(self.mouse, self.mouse_subscription)
        self.input.unsubscribe_to_keyboard_events(self.keyboard, self.key_subscription)
        self.window.destroy()
