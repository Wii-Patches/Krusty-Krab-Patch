"""Runs INSIDE the scripting Dolphin (felk-riftwii harness).

Drives controllers through every button, stick and gesture and compares what the GAME receives (its own KPADRead sample
buffer for that channel, after the patch's hooks ran) with what the patch is specified to produce.

Environment
  KK_OUT            result file (set by kk_run.py)
  KK_CHANS          comma list `channel:mode`, channel 0..3, e.g. `0:gc,1:cc,2:nk`   (default `0:$KK_MODE`)
                      gc  GameCube pad on SI port channel+1, no Wii Remote in that slot
                      cc  emulated Wii Remote with a Classic Controller in slot channel+1
                      nk  emulated Wii Remote with a Nunchuk (the unpatched path: must be left alone)
  KK_KBUF / KK_PAD  hex, the game's KPADRead buffers / pad records for this release
  KK_WRITES         optional: apply the patch from this JSON to an unpatched image (writes.py)
Each step logs a line `STEP ...  OK|FAIL`; the run ends with `RESULT pass=N fail=M` and `DONE` (or `FAIL ...`).
"""

import json
import os
import struct

from dolphin import controller, event, memory

OUT = os.environ["KK_OUT"]
CHANS = []
for _item in (os.environ.get("KK_CHANS") or "0:" + os.environ.get("KK_MODE", "gc")).split(","):
    _c, _m = _item.split(":")
    CHANS.append((int(_c), _m))
KBUF = int(os.environ["KK_KBUF"], 16)
PAD = int(os.environ["KK_PAD"], 16)
STATE = 0x80005C00  # the patch's own variable block (the same in every release)

# Wii Remote button bits as KPAD reports them
UP, DOWN, LEFT, RIGHT = 0x0008, 0x0004, 0x0001, 0x0002
PLUS, MINUS, HOME = 0x0010, 0x1000, 0x8000
ONE_, TWO_, B_, A_ = 0x0200, 0x0100, 0x0400, 0x0800
Z_, C_ = 0x2000, 0x4000

HOLD_FRAMES = 30
GAP_FRAMES = 20
EXPECT_MODE = {"gc": 2, "cc": 1, "nk": 0}  # the patch's per-channel verdict at STATE+0x28
passed = failed = 0


def log(msg):
    with open(OUT, "a") as f:
        f.write(msg + "\n")


def rd(addr, n):
    return bytes(memory.read_u8(addr + i) for i in range(n))


def sample(chan):
    k = rd(KBUF + chan * 1360, 0x88)
    hold, trig, rel = struct.unpack(">III", k[:12])
    return dict(
        hold=hold & 0xFFFF,
        trig=trig & 0xFFFF,
        rel=rel & 0xFFFF,
        acc=struct.unpack(">fff", k[0x0C:0x18]),
        accv=struct.unpack(">f", k[0x18:0x1C])[0],
        ktype=struct.unpack(">i", k[0x5C:0x60])[0],
        fstk=struct.unpack(">ff", k[0x60:0x68]),
        facc=struct.unpack(">fff", k[0x68:0x74]),
        faccv=struct.unpack(">f", k[0x74:0x78])[0],
    )


def padrec(chan):
    r = rd(PAD + chan * 184, 184)
    return dict(
        dev=struct.unpack(">I", r[108:112])[0],
        active=struct.unpack(">I", r[112:116])[0],
        count=struct.unpack(">I", r[164:168])[0],
    )


def state():
    w = [memory.read_u32(STATE + 4 * i) for i in range(14)]
    steer = []
    for c in range(4):
        sx = struct.unpack(">i", struct.pack(">I", memory.read_u32(STATE + 0x38 + 32 * c + 24)))[0]
        sy = struct.unpack(">i", struct.pack(">I", memory.read_u32(STATE + 0x38 + 32 * c + 28)))[0]
        steer.append((sx, sy))
    return dict(poll_tb=w[9], mode=w[10:14], steer=steer)


NEUTRAL = {
    "gc": {},
    "cc": {"LeftStickX": 0.0, "LeftStickY": 0.0, "RightStickX": 0.0, "RightStickY": 0.0},
    "nk": {"remote": {}, "nunchuk": {"StickX": 0.0, "StickY": 0.0}},
}


def apply(active=None, inp=None):
    """Set every plugged-in controller for this frame (an override only holds for one frame):
    `inp` on channel `active`, neutral on the others."""
    for c, m in CHANS:
        d = inp if c == active else NEUTRAL[m]
        if m == "gc":
            controller.set_gc_buttons(c, d)
        elif m == "cc":
            controller.set_wii_classic_buttons(c, d)
        else:
            controller.set_wiimote_buttons(c, d.get("remote", {}))
            controller.set_wii_nunchuk_buttons(c, d.get("nunchuk", {}))


