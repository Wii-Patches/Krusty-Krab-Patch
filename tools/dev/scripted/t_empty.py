"""Runs INSIDE the scripting Dolphin (see run.py).  Regression test for a Classic Controller frame without a new sample.

KPADRead returns 0 samples on a frame now and then on a real console (the Bluetooth link is not that regular); Dolphin's
emulated remote always reports 3-4, so the hooks have to be built with -DKK_TEST_EMPTY_EVERY=5, which makes the Classic
path see an empty frame about every fifth frame (see README.md).  The game debounces what WPADProbe reports and parks the
channel for two frames after every change, so the hooks must keep presenting a Nunchuk on those frames: the channel must
stay active and its device type must not change.

Environment: KK_OUT, KK_KBUF, KK_PAD (hex, the game's buffers for this release), KK_WRITES (optional: apply the patch from
this JSON instead of expecting a patched disc, see writes.py).  Wii Remote 1 must be a Classic Controller.
"""
import json
import os

from dolphin import controller, event, memory

OUT = os.environ['KK_OUT']
PAD = int(os.environ['KK_PAD'], 16)
STATE = 0x80005C00
WARM = 60
FRAMES = 900


def log(msg):
    with open(OUT, 'a') as f:
        f.write(msg + '\n')


def padrec(chan=0):
    base = PAD + chan * 184
    return dict(dev=memory.read_u32(base + 108), active=memory.read_u32(base + 112), count=memory.read_u32(base + 164))


async def main():
    await event.frameadvance()                       # emulated memory does not exist until the first frame
    if os.environ.get('KK_WRITES'):
        for addr, hexdata in json.load(open(os.environ['KK_WRITES'])):
            data = bytes.fromhex(hexdata)
            for i in range(0, len(data), 4):
                memory.write_u32(addr + i, int.from_bytes(data[i:i + 4], 'big'))
    f = 0
    while memory.read_u32(STATE + 0x24) == 0:        # the patch's poller has not run yet
        await event.frameadvance()
        f += 1
        if f > 5000:
            log('FAIL hook state never came alive (is this a patched image?)')
            return
    for _ in range(400):                             # past the boot logos and the game's own device debounce
        controller.set_wii_classic_buttons(0, {})
        await event.frameadvance()
    log('device before: %s' % padrec(0))
    n = empty = inactive = mode_off = dev_changes = 0
    last_dev = None
    for i in range(WARM + FRAMES):
        controller.set_wii_classic_buttons(0, {'A': True})
        await event.frameadvance()
        if i < WARM:
            continue
        p = padrec(0)
        n += 1
        empty += p['count'] == 0
        inactive += p['active'] == 0
        mode_off += memory.read_u32(STATE + 0x28) != 1
        dev_changes += last_dev is not None and p['dev'] != last_dev
        last_dev = p['dev']
    log('frames=%d  empty KPAD frames=%d  channel inactive frames=%d  patch mode != Classic frames=%d  device type changes=%d' % (
        n, empty, inactive, mode_off, dev_changes))
    ok = empty > 0 and inactive == 0 and mode_off == 0 and dev_changes == 0
    if empty == 0:
        log('INVALID: the build produced no empty frames (was it built with KK_TEST_EMPTY_EVERY?)')
    log('RESULT %s' % ('pass' if ok else 'fail'))
    log('DONE')


async def guarded():
    try:
        await main()
    except BaseException:                            # a crash must end the run instead of leaving the runner waiting
        import traceback
        log('FAIL ' + traceback.format_exc().replace('\n', ' | '))


await guarded()
