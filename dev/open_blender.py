# SPDX-License-Identifier: GPL-3.0-or-later
"""Development launcher: enable the add-on from this checkout, point it at the local worker environments,
and open the Newton tab. Run through dev/open_blender.sh."""

import pathlib
import sys

import addon_utils
import bpy

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "addon"))
addon_utils.enable("newton_blender", default_set=True)
p = bpy.context.preferences.addons["newton_blender"].preferences
p.repo_root = str(REPO)
for attr, rel in (
    ("python_nedo_metal", "spikes/nedo_metal/vendor/.venv/bin/python"),
    ("python_newton_vbd", "spikes/phase0/metal/.venv/bin/python"),
):
    path = REPO / rel
    if path.exists():
        setattr(p, attr, str(path))


def show_newton_tab():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.spaces.active.show_region_ui = True
                for region in area.regions:
                    if region.type == "UI":
                        try:
                            region.active_panel_category = "Newton"
                        except (AttributeError, TypeError):
                            pass
    return None


bpy.app.timers.register(show_newton_tab, first_interval=0.5)
