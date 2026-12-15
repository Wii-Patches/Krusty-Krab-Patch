#!/usr/bin/env python3
"""Dump what the patched main.dol contains for one release (the trampolines and the branches at the hook sites) as JSON,
so an in-emulator script can apply the patch to an UNPATCHED image by writing those words into memory on the first frame.

    python3 tools/dev/scripted/writes.py RQ4P78 work/writes_RQ4P78.json [prebuilt dir]

The prebuilt dir defaults to tools/prebuilt; pass the output of a test build (KK_PREBUILT_OUT) to try that instead.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..'))
import features                                  # noqa: E402

if __name__ == '__main__':
    region, out = sys.argv[1:3]
    if len(sys.argv) > 3:
        features.PREBUILT = sys.argv[3]
    feat = features.load('pad', region)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    json.dump([[addr, data.hex()] for addr, data in feat.writes()], open(out, 'w'))
    print('%s: %d writes, %d bytes -> %s' % (region, len(feat.writes()), sum(len(d) for _a, d in feat.writes()), out))
