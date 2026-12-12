"""
jarvis_voice.py - "Hey Jarvis" wake word, speech in and speech out.

    python jarvis_voice.py          voice mode
    python jarvis_voice.py --text   type commands (good for testing)
"""
import os
import queue
import re
import sys
import time
from collections import deque
from pathlib import Path

if sys.stdout is None:        # started hidden with pythonw: write a log instead
    log_dir = Path.home() / ".openjarvis"
    log_dir.mkdir(exist_ok=True)
    sys.stdout = sys.stderr = open(log_dir / "jarvis.log", "a", encoding="utf-8", buffering=1)

import jarvis_actions
import jarvis_brain
import jarvis_hud

RATE = 16000
FRAME = 1280                  # 80 ms, what the wake word model expects
WAKE_SCORE = float(os.environ.get("JARVIS_WAKE_SCORE", "0.5"))
LANGUAGE = os.environ.get("JARVIS_LANGUAGE", "en-IN")
YES = {"yes", "yes please", "yes do it", "do it", "confirm", "yes confirm", "go ahead", "yes send it", "send it"}
STOP = {"stop listening", "exit jarvis", "quit jarvis", "goodbye jarvis", "goodbye"}

text_mode = "--text" in sys.argv
stream = None
threshold = 500.0
reminders = queue.Queue()   # timers fire on another thread; only the main loop may speak


def speak(text):
    if not text:
        return
    print(f"[JARVIS] {text}")
    jarvis_hud.log("jarvis", text)
    jarvis_hud.state["state"] = "speaking"
    if not text_mode:
        try:
            import pyttsx3
            engine = pyttsx3.init()
            engine.say(text)
            engine.runAndWait()
            engine.stop()
        except Exception as e:
            print(f"[speech output] {e}")
        flush()                            # don't hear ourselves


def flush():
    if stream and stream.read_available:
        stream.read(stream.read_available)


def read_frame():
    data, _ = stream.read(FRAME)
    return data[:, 0].copy()


def loudness(frame):
    return float((frame.astype("float32") ** 2).mean() ** 0.5)


def calibrate():
    global threshold
    levels = sorted(loudness(read_frame()) for _ in range(20))
    threshold = max(250.0, levels[len(levels) // 2] * 2.5)


def record(wait=5.0, silence=1.0, longest=15.0):
    """Record one sentence. Returns bytes, or None if nobody spoke."""
    import numpy as np
    jarvis_hud.state["state"] = "listening"
    before, frames, quiet, start = deque(maxlen=4), [], 0.0, time.time()
    while True:
        f = read_frame()
        loud = loudness(f) > threshold
        if not frames:
            before.append(f)
            if loud:
                frames = list(before)
                start = time.time()
            elif time.time() - start > wait:
                return None
            continue
        frames.append(f)
        quiet = 0.0 if loud else quiet + FRAME / RATE
        if quiet >= silence or time.time() - start > longest:
            return np.concatenate(frames).tobytes()


def transcribe(audio):
    """Speech to text using Google's free web service (needs internet)."""
    import speech_recognition as sr
    jarvis_hud.state["state"] = "recognizing"
    if not audio:
        return ""
    try:
        return sr.Recognizer().recognize_google(sr.AudioData(audio, RATE, 2), language=LANGUAGE)
    except sr.UnknownValueError:
        return ""
    except sr.RequestError as e:
        print(f"[speech service] {e}")
        speak("I can't reach the speech service. Check the internet.")
        return ""


def ask_yes_no(question):
    speak(question + " Say yes to continue.")
    if text_mode:
        return input("yes/no> ").strip().lower() in YES
    answer = transcribe(record(wait=6)).lower().strip(" .!")
    print(f"You said: {answer}")
    return answer in YES                    # anything else means no


def handle(command):
    """Run one command. Returns False when Jarvis should stop."""
    command = re.sub(r"^\W*((hey|ok|okay)\s+)?jarvis\b[\s,.]*", "", command, flags=re.I).strip()
    if not command:
        return True
    print(f"You: {command}")
    jarvis_hud.log("you", command)
    jarvis_hud.state.update(last_you=command, state="thinking")
    if command.lower().strip(" .!") in STOP:
        speak("Goodbye.")
        return False
    speak(jarvis_brain.think(command))
    jarvis_hud.state["tools"] += 1
    return True


def voice_loop():
    global stream
    import numpy as np
    import openwakeword
    import sounddevice as sd
    from openwakeword.model import Model

    openwakeword.utils.download_models()          # first run only
    model = Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")

    with sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=FRAME) as s:
        stream = s
        calibrate()
        speak("Jarvis is ready.")
        jarvis_hud.state["state"] = "listening"
        while True:
            while not reminders.empty():
                speak(reminders.get())
            scores = model.predict(read_frame())
            if max(scores.values()) < WAKE_SCORE:
                continue
            try:
                import winsound
                winsound.Beep(1200, 120)
            except Exception:
                pass
            command = transcribe(record(wait=4))
            if not re.sub(r"(?i)\b(hey|ok|okay|jarvis)\b|\W", "", command):
                command = transcribe(record(wait=5))     # "Hey Jarvis" ... pause ... command
            if command and not handle(command):
                return
            # Clear the wake word model so it doesn't trigger twice.
            for _ in range(25):
                model.predict(np.zeros(FRAME, dtype=np.int16))
            flush()
            jarvis_hud.state["state"] = "listening"


def main():
    jarvis_actions.confirm = ask_yes_no
    jarvis_actions.notify = speak if text_mode else reminders.put
    jarvis_hud.start()
    if not text_mode:
        return voice_loop()
    print("Text mode. Type a command, or 'goodbye'.")
    while True:
        try:
            if not handle(input("> ")):
                break
        except (EOFError, KeyboardInterrupt):
            break


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
