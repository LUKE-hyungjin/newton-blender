# SPDX-License-Identifier: Apache-2.0
"""Install the add-on into one Blender. The setup scripts run it twice per Blender, as two processes, because a
freshly linked extension is only found when Blender starts:

    Blender -b --python-exit-code 1 --python scripts/install_addon.py -- link <repo>/addon/newton_blender
    Blender -b --python-exit-code 1 --python scripts/install_addon.py -- enable [wsl [distro]|native]

Blender itself reports where its user extensions live, so this works before Blender has ever been opened.
Prints one line starting with "newton-blender:" that the setup scripts show.
"""

import os
import pathlib
import sys

import addon_utils
import bpy

MODULE = "bl_ext.user_default.newton_blender"
mode, *args = sys.argv[sys.argv.index("--") + 1 :]
version = bpy.app.version_string


def done(message):
    print(f"newton-blender: {message}", flush=True)
    sys.exit(0)


if bpy.app.version < (4, 2, 0):
    done(f"skipped Blender {version}, which is older than 4.2")

if mode == "link":
    source = pathlib.Path(args[0]).resolve()
    link = pathlib.Path(bpy.utils.user_resource("EXTENSIONS", path="user_default", create=True)) / "newton_blender"
    if link.is_symlink():
        link.unlink()
    elif link.exists():
        try:
            os.rmdir(link)  # a Windows junction from an earlier run (or an empty folder)
        except OSError:
            raise SystemExit(f"{link} is a folder, not a link; remove it and run the setup again") from None
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(source), str(link))
    else:
        link.symlink_to(source, target_is_directory=True)
    done(f"linked into Blender {version}")

if mode == "enable":
    addon_utils.disable("newton_blender", default_set=True)  # the pre-extension add-on name, if left over
    if addon_utils.enable(MODULE, default_set=True, persistent=True) is None:
        raise SystemExit(f"Blender {version} could not load the add-on")
    if args:
        prefs = bpy.context.preferences.addons[MODULE].preferences
        prefs.use_wsl = args[0] == "wsl"
        if prefs.use_wsl and len(args) > 1 and args[1]:
            prefs.wsl_distro = args[1]  # the default distribution may have no bash (Docker Desktop's)
    bpy.ops.wm.save_userpref()
    done(f"enabled in Blender {version}")

raise SystemExit(f"unknown mode {mode!r}")