async def hold(chan, inp, frames):
    """Hold `inp` on `chan` for `frames` frames; return (last sample, peaks of |acc| and |nunchuk acc| over the hold)."""
    pk_w = pk_n = 0.0
    s = None
    for _ in range(frames):
        apply(chan, inp)
        await event.frameadvance()
        s = sample(chan)
        pk_w = max(pk_w, max(abs(v) for v in s["acc"]))
        pk_n = max(pk_n, max(abs(v) for v in s["facc"]))
    return s, pk_w, pk_n


async def step(chan, mode, name, inp, want_hold, want_stick=None, gesture=None):
    """gesture: None, 'wii' (Wii Remote accelerometer must swing), 'nun' (Nunchuk accelerometer must swing)."""
    global passed, failed
    s, pk_w, pk_n = await hold(chan, inp, HOLD_FRAMES)
    ok = s["hold"] == want_hold
    why = []
    if not ok:
        why.append("hold %04x != %04x" % (s["hold"], want_hold))
    if mode != "nk" or want_stick is not None:
        if s["ktype"] != 1:
            ok = False
            why.append("type %d != 1" % s["ktype"])
    if want_stick is not None:
        sx, sy = want_stick
        if abs(s["fstk"][0] - sx) > 0.12 or abs(s["fstk"][1] - sy) > 0.12:
            ok = False
            why.append("stick (%.2f,%.2f) != (%.1f,%.1f)" % (s["fstk"][0], s["fstk"][1], sx, sy))
    if gesture == "wii" and pk_w < 2.0:
        ok = False
        why.append("no Wii Remote swing (peak %.2f g)" % pk_w)
    if gesture == "nun" and pk_n < 2.0:
        ok = False
        why.append("no Nunchuk shake (peak %.2f g)" % pk_n)
    if gesture is None and (pk_w > 1.6 or pk_n > 1.6):
        ok = False
        why.append("unexpected motion (peaks %.2f / %.2f g)" % (pk_w, pk_n))
    if ok:
        passed += 1
    else:
        failed += 1
    log(
        "STEP ch%d %s %-14s hold=%04x type=%d stick=(%+.2f,%+.2f) peak(w,n)=(%.1f,%.1f) %s %s"
        % (
            chan,
            mode,
            name,
            s["hold"],
            s["ktype"],
            s["fstk"][0],
            s["fstk"][1],
            pk_w,
            pk_n,
            "OK" if ok else "FAIL",
            "; ".join(why),
        )
    )
    await hold(chan, NEUTRAL[mode], GAP_FRAMES)


# ---------------------------------------------------------------------------------------------------- the tables
def steps(mode):
    if mode == "gc":
        return [
            ("idle", {}, 0),
            ("A", {"A": True}, A_),
            ("B", {"B": True}, B_),
            ("X(C)", {"X": True}, C_),
            ("Z", {"Z": True}, Z_),
            ("Start(+)", {"Start": True}, PLUS),
            ("Y(swing)", {"Y": True}, 0, None, "wii"),
            ("L(shake)", {"L": True}, 0, None, "nun"),
            ("R(thrust)", {"R": True}, 0, None, "wii"),
            ("Dpad up", {"Up": True}, UP),
            ("Dpad down", {"Down": True}, DOWN),
            ("Dpad left", {"Left": True}, LEFT),
            ("Dpad right", {"Right": True}, RIGHT),
            ("Cstick down(-)", {"CStickY": -1.0}, MINUS),
            ("Cstick up(2)", {"CStickY": 1.0}, TWO_),
            ("L+R+Start", {"L": True, "R": True, "Start": True}, HOME),
            ("stick right", {"StickX": 1.0}, 0, (1.0, 0.0)),
            ("stick left", {"StickX": -1.0}, 0, (-1.0, 0.0)),
            ("stick up", {"StickY": 1.0}, 0, (0.0, 1.0)),
            ("stick down", {"StickY": -1.0}, 0, (0.0, -1.0)),
            ("A + stick", {"A": True, "StickX": 1.0, "StickY": 1.0}, A_, (1.0, 1.0)),
        ]
    if mode == "cc":
        return [
            ("idle", {}, 0),
            ("A", {"A": True}, A_),
            ("B", {"B": True}, B_),
            ("X(C)", {"X": True}, C_),
            ("ZL(Z)", {"ZL": True}, Z_),
            ("ZR(2)", {"ZR": True}, TWO_),
            ("Plus", {"Plus": True}, PLUS),
            ("Minus", {"Minus": True}, MINUS),
            ("Home", {"Home": True}, HOME),
            ("Y(swing)", {"Y": True}, 0, None, "wii"),
            ("L(shake)", {"L": True}, 0, None, "nun"),
            ("R(thrust)", {"R": True}, 0, None, "wii"),
            ("Dpad up", {"Up": True}, UP),
            ("Dpad down", {"Down": True}, DOWN),
            ("Dpad left", {"Left": True}, LEFT),
            ("Dpad right", {"Right": True}, RIGHT),
            ("lstick right", {"LeftStickX": 1.0}, 0, (1.0, 0.0)),
            ("lstick left", {"LeftStickX": -1.0}, 0, (-1.0, 0.0)),
            ("lstick up", {"LeftStickY": 1.0}, 0, (0.0, 1.0)),
            ("lstick down", {"LeftStickY": -1.0}, 0, (0.0, -1.0)),
            # a Classic Controller's stick is round: full diagonal reads 0.71 / 0.71, and that is what must come through
            ("A + lstick", {"A": True, "LeftStickX": 1.0, "LeftStickY": 1.0}, A_, (0.71, 0.71)),
        ]
    # nk: a real Wii Remote and Nunchuk, which the patch must not touch
    return [
        ("idle", {"remote": {}, "nunchuk": {}}, 0),
        ("A", {"remote": {"A": True}}, A_),
        ("B", {"remote": {"B": True}}, B_),
        ("One", {"remote": {"One": True}}, ONE_),
        ("Two", {"remote": {"Two": True}}, TWO_),
        ("Plus", {"remote": {"Plus": True}}, PLUS),
        ("Minus", {"remote": {"Minus": True}}, MINUS),
        ("Home", {"remote": {"Home": True}}, HOME),
        ("Dpad up", {"remote": {"Up": True}}, UP),
        ("Dpad left", {"remote": {"Left": True}}, LEFT),
        ("C", {"nunchuk": {"C": True}}, C_),
        ("Z", {"nunchuk": {"Z": True}}, Z_),
        ("nk stick right", {"nunchuk": {"StickX": 1.0}}, 0, (1.0, 0.0)),
        ("nk stick up", {"nunchuk": {"StickY": 1.0}}, 0, (0.0, 1.0)),
    ]


