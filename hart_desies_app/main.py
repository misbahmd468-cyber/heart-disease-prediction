import sys
import time
import math
import subprocess
import importlib
from collections import deque

# ---- দরকারি প্যাকেজ নিজে ইনস্টল করে নেবে ----
for _mod, _pkg in [("numpy", "numpy"), ("sounddevice", "sounddevice"),
                   ("comtypes", "comtypes"), ("pycaw", "pycaw")]:
    try:
        importlib.import_module(_mod)
    except ImportError:
        print(f"{_pkg} ইনস্টল হচ্ছে...")
        subprocess.call([sys.executable, "-m", "pip", "install", _pkg])

import numpy as np
import sounddevice as sd
from ctypes import cast, POINTER
from comtypes import CLSCTX_ALL
from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

# ---------------- সেটিং ----------------
CALIBRATE_SEC = 5         # শুরুতে এতক্ষণ শুনে নীরব অবস্থার মান ঠিক করবে
DEADZONE_DB = 6           # নীরব মানের চেয়ে এতটুকু বেশি পর্যন্ত ভলিউম বদলাবে না
FULL_BOOST_DB = 30        # নীরবের চেয়ে এত ডেসিবেল বেশি শব্দে সর্বোচ্চ ভলিউম হবে
RISE_PER_SEC = 0.15       # শব্দ এলে প্রতি সেকেন্ডে সর্বোচ্চ কত দ্রুত বাড়বে (০.১৫ = ১৫%)
FALL_PER_SEC = 0.02       # শব্দ গেলে প্রতি সেকেন্ডে কত ধীরে কমবে (ছোট = আরও ধীরে)
FLOOR_WINDOW_SEC = 120    # নীরব মান ঠিক করতে শেষ এতক্ষণের শব্দ দেখবে
TICK = 0.1


def ask_percent(prompt, default):
    while True:
        raw = input(f"{prompt} [{default}]: ").strip()
        if raw == "":
            return default
        try:
            v = int(raw)
            if 0 <= v <= 100:
                return v
        except ValueError:
            pass
        print("০ থেকে ১০০-র মধ্যে একটি সংখ্যা দিন।")


def get_endpoint():
    dev = AudioUtilities.GetSpeakers()
    if hasattr(dev, "EndpointVolume"):
        return dev.EndpointVolume
    itf = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(itf, POINTER(IAudioEndpointVolume))


state = {"db": -80.0}


def mic_callback(indata, frames, t, status):
    rms = float(np.sqrt(np.mean(indata ** 2)))
    state["db"] = 20 * math.log10(max(rms, 1e-6))


def clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


def main():
    print("=== অটো ভলিউম (বাইরের শব্দ অনুযায়ী) ===")
    normal_pct = ask_percent("স্বাভাবিক ভলিউম কত শতাংশ রাখবেন?", 40)
    max_pct = ask_percent("শব্দ বেশি হলে সর্বোচ্চ কত শতাংশ পর্যন্ত বাড়বে?", 70)
    if max_pct < normal_pct:
        max_pct = normal_pct
    normal = normal_pct / 100
    maximum = max_pct / 100
    span = maximum - normal

    ep = get_endpoint()
    ep.SetMasterVolumeLevelScalar(normal, None)
    print(f"ভলিউম {normal_pct}% এ সেট হলো, সর্বোচ্চ {max_pct}%।")
    print(f"নীরব অবস্থার মান ঠিক করা হচ্ছে ({CALIBRATE_SEC} সেকেন্ড), একটু চুপ থাকুন...")

    history = deque(maxlen=int(FLOOR_WINDOW_SEC / 0.5))
    env = None
    current = normal
    last_hist = 0.0
    start = time.time()

    with sd.InputStream(channels=1, samplerate=16000, callback=mic_callback):
        while True:
            time.sleep(TICK)
            now = time.time()
            db = state["db"]

            # শব্দের স্মুথ মান: হঠাৎ বাড়লে দ্রুত ধরবে, কমলে ধীরে নামবে
            if env is None:
                env = db
            elif db > env:
                env += (db - env) * 0.5
            else:
                env += (db - env) * 0.05

            if now - last_hist >= 0.5:
                history.append(env)
                last_hist = now

            if now - start < CALIBRATE_SEC:
                continue

            # নীরব মান = শেষ কয়েক মিনিটের সবচেয়ে শান্ত অংশ
            floor = float(np.percentile(history, 10))
            over = env - floor - DEADZONE_DB
            frac = clamp(over / FULL_BOOST_DB)
            want = normal + span * frac

            # ধীরে বাড়া-কমা
            if want > current:
                current = min(want, current + RISE_PER_SEC * TICK)
            else:
                current = max(want, current - FALL_PER_SEC * TICK)

            ep.SetMasterVolumeLevelScalar(clamp(current), None)

            print(f"\rশব্দ: {env:6.1f} dB | নীরব: {floor:6.1f} dB | "
                  f"ভলিউম: {int(current * 100):3d}% (স্বাভাবিক {normal_pct}%, সর্বোচ্চ {max_pct}%)   ",
                  end="")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nবন্ধ করা হলো।")