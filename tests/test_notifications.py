# SPDX-License-Identifier: GPL-3.0-or-later
"""Marshal actual notification messages without a live bus or Binder service."""

import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

try:
    import dbus.lowlevel
except ImportError:
    dbus = None


@unittest.skipUnless(dbus, "requires python3-dbus")
class NotificationTest(unittest.TestCase):
    def setUp(self):
        modules = {name: ModuleType(name) for name in (
            "tools", "tools.config", "tools.interfaces", "gi", "gi.repository")}
        notifications = modules["tools.interfaces"].INotifications = Mock(ID_NONE=0)
        modules["gi.repository"].GLib = Mock()
        path = Path(__file__).resolve().parents[1] / "tools/services/notification_manager.py"
        spec = importlib.util.spec_from_file_location("notification_manager", path)
        manager = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, modules):
            spec.loader.exec_module(manager)

        # Run one registration inline and keep the real D-Bus argument types.
        def register(*args):
            manager.stopping = True

        notifications.add_service.side_effect = register
        self.proxy = Mock()
        self.proxy.Notify.return_value = 42
        with patch.object(dbus, "SessionBus") as bus, \
                patch.object(dbus, "Interface", return_value=self.proxy), \
                patch.object(manager.threading, "Thread", side_effect=lambda target: SimpleNamespace(start=target)):
            manager.start(SimpleNamespace(), {})
        bus.return_value.get_object.assert_called_once_with(
            "org.freedesktop.Notifications", "/org/freedesktop/Notifications", introspect=False)
        self.notify, self.close = notifications.add_service.call_args[0][-2:]

    def message(self, method):
        msg = dbus.lowlevel.MethodCallMessage("org.freedesktop.Notifications",
                                             "/org/freedesktop/Notifications",
                                             "org.freedesktop.Notifications", method)
        msg.append(*getattr(self.proxy, method).call_args[0])
        return msg

    def test_empty_actions_and_nullable_text(self):
        self.assertEqual(self.notify(0, None, "com.example", "title", None, [], None,
                                     "", False, -1, False, True, 1), 42)
        msg = self.message("Notify")
        self.assertEqual(msg.get_signature(), "susssasa{sv}i")
        args = msg.get_args_list()
        self.assertEqual(args[4], "")
        self.assertEqual(args[5], [])
        self.assertEqual(args[6]["desktop-entry"], "waydroid.com.example")
        self.assertEqual(args[7], -1)

    def test_action_image_and_close(self):
        action = SimpleNamespace(id="default", label="Open")
        icon = SimpleNamespace(width=1, height=1, rowstride=4, has_alpha=True, data=[0, 10, 55, 255])
        self.notify(42, "App", "com.example", "title", "body", [action], icon,
                    "im.received", False, 1000, False, False, 1)
        msg = self.message("Notify")
        self.assertEqual(msg.get_signature(), "susssasa{sv}i")
        args = msg.get_args_list()
        self.assertEqual(args[5], ["default", "Open"])
        self.assertEqual(args[6]["image-data"][-1], icon.data)
        self.close(42)
        self.assertEqual(self.message("CloseNotification").get_signature(), "u")

    def test_failure_returns_binder_sentinel(self):
        self.proxy.Notify.side_effect = TypeError("cannot marshal")
        with self.assertLogs(level="WARNING"):
            self.assertEqual(self.notify(0, "App", "com.example", "title", "body", [],
                                         None, "", False, 0, False, False, 1), 0)
