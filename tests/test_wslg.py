# SPDX-License-Identifier: GPL-3.0-or-later
"""Run without Android, libgbinder, D-Bus or real device mounts."""

import importlib.util
import os
from pathlib import Path
import socket
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / (name.replace(".", "/") + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class WSLgTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.runtime = self.root / "user"
        self.runtime.mkdir()
        self.session = dict(xdg_runtime_dir=str(self.runtime), wayland_display="wayland-0",
                            pulse_runtime_path=str(self.runtime / "pulse"), waydroid_data=str(self.root / "data"))
        self.wslg = load("tools.helpers.wslg")
        self.wslg.DISPLAY = self.root / "wayland-0"
        self.wslg.PULSE = self.root / "PulseServer"
        self.cfg = {"waydroid": {}, "properties": {}}
        self.args = SimpleNamespace(work=str(self.root), vendor_type="MAINLINE", images_path="/img",
                                    action="app", subaction="launch")
        modules = {name: ModuleType(name) for name in (
            "tools", "tools.config", "tools.helpers", "tools.helpers.props", "tools.helpers.run",
            "tools.helpers.ipc", "gbinder", "dbus", "dbus.service", "dbus.exceptions", "gi", "gi.repository")}
        for name, mod in modules.items():
            parent, _, attr = name.rpartition(".")
            if parent:
                setattr(modules[parent], attr, mod)
        tools = self.tools = modules["tools"]
        tools.config.load = lambda args: self.cfg
        tools.config.defaults = {"preinstalled_images_paths": ["/img"], "lxc": "/tmp/lxc",
                                 "container_xdg_runtime_dir": "/run/xdg", "container_wayland_display": "wayland-0",
                                 "container_pulse_runtime_path": "/run/xdg/pulse"}
        tools.config.version = "test"
        tools.config.session_defaults = self.session
        tools.helpers.props.host_get = lambda *_: ""
        tools.helpers.props.host_list = lambda *_: {}
        tools.helpers.run.user = Mock()
        tools.helpers.wslg = self.wslg
        tools.services = Mock()
        tools.helpers.ipc.DBusContainerService = Mock()
        modules["gi.repository"].GLib = Mock()
        dbus = modules["dbus"]
        dbus.SessionBus = Mock()
        dbus.service.Object = object
        dbus.service.BusName = Mock()
        dbus.service.method = lambda *a, **kw: lambda f: f
        with patch.dict(sys.modules, modules):
            self.gpu = tools.helpers.gpu = load("tools.helpers.gpu")
            self.lxc = load("tools.helpers.lxc")
            self.manager = load("tools.actions.session_manager")
        self.manager.service = Mock()

    def bind(self, path):
        path.parent.mkdir(exist_ok=True)
        try:
            sock = socket.socket(socket.AF_UNIX)
        except PermissionError:
            # Hosts restricting AF_UNIX can still exercise path and mount selection.
            path.touch()
            probe = patch.object(Path, "is_socket", Path.is_file)
            probe.start()
            self.addCleanup(probe.stop)
            return
        self.addCleanup(sock.close)
        sock.bind(str(path))

    def launch(self, action):
        self.args.action = action
        self.manager.start(self.args, background=False)
        return self.tools.helpers.ipc.DBusContainerService.return_value.Start.call_args[0][0]

    def test_direct_app_and_full_ui(self):
        self.bind(self.wslg.DISPLAY)
        self.bind(self.wslg.PULSE)
        launched = self.launch("app")
        self.assertEqual(launched["background_start"], "true")
        self.assertEqual(launched["wayland_display"], str(self.wslg.DISPLAY))
        self.assertEqual(self.launch("show-full-ui")["background_start"], "false")
        self.lxc.generate_session_lxc_config(self.args, launched)
        mounts = (self.root / "config_session").read_text()
        self.assertIn(str(self.wslg.PULSE) + " run/xdg/pulse/native ", mounts)
        self.assertIn(str(self.wslg.DISPLAY) + " run/xdg/wayland-0 ", mounts)
        self.assertNotIn("/virgl", mounts)
        self.assertEqual(self.session["wayland_display"], "wayland-0")

    def test_keep_working_projection_and_audio(self):
        self.bind(self.wslg.DISPLAY)
        self.bind(self.wslg.PULSE)
        (self.runtime / "wayland-0").symlink_to(self.wslg.DISPLAY)
        native = self.runtime / "pulse/native"
        self.bind(native)
        self.assertEqual(self.launch("app")["wayland_display"], "wayland-0")
        self.assertEqual(self.wslg.pulse_socket(self.session, self.wslg.DISPLAY), str(native))
        self.session["pulse_runtime_path"] = "/custom"
        self.assertEqual(self.wslg.pulse_socket(self.session, self.wslg.DISPLAY), "/custom/native")

    def test_nested_and_explicit_displays(self):
        self.bind(self.wslg.DISPLAY)
        self.bind(self.wslg.PULSE)
        nested = self.runtime / "wayland-0"
        self.bind(nested)
        self.assertEqual(self.launch("app")["background_start"], "false")
        self.assertNotEqual(self.wslg.pulse_socket(self.session, nested), str(self.wslg.PULSE))
        self.session["wayland_display"] = "wayland-7"
        self.assertFalse(self.wslg.prepare_display(self.session))
        self.assertEqual(self.session["wayland_display"], "wayland-7")

    def gpu_props(self, drivers, dxg=True):
        paths = {"/dev/dri/" + key: value for key, value in drivers.items()}
        with patch.object(self.gpu, "getKernelDriver", side_effect=lambda _, dev: drivers[dev]), \
                patch.object(self.gpu, "getCardFromRender", return_value=""), \
                patch.object(self.gpu.glob, "glob", return_value=list(paths)), \
                patch.object(os.path, "exists", side_effect=lambda path: path in paths or (dxg and path == "/dev/dxg")), \
                patch.object(os.path, "realpath", return_value="/sys/devices/faux/vgem"):
            self.lxc.make_base_props(self.args)
        return dict(s.split("=", 1) for s in (self.root / "waydroid_base.prop").read_text().splitlines())

    def test_vgem_uses_software_and_respects_property_override(self):
        for driver in ("faux_driver", "vgem"):
            props = self.gpu_props({"renderD128": driver})
            self.assertEqual(props["ro.hardware.gralloc"], "default")
            self.assertEqual(props["ro.hardware.egl"], "swiftshader")
            self.assertNotIn("gralloc.gbm.device", props)
        self.cfg["properties"]["ro.hardware.egl"] = "angle"
        self.assertEqual(self.gpu_props({"renderD128": "vgem"})["ro.hardware.egl"], "angle")

    def test_real_gpu_explicit_node_and_non_wsl(self):
        drivers = {"renderD128": "faux_driver", "renderD129": "amdgpu"}
        props = self.gpu_props(drivers)
        self.assertEqual(props["gralloc.gbm.device"], "/dev/dri/renderD129")
        self.assertEqual(props["ro.hardware.vulkan"], "radeon")
        self.assertEqual(self.gpu_props(drivers, dxg=False)["gralloc.gbm.device"], "/dev/dri/renderD128")
        self.cfg["waydroid"]["drm_device"] = "/dev/dri/renderD128"
        self.assertEqual(self.gpu_props(drivers)["gralloc.gbm.device"], "/dev/dri/renderD128")

    def test_other_faux_device_is_preserved(self):
        with patch.object(os.path, "realpath", return_value="/sys/devices/faux/other"):
            self.assertFalse(self.wslg.is_vgem("renderD128", "faux_driver"))
