#!/bin/sh
# Set up newton-blender on an Apple Silicon Mac: the solver environments and the Blender add-on.
# Usage: scripts/setup_mac.sh            (re-running is safe)
set -eu
cd "$(dirname "$0")/.."
ROOT=$(pwd)

NEDO_METAL_REPO=https://github.com/eDeveloperOZ/NeDO-Metal
NEDO_METAL_COMMIT=6322482fb651c9f0c5016c982587b8d3acc442a2
WARP_METAL_WHEEL=https://github.com/innate-inc/warp-metal/releases/download/v1.17.0.3/warp_metal-1.17.0.3-py3-none-macosx_11_0_arm64.whl

[ "$(uname -s)-$(uname -m)" = "Darwin-arm64" ] || { echo "Needs an Apple Silicon Mac"; exit 1; }
command -v uv >/dev/null || { echo "Install uv first: brew install uv"; exit 1; }
command -v git >/dev/null || { echo "Install git first: xcode-select --install"; exit 1; }
mkdir -p .envs

echo "==> NeDO (Apple GPU): NeDO-Metal at ${NEDO_METAL_COMMIT}"
if [ ! -d .envs/nedo-metal/.git ]; then
	git clone --quiet "$NEDO_METAL_REPO" .envs/nedo-metal
fi
git -C .envs/nedo-metal fetch --quiet origin
git -C .envs/nedo-metal checkout --quiet "$NEDO_METAL_COMMIT"
(cd .envs/nedo-metal && uv sync --quiet --locked --python 3.12 --extra garments)

echo "==> Newton 1.8.0 with warp-metal for VBD and XPBD"
[ -x .envs/newton/bin/python ] || uv venv --quiet --python 3.12 .envs/newton
uv pip install --quiet --python .envs/newton/bin/python "newton==1.8.0" "warp-lang==1.17.0" "$WARP_METAL_WHEEL"
SITE=$(.envs/newton/bin/python -c "import newton, pathlib; print(pathlib.Path(newton.__file__).parents[1])")
if patch --dry-run --silent -p1 -d "$SITE" < patches/newton-1.8.0-metal-nextafter.patch >/dev/null 2>&1; then
	patch --silent -p1 -d "$SITE" < patches/newton-1.8.0-metal-nextafter.patch
fi

echo "==> Checking the environments"
.envs/nedo-metal/.venv/bin/python -c "import mlx.core as mx, nedo_metal; print('  NeDO-Metal ok, GPU:', mx.default_device())"
.envs/newton/bin/python -c "import warp as wp, newton; wp.init(); print('  Newton', newton.__version__, 'ok, devices:', [str(d) for d in wp.get_devices()])"

echo "==> Blender add-on"
for dir in "$HOME/Library/Application Support/Blender"/*/; do
	version=$(basename "$dir")
	case "$version" in [0-3].* | 4.[01]) continue ;; esac
	mkdir -p "$dir/extensions/user_default"
	ln -sfn "$ROOT/addon/newton_blender" "$dir/extensions/user_default/newton_blender"
	echo "  linked into Blender $version"
done
for app in ${BLENDER:-/Applications/Blender*.app/Contents/MacOS/Blender}; do
	[ -x "$app" ] || continue
	"$app" -b --python-expr "import addon_utils, bpy; addon_utils.disable('newton_blender', default_set=True); addon_utils.enable('bl_ext.user_default.newton_blender', default_set=True, persistent=True); bpy.ops.wm.save_userpref()" >/dev/null 2>&1 \
		&& echo "  enabled in $app" \
		|| echo "  could not enable in $app; use Edit > Preferences > Add-ons > Newton Blender"
done
echo "Done. In Blender, open the sidebar (N) > Newton tab, or Properties > Physics / Scene."
