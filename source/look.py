"""python look.py 1.5,3.3,...: film single moments and put them on one sheet, look.jpg"""
import glob, os, shutil, subprocess, sys

shutil.rmtree("look", ignore_errors=True)
subprocess.run(["node", "shoot-one.mjs", "10", "0", "22", "look"], env=dict(os.environ, ONLY=sys.argv[1]), stdin=subprocess.DEVNULL, check=True)
files = sorted(glob.glob("look/*.jpg"))
inputs = [x for f in files for x in ("-i", f)]
layout = "|".join(f"{(i % 2) * 1280}_{(i // 2) * 640}" for i in range(len(files)))
graph = f"xstack=inputs={len(files)}:layout={layout}:fill=black,scale=1800:-1" if len(files) > 1 else "scale=1280:-1"
subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", graph, "-frames:v", "1", "look.jpg"], stdin=subprocess.DEVNULL, check=True)
for d in glob.glob("chrome-*"):
    shutil.rmtree(d, ignore_errors=True)
print(len(files), "moments on look.jpg")
