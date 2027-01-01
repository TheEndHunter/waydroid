# SPDX-License-Identifier: GPL-3.0-or-later
"""Recognize WSLg's host sockets without changing the user's environment."""

import os
from pathlib import Path

DISPLAY = Path("/mnt/wslg/runtime-dir/wayland-0")
PULSE = Path("/mnt/wslg/PulseServer")


def is_primary(path):
    try:
        return DISPLAY.is_socket() and path.samefile(DISPLAY)
    except OSError:
        return False


def prepare_display(session):
    """Keep working projections and explicit custom displays, including nested Weston."""
    display = session["wayland_display"]
    path = Path(session["xdg_runtime_dir"]) / display
    if is_primary(path):
        return True
    if display == "wayland-0" and not path.exists() and DISPLAY.is_socket():
        session["wayland_display"] = str(DISPLAY)
        return True
    return False


def pulse_socket(session, wayland):
    runtime = Path(session["xdg_runtime_dir"])
    directory = Path(session["pulse_runtime_path"])
    native = directory / "native"
    # Only substitute the known shared socket for the missing default.
    # Never use an arbitrary PULSE_SERVER value as a container mount source.
    if (directory == runtime / "pulse" and not native.exists()
            and is_primary(Path(wayland)) and PULSE.is_socket()):
        return str(PULSE)
    return str(native)


def is_vgem(dev, driver):
    # Linux moved VGEM to the faux bus. "faux_driver" alone is ambiguous.
    if driver == "vgem":
        return True
    if driver != "faux_driver":
        return False
    device = os.path.realpath("/sys/class/drm/{}/device".format(dev))
    return os.path.basename(device) == "vgem"
