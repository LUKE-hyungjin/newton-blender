import sys, pathlib, time
sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / ".blender_site"))
t = time.perf_counter()
import numpy, warp as wp, newton
wp.init()
print("RESULT python", sys.version.split()[0], "numpy", numpy.__version__, numpy.__file__)
print("RESULT warp", wp.__version__, "newton", newton.__version__, "devices", [str(d) for d in wp.get_devices()])
print("RESULT import_s", round(time.perf_counter() - t, 2))
