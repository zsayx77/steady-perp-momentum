import os, shutil
src = "/bot/PREDICTED.json" if os.path.exists("/bot/PREDICTED.json") else os.path.join(os.path.dirname(os.path.abspath(__file__)), "PREDICTED.json")
os.makedirs("/output", exist_ok=True)
shutil.copyfile(src, "/output/PREDICTED.json")
