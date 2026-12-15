#!/usr/bin/env python3
"""Resolve the game-side addresses the in-emulator tests read (the four 1360-byte KPADRead buffers and the four 184-byte pad
records of bReadPhysicalInputDevices) for a release, with the repo's own anchor machinery.

    python3 tools/dev/scripted/addr.py <dir with RQ4E78.dol and RQ4P78.dol> [RQ4P78 ...]

Prints KBUF and PAD, which are what t_input.py / t_empty.py want as KK_KBUF / KK_PAD (USA 805CDE60 / 805CDB80,
Europe 805CF5A0 / 805CF2C0).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
import anchors                      # noqa: E402
from dol import Dol                 # noqa: E402

# bReadPhysicalInputDevices builds one base (`lis r31` + `addi r31,r31,-9920` = 0x805CD940 in USA) and addresses its two
# arrays off it: `addi r20,r31,1312` (4 x 1360-byte KPADRead buffers) and `addi r21,r31,576` (4 x 184-byte pad records)
BASE_REF = (0x80363314, 0x805CD940)
KBUF_OFF, PAD_OFF = 1312, 576


def probe(ref, tgt):
    base = anchors.Finder(ref, tgt).pair(*BASE_REF)
    return dict(DevBase=base, KBUF=base + KBUF_OFF, PAD=base + PAD_OFF)


if __name__ == '__main__':
    d = sys.argv[1]
    ref = Dol(os.path.join(d, 'RQ4E78.dol'))
    for region in sys.argv[2:] or ['RQ4E78', 'RQ4P78']:
        print(region, ' '.join('%s=%08X' % kv for kv in probe(ref, Dol(os.path.join(d, region + '.dol'))).items()))