async def main():
    log("channels %s kbuf=%08x pad=%08x" % (CHANS, KBUF, PAD))
    await event.frameadvance()  # emulated memory does not exist until the first frame
    if os.environ.get("KK_WRITES"):  # an unpatched image: apply the patch from its JSON (see writes.py)
        for addr, hexdata in json.load(open(os.environ["KK_WRITES"])):
            data = bytes.fromhex(hexdata)
            for i in range(0, len(data), 4):
                memory.write_u32(addr + i, int.from_bytes(data[i : i + 4], "big"))
        log("patch applied from %s" % os.environ["KK_WRITES"])
    f = 0
    while memory.read_u32(STATE + 0x24) == 0:  # the patch's poller has not run yet
        await event.frameadvance()
        f += 1
        if f > 5000:
            log("FAIL hook state never came alive (is this a patched image?)")
            return
    log("hook state alive at frame %d" % f)
    # let the game settle past its boot logos; meanwhile watch how steady the patch's per-frame verdict is: `mode`
    # (0 nothing / 1 Classic / 2 GameCube pad) must not flicker, or the game would see the controller come and go
    flick = {c: 0 for c, _m in CHANS}
    counts = {c: {} for c, _m in CHANS}
    for i in range(600):
        apply()
        await event.frameadvance()
        if i >= 120:
            for c, m in CHANS:
                if memory.read_u32(STATE + 0x28 + 4 * c) != EXPECT_MODE[m]:
                    flick[c] += 1
                n = memory.read_u32(PAD + c * 184 + 164)
                counts[c][n] = counts[c].get(n, 0) + 1
    for c, m in CHANS:
        log(
            "settle ch%d %s: frames with mode != %d: %d/480 ; KPAD samples per frame (count: frames): %s"
            % (c, m, EXPECT_MODE[m], flick[c], sorted(counts[c].items()))
        )
    log(
        "devices: "
        + " | ".join(
            "ch%d dev=%d act=%d cnt=%d" % ((c,) + tuple(padrec(c)[k] for k in ("dev", "active", "count")))
            for c in range(4)
        )
    )
    log("state: %s" % state())
    for chan, mode in CHANS:
        for entry in steps(mode):
            name, inp, want = entry[0], entry[1], entry[2]
            stick = entry[3] if len(entry) > 3 else None
            gest = entry[4] if len(entry) > 4 else None
            await step(chan, mode, name, inp, want, stick, gest)
    log("final state: %s" % state())
    log("RESULT chans=%s pass=%d fail=%d" % (CHANS, passed, failed))
    log("DONE")


async def guarded():
    try:
        await main()
    except BaseException:  # a crash must end the run instead of leaving the runner waiting
        import traceback

        log("FAIL " + traceback.format_exc().replace("\n", " | "))


await guarded()
