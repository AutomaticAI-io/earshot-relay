"""Synthesize the original EARS-164 clapper bell, without rewriting legacy assets."""
import math
import struct
import wave
from pathlib import Path

RATE = 16000
OUT = Path(__file__).resolve().parents[1] / 'src/earshot_notify/assets/school-bell-v2.wav'
STRIKES = (0.04, 0.20, 0.36, 0.52, 0.68, 0.84, 1.00, 1.16)
# Inharmonic modes with different decays, as opposed to a harmonic oscillator.
MODES = ((523, 0.35, 2.4), (811, 0.27, 3.0), (1247, 0.18, 4.3),
         (1763, 0.12, 6.0), (2519, 0.08, 9.0))


def sample(t):
    value = 0.0
    for onset in STRIKES:
        s = t - onset
        if s >= 0:
            attack = min(1.0, s / .004)
            value += sum(a * attack * math.exp(-decay*s) * math.sin(2*math.pi*frequency*s)
                         for frequency, a, decay in MODES)
    # Fade the last 100 ms smoothly to exact zero, after the natural ring-out.
    value *= min(1.0, max(0.0, (3.0-t)/.1))
    return value * 0.48


if __name__ == '__main__':
    with wave.open(str(OUT), 'wb') as w:
        w.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
        samples = [max(-32768, min(32767, round(32767 * sample(i/RATE))))
                   for i in range(3 * RATE)]
        w.writeframes(struct.pack('<' + 'h'*len(samples), *samples))
