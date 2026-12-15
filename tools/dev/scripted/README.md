# Testing in a scripting Dolphin

Dev-only tests that drive controllers from a script and read what the *game* receives, so nobody has to hold a pad. They need
a Dolphin built with Python scripting (the Felk fork: a `dolphin` module with `event`, `memory` and `controller`), your own
retail images and `main.dol` dumps. Nothing from the game is stored in the repo.

| File | What it does |
| --- | --- |
| `run.py` | boots one image with private settings (own user folder, no audio, unlimited speed), runs one script in it, collects the result, stops only the Dolphin it started |
| `t_input.py` | every button, stick and gesture of a GameCube pad, a Classic Controller and a real Nunchuk (which must be left alone), read from the game's own KPAD buffer; also checks the patch's per-channel verdict does not flicker |
| `t_empty.py` | a Classic frame without a new sample must not make the game park the channel (needs a test build, below) |
| `t_shots.py` | presses buttons on a schedule and saves screenshots (use `--video OGL`) |
| `writes.py` | dumps the patched `main.dol`'s words as JSON, so a script can patch an *unpatched* image in memory on the first frame (`KK_WRITES`): no disc rebuild |
| `addr.py` | the game addresses the tests need for a release (`KK_KBUF`, `KK_PAD`) |

```bash
D=/path/to/Dolphin.app/Contents/MacOS/Dolphin
# one boot, three channels: GameCube pad on port 1, Classic Controller on Wii Remote 2, Nunchuk on Wii Remote 3
python3 tools/dev/scripted/writes.py RQ4P78 work/writes_RQ4P78.json
python3 tools/dev/scripted/run.py --dolphin $D --image "game (Europe).wbfs" --case eu \
    --script tools/dev/scripted/t_input.py --gc 1 --wm 2:classic,3:nunchuk \
    --env KK_CHANS=0:gc,1:cc,2:nk --env KK_KBUF=805CF5A0 --env KK_PAD=805CF2C0 --env KK_WRITES=work/writes_RQ4P78.json
```
Leave out `KK_WRITES` to test an image the patcher already patched. Results land in `work/scripted/<case>/result.txt`
(`RESULT ... pass=N fail=M`); the run exits non-zero if the script crashed or timed out.

## Empty frames

On a real console `KPADRead` returns no sample on a frame now and then; Dolphin's emulated remote never does. The game
debounces what `WPADProbe` reports and parks a channel for two frames after every change, so a Classic frame that flips the
reported type for one frame costs three frames of input. To exercise it, build the hooks so the Classic path sees an empty
frame about every fifth frame, into a scratch folder:

```bash
KK_TEST_EMPTY_EVERY=5 KK_PREBUILT_OUT=work/empty KRUSTY_DOLS=<dols> python3 tools/gen_prebuilt.py
python3 tools/dev/scripted/writes.py RQ4P78 work/empty_RQ4P78.json work/empty
python3 tools/dev/scripted/run.py ... --script tools/dev/scripted/t_empty.py --gc "" --ext classic \
    --env KK_KBUF=805CF5A0 --env KK_PAD=805CF2C0 --env KK_WRITES=work/empty_RQ4P78.json
```
Without the `case 0` branch in `kk_probe` this reports about 58% of frames inactive; with it, none.

## Notes

- Emulated memory does not exist until the first frame: call `await event.frameadvance()` before the first `memory` access.
- Controller overrides last one frame; set them every frame.
- A crashed script leaves no result; `run.py` notices the traceback in Dolphin's log and stops.
- The Gecko code handler did not install the hooks in this build, so `codes/*.ini` was not tested here.
- Real Wii hardware is not covered.
