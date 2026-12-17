"""Runs INSIDE the scripting Dolphin.  Boot the patched game with ONE controller type, press buttons on a schedule and save
screenshots of what the game shows, so a person (or a model) can see that the game accepts that controller.

Environment:
  KK_OUT, KK_RUN   result file / run folder (set by run.py)
  KK_MODE          gc | cc            which controller is plugged in
  KK_SHOTS         comma list of frame numbers (counted from the patch's hook coming alive) to capture
  KK_PRESS         ';'-separated  frame:Button:frames  e.g. 900:Start:6;1100:A:6   (names as in the scripting API)
  KK_END           frame at which to finish
Needs a real video backend, run.py --video OGL (not Null; Metal and Vulkan crash the scripting build on a screenshot): the
pixels come from the framedrawn event.  KK_WRITES: optional, apply the patch from a JSON to an unpatched image (writes.py).
"""

import json
import os
import struct
import zlib

from dolphin import controller, event, memory

OUT = os.environ["KK_OUT"]
RUN = os.environ["KK_RUN"]
MODE = os.environ["KK_MODE"]
SHOTS = [int(x) for x in os.environ.get("KK_SHOTS", "").split(",") if x]
PRESS = []
for item in os.environ.get("KK_PRESS", "").split(";"):
    if item:
        fr, btn, n = item.split(":")
        PRESS.append((int(fr), btn, int(n)))
END = int(os.environ.get("KK_END", "0")) or (max(SHOTS) + 30 if SHOTS else 1800)
STATE = 0x80005C00


def log(msg):
    with open(OUT, "a") as f:
        f.write(msg + "\n")


def png(path, w, h, data):
    bpp = len(data) // (w * h)
    ct = 2 if bpp == 3 else 6
    rows = b"".join(b"\x00" + bytes(data[y * w * bpp : (y + 1) * w * bpp]) for y in range(h))

    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    with open(path, "wb") as f:
        f.write(
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ct, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 6))
            + chunk(b"IEND", b"")
        )
    return bpp


def pressed(frame):
    return [b for fr, b, n in PRESS if fr <= frame < fr + n]


def apply(frame):
    names = pressed(frame)
    if MODE == "gc":
        controller.set_gc_buttons(0, {n: True for n in names})
    else:
        controller.set_wii_classic_buttons(0, {n: True for n in names})


async def main():
    await event.frameadvance()  # emulated memory does not exist until the first frame
    if os.environ.get("KK_WRITES"):  # an unpatched image: apply the patch from its JSON (writes.py)
        for addr, hexdata in json.load(open(os.environ["KK_WRITES"])):
            data = bytes.fromhex(hexdata)
            for i in range(0, len(data), 4):
                memory.write_u32(addr + i, int.from_bytes(data[i : i + 4], "big"))
    f = 0
    while memory.read_u32(STATE + 0x24) == 0:
        await event.frameadvance()
        f += 1
        if f > 20000:
            log("FAIL hook never came alive")
            return
    log("hook alive after %d frames; shots at %s; presses %s" % (f, SHOTS, PRESS))
    frame = 0
    while frame < END:
        apply(frame)
        await event.frameadvance()
        frame += 1
        if frame in SHOTS:
            w, h, data = await event.framedrawn()
            path = os.path.join(RUN, "shot_%s_%05d.png" % (MODE, frame))
            bpp = png(path, w, h, data)
            log(
                "shot frame %d: %dx%d %d bytes/pixel -> %s | mode=%s"
                % (frame, w, h, bpp, os.path.basename(path), [memory.read_u32(STATE + 0x28 + 4 * i) for i in range(4)])
            )
    log("DONE")


async def guarded():
    try:
        await main()
    except BaseException:  # a crash must end the run instead of leaving the runner waiting
        import traceback

        log("FAIL " + traceback.format_exc().replace("\n", " | "))


await guarded()
