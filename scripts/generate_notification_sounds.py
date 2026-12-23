"""Generate the original, synthetic EARS-144 starter pack (no sampled sources)."""
import math
import random
import struct
import wave
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / 'src/earshot_notify/assets'
RATE = 16000


def render(name, duration, sample):
    OUT.mkdir(parents=True, exist_ok=True)
    with wave.open(str(OUT / (name + '.wav')), 'wb') as w:
        w.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
        frames = []
        for i in range(int(RATE * duration)):
            x = max(-1., min(1., sample(i / RATE)))
            frames.append(struct.pack('<h', int(x * 24000)))
        w.writeframes(b''.join(frames))


def bell(t):
    return sum(a * math.exp(-d*t) * math.sin(2*math.pi*f*t) for a,d,f in
               [(0.43,2.2,740),(0.24,3.8,1480),(0.15,5,1850),(0.1,7,2710)])


def chime(t):
    return sum(0.38*math.exp(-4*(t-delay))*math.sin(2*math.pi*freq*(t-delay))
               for delay,freq in [(0,784),(.16,988),(.32,1175)] if t >= delay)


rng = random.Random(144)
def whoosh(t):
    # Deterministic filtered noise with a tapered envelope, no sampled recording.
    global filtered
    filtered = 0.86*filtered + 0.14*(rng.random()*2-1)
    return filtered * 2 * math.sin(math.pi*t/.75)**2
filtered = 0.

render('school-bell', 1.2, bell)
render('chime', 1.0, chime)
render('deploy-whoosh', .75, whoosh)
