# Waydroid on WSLg

Use this fork in the **user distribution** with a Binder-capable WSL 2 kernel,
systemd, a working WSLg display and the normal Waydroid image. These changes
belong to the host tools. Replacing the WSLg system VHD alone cannot update
the installed Waydroid package.

- With DXG present, automatic graphics selection skips VGEM render nodes,
  including the faux bus device. With only VGEM, Waydroid uses its existing
  default gralloc and SwiftShader path. A usable DRM node still takes priority.
  Explicit DRM device and graphics properties remain authoritative.
- If the default user Wayland socket is missing, Waydroid can select
  `/mnt/wslg/runtime-dir/wayland-0`. An explicit alternate display still wins.
- A direct WSLg session can use `/mnt/wslg/PulseServer` if the standard
  per-user PulseAudio socket is missing. No VirGL socket is shared.
- App and intent cold starts on WSLg use background boot. The user-unlock
  callback launches the requested task. Explicit full UI launches still work.
- The notification bridge uses explicit D-Bus argument types on all desktops.
  It can post and close notifications even when the desktop service returns
  invalid introspection XML. A working notification service is still required.

## Test an installed build

For a new installation use normal Waydroid initialisation. For an existing
installation, save Android work and back up `/var/lib/waydroid/waydroid.cfg`
before regenerating graphics properties. Review previous manual overrides.

```sh
waydroid session stop
sudo waydroid upgrade -o
sudo systemctl restart waydroid-container
sudo grep -E '^(ro.hardware.(gralloc|egl)|gralloc.gbm.device)=' /var/lib/waydroid/waydroid_base.prop
waydroid session start
```

For individual windows, enable Waydroid's persistent multi-window setting once
from another terminal after Android boots. Restart the session for the hardware
composer to read it. To undo, set the same property to false and restart.

```sh
waydroid prop set persist.waydroid.multi_windows true
waydroid session stop
waydroid app launch com.android.settings
```

Verify that Settings opens without the full desktop, then test keyboard focus,
pointer, audio and a second application. Use `waydroid status` to confirm
the display. Save work before stopping a session to switch to nested Weston.
These changes do not provide hardware EGL import for memfd buffers.

Run the isolated host regression suite with
`/usr/bin/python3 -B -m unittest discover -s tests -v`. Install
`python3-dbus` to include the D-Bus wire format checks.
