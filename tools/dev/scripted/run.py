#!/usr/bin/env python3
"""Boot one disc image in a Python-scripting build of Dolphin, run one in-emulator test script against it, collect the
result and stop the Dolphin this run started.

    run.py --dolphin /path/to/Dolphin --image game.wbfs --script t_input.py --case usa-pad \
           --gc 1 --env KK_CHANS=0:gc --env KK_KBUF=805CDE60 --env KK_PAD=805CDB80

The scripting build is the Felk Python-scripting fork of Dolphin (the `dolphin` module with `event`, `memory` and
`controller`).  Everything the run needs is written into a private user folder, so the user's own Dolphin settings are
never read or touched and several runs can coexist.

The in-emulator script is told where to write by the environment: KK_OUT (result file), KK_RUN (run folder), KK_CASE,
plus every --env.  The run is finished when KK_OUT has a line `DONE` or `FAIL ...`, when the script crashes (its
traceback is in Dolphin's log), when Dolphin exits, or when --timeout seconds have passed.

Wii Remotes: --ext sets what Wii Remote 1 has (absent = no remote at all, none, nunchuk, classic); --wm adds more, as
`slot:ext` pairs.  GameCube pads: --gc lists the ports that get a Standard Controller.
"""

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

DOLPHIN_INI = """[General]
HotkeysRequireFocus = False
[Core]
CPUCore = 4
CPUThread = False
EmulationSpeed = %(speed)s
EnableCheats = %(cheats)s
WiimoteContinuousScanning = False
WiimoteControllerInterface = False
%(sides)s
[Interface]
ConfirmStop = False
UsePanicHandlers = False
OnScreenDisplayMessages = False
[DSP]
Backend = No Audio Output
DSPThread = False
[Analytics]
PermissionAsked = True
Enabled = False
[Input]
BackgroundInput = True
"""

# An emulated Wii Remote.  No inputs are mapped: the script drives the emulated controllers directly.
WIIMOTE = """[Wiimote%(n)d]
Source = %(src)d
Extension = %(ext)s
"""
EXTENSIONS = {"none": "None", "nunchuk": "Nunchuk", "classic": "Classic"}


def write_user(user, gc, wmap, speed):
    """gc: GameCube ports with a pad (1-based); wmap: {Wii Remote slot (1-based): none|nunchuk|classic}."""
    shutil.rmtree(user, ignore_errors=True)
    for d in ("Config", "GameSettings", "Logs", "ScreenShots", "Wii"):
        os.makedirs(os.path.join(user, d), exist_ok=True)
    sides = "".join("SIDevice%d = %d\n" % (i, 6 if (i + 1) in gc else 0) for i in range(4))
    with open(os.path.join(user, "Config", "Dolphin.ini"), "w") as f:
        f.write(DOLPHIN_INI % dict(sides=sides, speed=speed, cheats="False"))
    with open(os.path.join(user, "Config", "GCPadNew.ini"), "w") as f:
        f.write("".join("[GCPad%d]\n" % n for n in (1, 2, 3, 4)))
    wm = ""
    for n in (1, 2, 3, 4):
        if n in wmap:
            wm += WIIMOTE % dict(n=n, src=1, ext=EXTENSIONS[wmap[n]])
        else:
            wm += "[Wiimote%d]\nSource = 0\n" % n
    with open(os.path.join(user, "Config", "WiimoteNew.ini"), "w") as f:
        f.write(wm)
    with open(os.path.join(user, "Config", "GFX.ini"), "w") as f:
        f.write("[Settings]\nShowFPS = False\nInternalResolution = 1\n")
    with open(os.path.join(user, "Config", "Logger.ini"), "w") as f:
        f.write("[Options]\nWriteToFile = True\nVerbosity = 3\n[Logs]\nOSREPORT = True\nSCRIPTING = True\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument(
        "--dolphin", default=os.environ.get("KK_DOLPHIN"), help="the scripting Dolphin executable (or set KK_DOLPHIN)"
    )
    ap.add_argument("--image", required=True)
    ap.add_argument("--case", required=True, help="names the run folder")
    ap.add_argument("--script", required=True, help="the in-emulator test script")
    ap.add_argument("--out", default=os.path.join(REPO, "work", "scripted"), help="parent of the run folders")
    ap.add_argument("--gc", default="1", help='comma list of GameCube ports with a pad ("" for none)')
    ap.add_argument(
        "--ext",
        default="absent",
        choices=["absent"] + sorted(EXTENSIONS),
        help="Wii Remote 1: absent = no remote at all, else an emulated remote with that extension",
    )
    ap.add_argument("--wm", default="", help='more emulated Wii Remotes, "slot:ext,..." e.g. 2:classic,3:nunchuk')
    ap.add_argument("--video", default="Null", help="video backend; screenshots need a real one, e.g. Metal")
    ap.add_argument("--speed", default="0", help="emulation speed, 0 = unlimited")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--env", action="append", default=[], help="KEY=VALUE for the in-emulator script")
    a = ap.parse_args()
    if not a.dolphin or not os.path.exists(a.dolphin):
        sys.exit("need the scripting Dolphin executable: --dolphin PATH or KK_DOLPHIN")

    run = os.path.abspath(os.path.join(a.out, a.case))
    user = os.path.join(run, "user")
    result = os.path.join(run, "result.txt")
    os.makedirs(run, exist_ok=True)
    wmap = {}
    if a.ext != "absent":
        wmap[1] = a.ext
    for item in a.wm.split(","):
        if item:
            slot, ext = item.split(":")
            wmap[int(slot)] = ext
    write_user(user, [int(x) for x in a.gc.split(",") if x], wmap, a.speed)
    if os.path.exists(result):
        os.remove(result)

    env = dict(os.environ)
    env.update(KK_OUT=result, KK_CASE=a.case, KK_RUN=run)
    for kv in a.env:
        k, v = kv.split("=", 1)
        env[k] = v
    logpath = os.path.join(run, "dolphin.stdout")
    log = open(logpath, "w")
    cmd = [a.dolphin, "-u", user, "-b", "-e", a.image, "-v", a.video, "--script=" + os.path.abspath(a.script)]
    # a session of its own, so that stopping the run can never touch any other Dolphin on the machine
    proc = subprocess.Popen(cmd, stdout=log, stderr=log, env=env, cwd=run, start_new_session=True)
    print("started pid %d: %s" % (proc.pid, a.case), flush=True)
    t0 = time.time()
    status = "timeout"
    tick = 0
    while time.time() - t0 < a.timeout:
        time.sleep(1.0)
        tick += 1
        if proc.poll() is not None:
            status = "exited(%s)" % proc.returncode
            break
        try:
            txt = open(result).read()
        except OSError:
            txt = ""
        if "\nDONE" in "\n" + txt or "\nFAIL" in "\n" + txt:
            status = "finished"
            break
        if tick % 5 == 0:  # a script that crashed outside its own handler never writes DONE/FAIL
            try:
                with open(logpath, errors="replace") as lf:
                    if "Script stderr" in lf.read():
                        status = "script-error"
                        break
            except OSError:
                pass
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            proc.wait(15)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(15)
    print("status: %s after %.0fs" % (status, time.time() - t0))
    try:
        print(open(result).read())
    except OSError:
        print("(no result file)")
    sys.exit(0 if status == "finished" else 1)


if __name__ == "__main__":
    main()
