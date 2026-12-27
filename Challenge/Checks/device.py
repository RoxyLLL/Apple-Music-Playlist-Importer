import json
import sys

devices = json.load(sys.stdin)["devices"]
for runtime in sorted(devices, reverse=True):
    if ".iOS-27-" in runtime:
        for device in devices[runtime]:
            if device["name"].startswith(sys.argv[1]) and "Duo" not in device["name"]:
                print(device["udid"])
                sys.exit(0)
sys.exit("No matching iOS 27 simulator installed")
