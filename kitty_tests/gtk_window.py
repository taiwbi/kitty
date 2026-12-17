# License: GPL v3 Copyright: 2026

import os
import subprocess
import time
import warnings
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from .base import BaseTest


class TestGtkWindow(BaseTest):
    def setUp(self):
        super().setUp()
        try:
            from kitty import gtk_window
        except (ImportError, ValueError):
            self.skipTest('GTK 4 introspection is unavailable')
        self.backend = gtk_window
        warning_context = warnings.catch_warnings()
        warning_context.__enter__()
        self.addCleanup(warning_context.__exit__, None, None, None)
        warnings.filterwarnings('ignore', message=r"'asyncio\..*' is deprecated", category=DeprecationWarning)

    def test_gtk_keypad_navigation(self):
        from kitty import fast_data_types as keys

        backend = self.backend
        # With Num Lock off, GDK emits KP_* navigation keysyms, which have
        # no Unicode value. Preserve their keypad identity for kitty's protocol.
        navigation = (
            ('Home', 'HOME', '\x1b[H'),
            ('End', 'END', '\x1b[F'),
            ('Page_Up', 'PAGE_UP', '\x1b[5~'),
            ('Page_Down', 'PAGE_DOWN', '\x1b[6~'),
            ('Left', 'LEFT', '\x1b[D'),
            ('Right', 'RIGHT', '\x1b[C'),
            ('Up', 'UP', '\x1b[A'),
            ('Down', 'DOWN', '\x1b[B'),
            ('Insert', 'INSERT', '\x1b[2~'),
            ('Delete', 'DELETE', '\x1b[3~'),
            ('Begin', 'BEGIN', '\x1b[E'),
        )
        for gdk_name, kitty_name, encoded in navigation:
            keyval = getattr(backend.Gdk, f'KEY_KP_{gdk_name}')
            expected = getattr(keys, f'GLFW_FKEY_KP_{kitty_name}')
            for state in (0, backend.Gdk.ModifierType.SHIFT_MASK, backend.Gdk.ModifierType.CONTROL_MASK):
                with self.subTest(key=gdk_name, state=state):
                    key, shifted = backend.GtkKittyWindow._kitty_key(keyval, state)
                    self.ae((key, shifted), (expected, 0))
            self.ae(keys.encode_key_for_tty(key=key), encoded)

        # Num Lock on still produces digits through the Unicode path.
        for digit in range(10):
            keyval = getattr(backend.Gdk, f'KEY_KP_{digit}')
            self.ae(backend.GtkKittyWindow._kitty_key(keyval, 0), (ord(str(digit)), 0))

    def test_gtk_keypad_navigation_events(self):
        from kitty import fast_data_types as keys

        backend = self.backend
        window = backend.GtkKittyWindow.__new__(backend.GtkKittyWindow)
        window.os_window_id = 1
        window._pressed_keys = set()
        window._ime_filtered_keys = set()
        controller = Mock()
        controller.get_current_event.return_value = None

        for name in ('HOME', 'END', 'PAGE_UP', 'PAGE_DOWN'):
            keyval = getattr(backend.Gdk, f'KEY_KP_{name.title()}')
            key = getattr(keys, f'GLFW_FKEY_KP_{name}')
            with self.subTest(key=name), patch.object(backend, 'gtk_input_key', return_value=True) as input_key:
                self.assertTrue(window._key_pressed(controller, keyval, 79, 0))
                self.assertTrue(window._key_pressed(controller, keyval, 79, 0))
                self.assertTrue(window._key_released(controller, keyval, 79, 0))
                self.ae(
                    input_key.call_args_list,
                    [call(1, key, 0, 0, keyval, action, 0, '') for action in (backend.GLFW_PRESS, backend.GLFW_REPEAT, backend.GLFW_RELEASE)],
                )
                self.assertFalse(window._pressed_keys)

    def test_gtk_timer_in_python_main_context(self):
        from kitty.constants import kitty_exe
        from kitty.fast_data_types import gtk_backend_available

        if not gtk_backend_available() or not any(os.environ.get(k) for k in ('DISPLAY', 'WAYLAND_DISPLAY')):
            self.skipTest('GTK and a display server are required')
        # MainContext.iteration() releases the GIL. Native GTK timer callbacks
        # must reacquire it before calling Python, even outside kitty's C loop.
        code = r"""
import warnings
warnings.filterwarnings('ignore', message=r"'asyncio\..*' is deprecated", category=DeprecationWarning)
from kitty.constants import configure_gtk_runtime_paths
configure_gtk_runtime_paths()
from kitty.fast_data_types import gtk_backend_initialize, add_timer
from gi.repository import GLib
gtk_backend_initialize()
fired = []
add_timer(lambda timer_id, fired=fired: fired.append(timer_id), 0.001, False)
while not fired:
    GLib.MainContext.default().iteration(True)
assert len(fired) == 1
"""
        result = subprocess.run([kitty_exe(), '+runpy', code], capture_output=True, timeout=10)
        self.ae(result.returncode, 0, result.stderr.decode(errors='replace'))

    def test_gtk_ignores_unallocated_resize(self):
        backend = self.backend
        events = backend.GtkKittyEvents()
        events.bind(1)
        with patch.object(backend, 'gtk_input_resize') as resized:
            for width, height in ((0, 0), (640, 0), (0, 480)):
                events.resized(width, height, 1)
            resized.assert_not_called()
            events.resized(640, 480, 2)
            resized.assert_called_once_with(1, 640, 480, 2)

    def test_gtk_blur_uses_css_capability(self):
        version = (self.backend.Gtk.get_major_version(), self.backend.Gtk.get_minor_version(), self.backend.Gtk.get_micro_version())
        self.ae(self.backend._use_gtk_css_wayland_blur, version >= (4, 23, 3))

    def test_gtk_blur_protocol_ownership(self):
        backend = self.backend
        window = backend.GtkKittyWindow.__new__(backend.GtkKittyWindow)
        window.window = Mock()
        window.window.__gpointer__ = object()
        window._background_blur = 20
        for css_blur, wayland, window_id, realized in (
            (False, True, 1, True),
            (True, True, 1, True),
            (False, False, 1, True),
            (False, True, 0, True),
            (False, True, 1, False),
        ):
            with (
                self.subTest(css_blur=css_blur, wayland=wayland, window_id=window_id, realized=realized),
                patch.object(backend, '_use_gtk_css_wayland_blur', css_blur),
                patch.object(backend, 'is_wayland', return_value=wayland),
                patch.object(backend, 'gtk_backend_set_window_blur') as set_blur,
            ):
                window.os_window_id = window_id
                window.window.get_realized.return_value = realized
                window._apply_wayland_blur()
                if not css_blur and wayland and window_id and realized:
                    set_blur.assert_called_once_with(1, window.window.__gpointer__, 20)
                else:
                    set_blur.assert_not_called()

    def test_gtk_blur_style_changes(self):
        backend = self.backend
        for css_blur in (False, True):
            with (
                self.subTest(css_blur=css_blur),
                patch.object(backend, '_use_gtk_css_wayland_blur', css_blur),
                patch.object(backend, 'is_wayland', return_value=True),
                patch.object(backend, 'gtk_backend_set_window_blur') as set_blur,
                patch.object(backend.Gtk, 'CssProvider') as provider,
            ):
                window = backend.GtkKittyWindow.__new__(backend.GtkKittyWindow)
                window.window, window.gl_area, window.tab_chrome = Mock(), Mock(), Mock()
                window.window.__gpointer__ = object()
                window.os_window_id = 1
                for opacity, blur, expected in ((0.8, 20, 20), (1.0, 20, 0), (0.8, 0, 0), (0.8, 30, 30)):
                    window.apply_chrome_style(0x112233, opacity, blur)
                    css = provider.return_value.load_from_data.call_args.args[0].decode()
                    if css_blur:
                        self.assertIn(f'backdrop-filter: {"blur(20px)" if expected else "none"};', css)
                        set_blur.assert_not_called()
                    else:
                        self.assertNotIn('backdrop-filter', css)
                        set_blur.assert_called_with(1, window.window.__gpointer__, expected)

    def test_gtk_chrome_style_queues_redraw(self):
        # Swapping the CSS provider must explicitly queue a repaint; otherwise
        # GTK leaves the old headerbar colours painted until an unrelated event.
        backend = self.backend
        with (
            patch.object(backend, '_use_gtk_css_wayland_blur', False),
            patch.object(backend, 'is_wayland', return_value=True),
            patch.object(backend, 'gtk_backend_set_window_blur'),
            patch.object(backend.Gtk, 'CssProvider') as provider,
        ):
            window = backend.GtkKittyWindow.__new__(backend.GtkKittyWindow)
            window.window, window.gl_area, window.tab_chrome = Mock(), Mock(), Mock()
            window.window.__gpointer__ = object()
            window.os_window_id = 1
            window.apply_chrome_style(0x112233, 1.0, 0)
            window.tab_chrome.header_bar.queue_draw.assert_called_once_with()
            window.window.queue_draw.assert_called_once_with()
            window.gl_area.queue_render.assert_called_once_with()
            # No style change -> no redundant redraw.
            window.tab_chrome.header_bar.queue_draw.reset_mock()
            window.window.queue_draw.reset_mock()
            window.gl_area.queue_render.reset_mock()
            window.apply_chrome_style(0x112233, 1.0, 0)
            window.tab_chrome.header_bar.queue_draw.assert_not_called()
            window.window.queue_draw.assert_not_called()
            window.gl_area.queue_render.assert_not_called()
            self.assertEqual(provider.return_value.load_from_data.call_count, 1)

    def test_gtk_blur_surface_lifecycle(self):
        backend = self.backend
        window = backend.GtkKittyWindow.__new__(backend.GtkKittyWindow)
        window.window, window.gl_area, window.events = Mock(), Mock(), Mock()
        window.window.__gpointer__ = object()
        window.application_id = 'com.taiwbi.kitty'
        window.gl_area.get_scale_factor.return_value = 1
        window.gl_area.get_width.return_value = 640
        window.gl_area.get_height.return_value = 480
        window._background_blur = 20
        window.os_window_id = 0
        with (
            patch.object(backend, '_use_gtk_css_wayland_blur', False),
            patch.object(backend, 'is_wayland', return_value=True),
            patch.object(backend, 'gtk_backend_set_window_app_id'),
            patch.object(backend, 'gtk_input_resize'),
            patch.object(backend, 'gtk_backend_set_window_blur') as set_blur,
            patch.object(backend, 'gtk_backend_clear_window_blur') as clear_blur,
        ):
            window._window_realized(window.window)
            set_blur.assert_not_called()
            window.bind(1)
            set_blur.assert_called_once_with(1, window.window.__gpointer__, 20)
            set_blur.reset_mock()
            window._area_resized(window.gl_area, 800, 600)
            set_blur.assert_called_once_with(1, window.window.__gpointer__, 20)
            window._window_unrealized(window.window)
            clear_blur.assert_called_once_with(1)
            set_blur.reset_mock()
            window._window_realized(window.window)
            set_blur.assert_called_once_with(1, window.window.__gpointer__, 20)

    def test_gtk_blur_rounded_region(self):
        from kitty.fast_data_types import gtk_backend_get_window_blur_region, gtk_backend_has_wayland_blur

        if not gtk_backend_has_wayland_blur() or not any(os.environ.get(k) for k in ('DISPLAY', 'WAYLAND_DISPLAY')):
            self.skipTest('GTK Wayland blur support and a display server are required')
        backend = self.backend
        warnings.filterwarnings('ignore', message=r'.*Gtk\..*is deprecated', category=DeprecationWarning)
        backend.initialize_gtk()
        window = backend.Gtk.Window()
        window.set_default_size(160, 120)
        provider = backend.Gtk.CssProvider()
        context = window.get_style_context()
        context.add_provider(provider, backend.Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        window.present()
        self.addCleanup(window.destroy)
        main_context = backend.GLib.MainContext.default()

        def region_for(radius, size=(160, 120)):
            window.set_default_size(*size)
            provider.load_from_data(
                f"""
                window {{
                    background: transparent;
                    border-radius: {radius};
                    box-shadow: 0 0 8px 2px black;
                    border: none;
                }}
            """.encode()
            )
            # Wait for CSS and allocation to reach the same state as a frame.
            for _ in range(5):
                while main_context.pending():
                    main_context.iteration(False)
                time.sleep(0.02)
            rects = gtk_backend_get_window_blur_region(window.__gpointer__)
            return {(x + dx, y + dy) for x, y, w, h in rects for dx in range(w) for dy in range(h)}

        for size in ((160, 120), (240, 180), (30, 24)):
            with self.subTest(size=size):
                square = region_for('0', size)
                rounded = region_for('12px', size)
                self.assertTrue(rounded < square)
                left, top = min(x for x, _ in square), min(y for _, y in square)
                right, bottom = max(x for x, _ in square), max(y for _, y in square)
                for corner in ((left, top), (right, top), (left, bottom), (right, bottom)):
                    self.assertNotIn(corner, rounded)
                center = ((left + right) // 2, (top + bottom) // 2)
                self.assertTrue(center in rounded)
                if size[1] > 24:
                    self.assertTrue((left, center[1]) in rounded)
                self.assertTrue((center[0], top) in rounded)
                self.ae(region_for('0', size), square)
        square = region_for('0')
        asymmetric = region_for('16px 0 0 0')
        left, top = min(x for x, _ in square), min(y for _, y in square)
        right, bottom = max(x for x, _ in square), max(y for _, y in square)
        self.assertNotIn((left, top), asymmetric)
        for corner in ((right, top), (left, bottom), (right, bottom)):
            self.assertIn(corner, asymmetric)

    def test_gtk_realization_wait(self):
        backend = self.backend
        for present in (False, True):
            with self.subTest(present=present):
                window = backend.GtkKittyWindow.__new__(backend.GtkKittyWindow)
                window.window, window.gl_area = Mock(), Mock()
                window.gl_area.get_realized.side_effect = (False, True, True)
                window.gl_area.get_width.side_effect = (0, 640)
                window.gl_area.get_height.return_value = 480
                window.gl_area.get_error.return_value = None
                context = Mock()
                with (
                    patch.object(backend.GLib.MainContext, 'default', return_value=context),
                    patch.object(backend.GLib, 'timeout_add', return_value=42),
                    patch.object(backend.GLib, 'source_remove') as remove,
                    patch.object(backend, 'gtk_backend_activate') as activate,
                ):
                    window.realize_gl_area(present)
                self.ae(context.iteration.call_args_list, [call(True), call(True)])
                remove.assert_called_once_with(42)
                window.gl_area.make_current.assert_called_once_with()
                if present:
                    activate.assert_called_once_with()
                    window.window.present.assert_called_once_with()
                    window.gl_area.grab_focus.assert_called_once_with()
                else:
                    activate.assert_not_called()
                    window.window.realize.assert_called_once_with()
                    window.window.set_visible.assert_called_once_with(False)

    def test_gtk_realization_failure(self):
        backend = self.backend
        for failure in ('timeout', 'gl-error'):
            with self.subTest(failure=failure):
                window = backend.GtkKittyWindow.__new__(backend.GtkKittyWindow)
                window.window, window.gl_area = Mock(), Mock()
                window.gl_area.get_realized.return_value = failure != 'timeout'
                window.gl_area.get_width.return_value = 640
                window.gl_area.get_height.return_value = 480
                window.gl_area.get_error.return_value = SimpleNamespace(message='GL failed')
                context = Mock()
                with (
                    patch.object(backend.GLib.MainContext, 'default', return_value=context),
                    patch.object(backend.GLib, 'timeout_add', return_value=42) as add_timeout,
                    patch.object(backend.GLib, 'source_remove') as remove,
                    patch.object(backend, 'gtk_backend_activate'),
                ):
                    context.iteration.side_effect = lambda block: add_timeout.call_args.args[1]()
                    message = 'Timed out waiting' if failure == 'timeout' else 'GL failed'
                    with self.assertRaisesRegex(RuntimeError, message):
                        window.realize_gl_area()
                remove.assert_called_once_with(42)

    def test_gtk_forwards_right_click(self):
        backend = self.backend
        window = backend.GtkKittyWindow.__new__(backend.GtkKittyWindow)
        window.os_window_id = 1
        window.gl_area = Mock()
        gesture = Mock()
        gesture.get_current_button.return_value = 3
        gesture.get_current_event_state.return_value = backend.Gdk.ModifierType.SHIFT_MASK
        with patch.object(backend, 'gtk_input_mouse_button') as mouse_button:
            window._pointer_pressed(gesture, 1, 10, 20)
            window._pointer_released(gesture, 1, 10, 20)
        self.ae(
            mouse_button.call_args_list,
            [
                call(1, backend.GLFW_MOUSE_BUTTON_2, backend.GLFW_PRESS, backend.GLFW_MOD_SHIFT, 10, 20),
                call(1, backend.GLFW_MOUSE_BUTTON_2, backend.GLFW_RELEASE, backend.GLFW_MOD_SHIFT, 10, 20),
            ],
        )
        window.gl_area.grab_focus.assert_called_once_with()

    def test_gtk_scrollbar_sync_after_snapshot(self):
        backend = self.backend
        window = backend.GtkKittyWindow.__new__(backend.GtkKittyWindow)
        window.events = SimpleNamespace(render=Mock(return_value=True))
        window._scrollbar_sync_source = 0
        window._sync_scrollbar = Mock()
        window._apply_wayland_blur = Mock()

        # GTK must finish snapshotting before scrollbar changes invalidate its
        # allocation. Multiple renders should share a single pending update.
        self.assertTrue(window._area_rendered(None, None))
        source = window._scrollbar_sync_source
        self.assertGreater(source, 0)
        self.assertTrue(window._area_rendered(None, None))
        self.ae(window._scrollbar_sync_source, source)
        window._sync_scrollbar.assert_not_called()
        window._apply_wayland_blur.assert_not_called()
        context = backend.GLib.MainContext.default()
        while window._scrollbar_sync_source:
            context.iteration(True)
        window._sync_scrollbar.assert_called_once_with()
        window._apply_wayland_blur.assert_called_once_with()
        self.ae(window._scrollbar_sync_source, 0)

    def test_gtk_scrollbar_sync_cancelled_on_close(self):
        backend = self.backend
        window = backend.GtkKittyWindow.__new__(backend.GtkKittyWindow)
        window.events = SimpleNamespace(render=Mock(return_value=True), bind=Mock())
        window.window = Mock()
        window.os_window_id = 0
        window._scrollbar_sync_source = 0
        window._sync_scrollbar = Mock()

        window._area_rendered(None, None)
        source = window._scrollbar_sync_source
        window.close()
        self.ae(window._scrollbar_sync_source, 0)
        self.assertIsNone(backend.GLib.MainContext.default().find_source_by_id(source))
        window._sync_scrollbar.assert_not_called()
        window.window.close.assert_called_once_with()

    def test_gtk_opaque_background_srgb(self):
        from kitty.constants import is_macos, kitty_exe
        from kitty.fast_data_types import gtk_backend_available

        wayland_display = os.environ.get('WAYLAND_DISPLAY', '')
        desktops = {x.strip().upper() for x in os.environ.get('XDG_CURRENT_DESKTOP', '').split(':')}
        if is_macos or not gtk_backend_available() or not wayland_display or not any('GNOME' in x for x in desktops):
            self.skipTest('GTK backend and GNOME Wayland session are required')
        env = os.environ.copy()
        if not os.path.isabs(wayland_display):
            candidate = os.path.join(env.get('XDG_RUNTIME_DIR', ''), wayland_display)
            if not os.path.exists(candidate):
                fallback = f'/run/user/{os.getuid()}/{wayland_display}'
                if os.path.exists(fallback):
                    env['WAYLAND_DISPLAY'] = fallback
                else:
                    self.skipTest('Wayland display socket is unreachable')
        elif not os.path.exists(wayland_display):
            self.skipTest('Wayland display socket is unreachable')
        code = r"""
import sys
import warnings
warnings.filterwarnings('ignore', message=r'.*Gtk\..*is deprecated', category=DeprecationWarning)
warnings.filterwarnings('ignore', message=r"'asyncio\..*' is deprecated", category=DeprecationWarning)
sys.kitty_run_data.pop('cli_flags', None)
from kitty.boss import Boss
Boss._orig_start = Boss.start
def hooked_start(self, *a, **kw):
    from kitty.boss import Boss
    from kitty.fast_data_types import add_timer, request_callback_with_thumbnail, current_os_window
    Boss._orig_start(self, *a, **kw)
    def req(_tid):
        request_callback_with_thumbnail('_test_thumb', current_os_window(), 0, False, 1.0, 300, True)
    def on_thumb(self_boss, os_wid, wid, pixels, w, h):
        mid = ((h // 2) * w + (w // 2)) * 4
        print(f'PIXELS {tuple(pixels[0:4])!r} {tuple(pixels[mid:mid+4])!r}', flush=True)
        self_boss.quit()
    Boss._test_thumb = on_thumb
    add_timer(req, 0.5, False)
    add_timer(lambda tid: (print('TIMEOUT', flush=True), self.quit()), 5.0, False)
Boss.start = hooked_start
from kitty.main import main
sys.argv = [
    'kitty', '--config=NONE', '-o', 'confirm_os_window_close=0',
    '-o', 'background=#3b82f6', '-o', 'background_opacity=1',
    '-o', 'linux_use_gtk_window=yes', '--hold', 'true',
]
main()
"""
        result = subprocess.run([kitty_exe(), '+runpy', code], capture_output=True, text=True, env=env, timeout=15)
        self.ae(result.returncode, 0, result.stderr)
        lines = [line for line in result.stdout.splitlines() if line.startswith('PIXELS ')]
        self.ae(len(lines), 1, f'stdout={result.stdout!r} stderr={result.stderr!r}')
        import ast

        corner, center = ast.literal_eval('(' + lines[0][7:].replace(') (', '), (') + ')')
        for px in (corner, center):
            self.ae(px[3], 255, px)
            for actual, expected in zip(px[:3], (59, 130, 246)):
                self.assertLessEqual(abs(actual - expected), 2, px)
