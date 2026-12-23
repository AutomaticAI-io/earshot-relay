"""Synthesize the EARS-164 school bell (`school-bell-v2`) without rewriting legacy assets.

An electric school or fire bell: a clapper strikes a bright metal gong about 14 times a second,
with seeded timing and velocity jitter, a short metallic contact tick on each strike, a taper as
the clapper releases into the ring-out, and a few early reflections for a small room. The
inharmonic partials follow peaks measured from a public-domain school-bell recording; no
recording or sample is used. The output is deterministic for a given Python random module.
"""
import math
import random
import struct
import wave
from pathlib import Path

RATE = 16000
LENGTH = 3.2
OUT = Path(__file__).resolve().parents[1] / 'src/earshot_notify/assets/school-bell-v2.wav'
STRIKE_HZ = 14.0
RING_UNTIL = 2.3
SEED = 166
TICK_GAIN = 0.18
# (frequency Hz, amplitude, decay per second): a weak body plus bright 2.5-6.6 kHz gong modes.
MODES = ((1310, 0.30, 3.0), (2590, 0.55, 3.6), (3296, 0.42, 4.4), (4360, 0.32, 5.5),
         (5142, 0.24, 6.8), (6076, 0.16, 8.5), (6550, 0.11, 10.0))
REFLECTIONS = ((11, 0.32), (17, 0.27), (23, 0.22), (31, 0.17), (43, 0.12), (59, 0.08))


def strikes(rnd):
    t, out = 0.03, []
    while t < RING_UNTIL:
        # The clapper loses energy as the coil releases, so the trill tapers into the ring-out.
        taper = min(1.0, max(0.25, (RING_UNTIL - t) / 0.45))
        wobble = 0.85 + 0.15 * math.sin(2 * math.pi * 1.7 * t)
        out.append((t, rnd.uniform(0.45, 1.0) * taper * wobble))
        t += (1.0 / STRIKE_HZ) * rnd.uniform(0.72, 1.28)
    return out


def render():
    rnd = random.Random(SEED)
    n = int(LENGTH * RATE)
    dry = [0.0] * n
    for onset, velocity in strikes(rnd):
        start = int(onset * RATE)
        # Where the clapper lands changes how strongly each mode is excited.
        weights = [a * rnd.uniform(0.6, 1.4) for _, a, _ in MODES]
        phases = [rnd.uniform(0, 2 * math.pi) for _ in MODES]
        for i in range(start, n):
            s = (i - start) / RATE
            value, silent = 0.0, 0
            for (frequency, _, decay), weight, phase in zip(MODES, weights, phases):
                e = math.exp(-decay * s)
                if e < 1e-4:
                    silent += 1
                    continue
                # A slightly detuned twin per mode gives the beating shimmer of real metal.
                value += weight * e * (math.sin(2 * math.pi * frequency * s + phase)
                                       + 0.3 * math.sin(2 * math.pi * (frequency + 1.3) * s + phase))
            if silent == len(MODES):
                break
            dry[i] += velocity * min(1.0, s / 0.0015) * value
        tick = rnd.uniform(7000, 7600)
        for k in range(int(0.006 * RATE)):
            if start + k < n:
                dry[start + k] += TICK_GAIN * velocity * math.sin(2 * math.pi * tick * k / RATE) * math.exp(-k / (0.0012 * RATE))
    mixed = list(dry)
    for delay_ms, gain in REFLECTIONS:
        d = int(delay_ms * RATE / 1000)
        for i in range(d, n):
            mixed[i] += gain * dry[i - d]
    # Fade the last 120 ms to exact zero, then scale the peak to 0.40 of full scale (about -8 dBFS).
    for i in range(n):
        mixed[i] *= min(1.0, max(0.0, (LENGTH - i / RATE) / 0.12))
    scale = 0.40 / max(abs(v) for v in mixed)
    samples = [max(-32768, min(32767, round(32767 * v * scale))) for v in mixed]
    samples[0] = samples[-1] = 0
    return samples


if __name__ == '__main__':
    samples = render()
    with wave.open(str(OUT), 'wb') as w:
        w.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
        w.writeframes(struct.pack('<' + 'h' * len(samples), *samples))
