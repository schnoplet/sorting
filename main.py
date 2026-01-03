"""
Sorting Symphony: Scrollable Control Panel + Race Mode + chill audio
Single-file Python program using pygame only.

Install:
  pip install pygame

Run:
  python main.py
"""

import math
import random
import time
import sys
import os
from dataclasses import dataclass

import pygame

# ===========================
# Config
# ===========================

APP_TITLE = "Sorting Symphony — Scroll Panel + Race Mode + chill audio"
DEFAULT_W, DEFAULT_H = 1440, 810
FPS = 120

# Visual theme
BG = (10, 12, 18)
PANEL_BG = (14, 18, 28)
TEXT = (240, 245, 255)
MUTED = (170, 180, 200)
MUTED2 = (140, 150, 175)
ACCENT2 = (255, 170, 80)

BAR_BASE = (80, 110, 170)
BAR_ACTIVE = (255, 190, 120)
BAR_ACTIVE2 = (170, 220, 255)
BAR_PIVOT = (255, 120, 200)
BAR_SORTED = (120, 240, 160)

# UI sizes
PANEL_W = 390
PAD = 14
PANEL_HEADER_H = 62
PANEL_FOOTER_H = 34  # status line
PANEL_SCROLL_STEP = 52

# Array sizes
DEFAULT_N = 240
MIN_N = 16
MAX_N = 4000

# Speed
SPEED_MIN = 0.10
SPEED_MAX = 24.0
DEFAULT_SPEED = 2.6

# Compare FX density (0..1)
DEFAULT_COMPARE_FX = 0.35

# Sound density (0..1)
DEFAULT_SOUND_DENSITY = 0.65

# Rendering controls defaults
DEFAULT_BAR_THICKNESS = 1.00
DEFAULT_BAR_GAP = 0.00
DEFAULT_GLOW = 0.50
DEFAULT_TRAIL = 0.75
DEFAULT_HEIGHT_CURVE = 1.00

# Audio
AUDIO_ENABLED = True
AUDIO_SAMPLE_RATE = 22050
AUDIO_BITS = -16
AUDIO_CHANNELS = 2
AUDIO_BUFFER = 512

AUDIO_MASTER_VOL = 0.22
VOL_SWAP = 0.16
VOL_WRITE = 0.14
VOL_COMPARE = 0.05

FREQ_MIN = 170.0
FREQ_MAX = 880.0

NOTE_MS_SWAP = 26
NOTE_MS_WRITE = 20
NOTE_MS_COMPARE = 12
NOTE_ATTACK_MS = 4
NOTE_RELEASE_MS = 20

AUDIO_VOICES = 16

# Race mode
DEFAULT_LANES = 4
MIN_LANES = 2
MAX_LANES = 6

# Shuffle types
SHUFFLES = [
    "Random",
    "Reversed",
    "Nearly Sorted",
    "Few Unique",
    "Sawtooth",
    "Gaussian",
]

# ===========================
# Helpers
# ===========================

def clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x

def lerp(a, b, t):
    return a + (b - a) * t

def now_ms():
    return time.perf_counter() * 1000.0

def fmt_ms(ms):
    if ms < 1000:
        return f"{ms:.0f} ms"
    return f"{ms/1000:.2f} s"

def fmt_big(n):
    if n < 1000:
        return str(n)
    if n < 1_000_000:
        return f"{n/1000:.1f}k"
    return f"{n/1_000_000:.2f}M"

def is_headless():
    return os.environ.get("SDL_VIDEODRIVER", "").lower() == "dummy"

def exp_curve(x, expv):
    x = clamp(x, 0.0, 1.0)
    expv = max(0.2, expv)
    return x ** expv

# ===========================
# Metrics + Sort Events
# ===========================

@dataclass
class SortMetrics:
    comparisons: int = 0
    swaps: int = 0
    writes: int = 0
    reads: int = 0
    steps: int = 0
    started_ms: float = 0.0
    finished_ms: float = 0.0
    running: bool = False
    done: bool = False

    def reset(self):
        self.comparisons = 0
        self.swaps = 0
        self.writes = 0
        self.reads = 0
        self.steps = 0
        self.started_ms = 0.0
        self.finished_ms = 0.0
        self.running = False
        self.done = False

    def start(self):
        self.started_ms = now_ms()
        self.finished_ms = 0.0
        self.running = True
        self.done = False

    def stop(self):
        if self.running:
            self.finished_ms = now_ms()
        self.running = False
        self.done = True

    def elapsed_ms(self):
        if self.running:
            return now_ms() - self.started_ms
        if self.started_ms > 0 and self.finished_ms > 0:
            return self.finished_ms - self.started_ms
        return 0.0

@dataclass
class SortEvent:
    kind: str
    i: int = -1
    j: int = -1
    k: int = -1
    val: int = -1
    lo: int = -1
    hi: int = -1
    pivot: int = -1
    msg: str = ""

# ===========================
# Soft Synth (non-harsh audio)
# ===========================

class SoftSynth:
    def __init__(self, enabled=True):
        self.enabled = enabled and AUDIO_ENABLED and (not is_headless())
        self.cache = {}
        self.channels = []
        self.next_chan = 0
        self.master = AUDIO_MASTER_VOL
        self.sound_density = DEFAULT_SOUND_DENSITY

        if not self.enabled:
            return

        try:
            pygame.mixer.set_num_channels(AUDIO_VOICES)
            self.channels = [pygame.mixer.Channel(i) for i in range(AUDIO_VOICES)]
            for c in self.channels:
                c.set_volume(0.0, 0.0)
        except Exception:
            self.enabled = False

    def set_master(self, v):
        self.master = clamp(v, 0.0, 1.0)

    def set_density(self, v):
        self.sound_density = clamp(v, 0.0, 1.0)

    def _make_sine(self, freq, ms, vol, pan):
        freq_bucket = int(freq * 2)
        vol_bucket = int(vol * 200)
        pan_bucket = int((pan + 1.0) * 50)
        key = (freq_bucket, ms, vol_bucket, pan_bucket)
        if key in self.cache:
            return self.cache[key]

        sr = AUDIO_SAMPLE_RATE
        n = max(1, int(sr * (ms / 1000.0)))
        attack_n = max(1, int(sr * (NOTE_ATTACK_MS / 1000.0)))
        release_n = max(1, int(sr * (NOTE_RELEASE_MS / 1000.0)))

        max_amp = int(32767 * clamp(vol, 0.0, 1.0))
        limiter = 0.92
        buf = bytearray(n * 4)

        phase = 0.0
        step = (2.0 * math.pi * freq) / sr

        pan = clamp(pan, -1.0, 1.0)
        left_g = math.cos((pan + 1) * math.pi / 4)
        right_g = math.sin((pan + 1) * math.pi / 4)

        for i in range(n):
            if i < attack_n:
                env = i / attack_n
            elif i > n - release_n:
                env = max(0.0, (n - i) / release_n)
            else:
                env = 1.0

            s = math.sin(phase) * env
            phase += step
            s = clamp(s, -limiter, limiter)

            l = int(s * max_amp * left_g)
            r = int(s * max_amp * right_g)

            def pack_int16(v, idx):
                if v < 0:
                    v = 65536 + v
                buf[idx] = v & 0xFF
                buf[idx + 1] = (v >> 8) & 0xFF

            pack_int16(l, 4*i)
            pack_int16(r, 4*i + 2)

        snd = pygame.mixer.Sound(buffer=buf)
        self.cache[key] = snd
        return snd

    def _should_sound(self):
        if not self.enabled:
            return False
        if self.sound_density >= 0.999:
            return True
        return random.random() < self.sound_density

    def play_tone(self, freq, ms, vol, pan=0.0):
        if not self.enabled:
            return
        if not self._should_sound():
            return

        freq = clamp(freq, FREQ_MIN, FREQ_MAX)
        vol = clamp(vol, 0.0, 1.0) * self.master
        if vol <= 0.001:
            return

        snd = self._make_sine(freq, ms, vol, pan)
        ch = self.channels[self.next_chan]
        self.next_chan = (self.next_chan + 1) % len(self.channels)

        pan = clamp(pan, -1.0, 1.0)
        left_g = math.cos((pan + 1) * math.pi / 4)
        right_g = math.sin((pan + 1) * math.pi / 4)
        ch.set_volume(vol * left_g, vol * right_g)
        ch.play(snd)

    def quantize_soft(self, f):
        semitone = 2 ** (1/12)
        base = 220.0
        n = round(math.log(max(1e-6, f) / base, semitone))
        degree_set = [0, 3, 5, 7, 10]  # minor pentatonic-ish
        n_mod = (n % 12 + 12) % 12
        best = degree_set[0]
        best_d = 999
        for d in degree_set:
            dist = abs(n_mod - d)
            dist = min(dist, 12 - dist)
            if dist < best_d:
                best_d = dist
                best = d
        n_adj = n + (best - n_mod)
        fq = base * (semitone ** n_adj)
        return clamp(fq, FREQ_MIN, FREQ_MAX)

    def event_sound(self, kind, value_norm, pan=0.0):
        if not self.enabled:
            return
        f = lerp(FREQ_MIN, FREQ_MAX, clamp(value_norm, 0.0, 1.0))
        f = self.quantize_soft(f)
        if kind == "swap":
            self.play_tone(f, NOTE_MS_SWAP, VOL_SWAP, pan=pan)
        elif kind == "write":
            self.play_tone(f, NOTE_MS_WRITE, VOL_WRITE, pan=pan)
        elif kind == "compare":
            self.play_tone(f * 0.5, NOTE_MS_COMPARE, VOL_COMPARE, pan=pan)
        else:
            self.play_tone(f, 14, 0.08, pan=pan)

# ===========================
# Sorting algorithms (generators)
# ===========================

class SortLibrary:
    @staticmethod
    def bubble(arr, m: SortMetrics, fx_compare=1.0):
        n = len(arr)
        for end in range(n - 1, 0, -1):
            swapped = False
            for i in range(end):
                m.comparisons += 1
                m.steps += 1
                if random.random() < fx_compare:
                    yield SortEvent("compare", i=i, j=i+1, lo=0, hi=end)
                if arr[i] > arr[i+1]:
                    arr[i], arr[i+1] = arr[i+1], arr[i]
                    m.swaps += 1
                    swapped = True
                    m.steps += 1
                    yield SortEvent("swap", i=i, j=i+1, lo=0, hi=end)
            if not swapped:
                break
        yield SortEvent("done")

    @staticmethod
    def cocktail(arr, m: SortMetrics, fx_compare=1.0):
        n = len(arr)
        start = 0
        end = n - 1
        swapped = True
        while swapped:
            swapped = False
            for i in range(start, end):
                m.comparisons += 1
                m.steps += 1
                if random.random() < fx_compare:
                    yield SortEvent("compare", i=i, j=i+1, lo=start, hi=end)
                if arr[i] > arr[i+1]:
                    arr[i], arr[i+1] = arr[i+1], arr[i]
                    m.swaps += 1
                    swapped = True
                    m.steps += 1
                    yield SortEvent("swap", i=i, j=i+1, lo=start, hi=end)
            if not swapped:
                break
            swapped = False
            end -= 1
            for i in range(end, start, -1):
                m.comparisons += 1
                m.steps += 1
                if random.random() < fx_compare:
                    yield SortEvent("compare", i=i-1, j=i, lo=start, hi=end)
                if arr[i-1] > arr[i]:
                    arr[i-1], arr[i] = arr[i], arr[i-1]
                    m.swaps += 1
                    swapped = True
                    m.steps += 1
                    yield SortEvent("swap", i=i-1, j=i, lo=start, hi=end)
            start += 1
        yield SortEvent("done")

    @staticmethod
    def comb(arr, m: SortMetrics, fx_compare=1.0):
        n = len(arr)
        gap = n
        shrink = 1.3
        swapped = True
        while gap > 1 or swapped:
            gap = int(gap / shrink) if gap > 1 else 1
            swapped = False
            for i in range(0, n - gap):
                j = i + gap
                m.comparisons += 1
                m.steps += 1
                if random.random() < fx_compare:
                    yield SortEvent("compare", i=i, j=j, lo=0, hi=n-1)
                if arr[i] > arr[j]:
                    arr[i], arr[j] = arr[j], arr[i]
                    m.swaps += 1
                    swapped = True
                    m.steps += 1
                    yield SortEvent("swap", i=i, j=j, lo=0, hi=n-1)
        yield SortEvent("done")

    @staticmethod
    def gnome(arr, m: SortMetrics, fx_compare=1.0):
        n = len(arr)
        i = 1
        while i < n:
            m.comparisons += 1
            m.steps += 1
            if random.random() < fx_compare:
                yield SortEvent("compare", i=i-1, j=i, lo=0, hi=n-1)
            if arr[i-1] <= arr[i]:
                i += 1
            else:
                arr[i-1], arr[i] = arr[i], arr[i-1]
                m.swaps += 1
                m.steps += 1
                yield SortEvent("swap", i=i-1, j=i, lo=0, hi=n-1)
                i = max(1, i-1)
        yield SortEvent("done")

    @staticmethod
    def odd_even(arr, m: SortMetrics, fx_compare=1.0):
        n = len(arr)
        sorted_flag = False
        while not sorted_flag:
            sorted_flag = True
            for i in range(1, n-1, 2):
                m.comparisons += 1
                m.steps += 1
                if random.random() < fx_compare:
                    yield SortEvent("compare", i=i, j=i+1, lo=0, hi=n-1)
                if arr[i] > arr[i+1]:
                    arr[i], arr[i+1] = arr[i+1], arr[i]
                    m.swaps += 1
                    m.steps += 1
                    yield SortEvent("swap", i=i, j=i+1, lo=0, hi=n-1)
                    sorted_flag = False

            for i in range(0, n-1, 2):
                m.comparisons += 1
                m.steps += 1
                if random.random() < fx_compare:
                    yield SortEvent("compare", i=i, j=i+1, lo=0, hi=n-1)
                if arr[i] > arr[i+1]:
                    arr[i], arr[i+1] = arr[i+1], arr[i]
                    m.swaps += 1
                    m.steps += 1
                    yield SortEvent("swap", i=i, j=i+1, lo=0, hi=n-1)
                    sorted_flag = False

        yield SortEvent("done")

    @staticmethod
    def selection(arr, m: SortMetrics, fx_compare=1.0):
        n = len(arr)
        for i in range(n):
            min_idx = i
            for j in range(i+1, n):
                m.comparisons += 1
                m.steps += 1
                if random.random() < fx_compare:
                    yield SortEvent("compare", i=min_idx, j=j, lo=i, hi=n-1)
                if arr[j] < arr[min_idx]:
                    min_idx = j
                    m.steps += 1
                    yield SortEvent("select", i=i, j=min_idx, lo=i, hi=n-1)
            if min_idx != i:
                arr[i], arr[min_idx] = arr[min_idx], arr[i]
                m.swaps += 1
                m.steps += 1
                yield SortEvent("swap", i=i, j=min_idx, lo=i, hi=n-1)
        yield SortEvent("done")

    @staticmethod
    def insertion(arr, m: SortMetrics, fx_compare=1.0):
        n = len(arr)
        for i in range(1, n):
            key = arr[i]
            m.reads += 1
            j = i - 1
            yield SortEvent("key", i=i, val=key)
            while j >= 0:
                m.comparisons += 1
                m.steps += 1
                if random.random() < fx_compare:
                    yield SortEvent("compare", i=j, j=i, lo=0, hi=i)
                if arr[j] > key:
                    arr[j+1] = arr[j]
                    m.writes += 1
                    m.steps += 1
                    yield SortEvent("write", k=j+1, val=arr[j], i=j, j=j+1, lo=0, hi=i)
                    j -= 1
                else:
                    break
            arr[j+1] = key
            m.writes += 1
            m.steps += 1
            yield SortEvent("write", k=j+1, val=key, i=j+1, lo=0, hi=i)
        yield SortEvent("done")

    @staticmethod
    def shell(arr, m: SortMetrics, fx_compare=1.0):
        n = len(arr)
        gap = n // 2
        while gap > 0:
            for i in range(gap, n):
                temp = arr[i]
                m.reads += 1
                j = i
                yield SortEvent("gap", i=i, val=gap, msg=f"gap={gap}")
                while j >= gap:
                    m.comparisons += 1
                    m.steps += 1
                    if random.random() < fx_compare:
                        yield SortEvent("compare", i=j-gap, j=j, lo=0, hi=n-1)
                    if arr[j-gap] > temp:
                        arr[j] = arr[j-gap]
                        m.writes += 1
                        m.steps += 1
                        yield SortEvent("write", k=j, val=arr[j], i=j-gap, j=j)
                        j -= gap
                    else:
                        break
                arr[j] = temp
                m.writes += 1
                m.steps += 1
                yield SortEvent("write", k=j, val=temp, i=j)
            gap //= 2
        yield SortEvent("done")

    @staticmethod
    def heap(arr, m: SortMetrics, fx_compare=1.0):
        n = len(arr)

        def sift_down(start, end):
            root = start
            while True:
                child = root * 2 + 1
                if child > end:
                    break
                if child + 1 <= end:
                    m.comparisons += 1
                    m.steps += 1
                    if random.random() < fx_compare:
                        yield SortEvent("compare", i=child, j=child+1, lo=0, hi=end)
                    if arr[child] < arr[child+1]:
                        child += 1
                m.comparisons += 1
                m.steps += 1
                if random.random() < fx_compare:
                    yield SortEvent("compare", i=root, j=child, lo=0, hi=end)
                if arr[root] < arr[child]:
                    arr[root], arr[child] = arr[child], arr[root]
                    m.swaps += 1
                    m.steps += 1
                    yield SortEvent("swap", i=root, j=child, lo=0, hi=end)
                    root = child
                else:
                    break

        start = (n - 2) // 2
        while start >= 0:
            for ev in sift_down(start, n - 1):
                yield ev
            start -= 1

        end = n - 1
        while end > 0:
            arr[end], arr[0] = arr[0], arr[end]
            m.swaps += 1
            m.steps += 1
            yield SortEvent("swap", i=0, j=end, lo=0, hi=end)
            end -= 1
            for ev in sift_down(0, end):
                yield ev

        yield SortEvent("done")

    @staticmethod
    def merge(arr, m: SortMetrics, fx_compare=1.0):
        n = len(arr)
        aux = arr[:]
        width = 1
        while width < n:
            for lo in range(0, n, 2 * width):
                mid = min(lo + width, n)
                hi = min(lo + 2 * width, n)

                i, j = lo, mid
                k = lo
                yield SortEvent("range", lo=lo, hi=hi-1, msg=f"merge width={width}")

                while i < mid and j < hi:
                    m.comparisons += 1
                    m.steps += 1
                    if random.random() < fx_compare:
                        yield SortEvent("compare", i=i, j=j, lo=lo, hi=hi-1)
                    if arr[i] <= arr[j]:
                        aux[k] = arr[i]
                        m.writes += 1
                        m.steps += 1
                        yield SortEvent("write", k=k, val=aux[k], i=i, lo=lo, hi=hi-1)
                        i += 1
                    else:
                        aux[k] = arr[j]
                        m.writes += 1
                        m.steps += 1
                        yield SortEvent("write", k=k, val=aux[k], i=j, lo=lo, hi=hi-1)
                        j += 1
                    k += 1

                while i < mid:
                    aux[k] = arr[i]
                    m.writes += 1
                    m.steps += 1
                    yield SortEvent("write", k=k, val=aux[k], i=i, lo=lo, hi=hi-1)
                    i += 1
                    k += 1

                while j < hi:
                    aux[k] = arr[j]
                    m.writes += 1
                    m.steps += 1
                    yield SortEvent("write", k=k, val=aux[k], i=j, lo=lo, hi=hi-1)
                    j += 1
                    k += 1

                for t in range(lo, hi):
                    arr[t] = aux[t]
                    m.writes += 1
                    m.steps += 1
                    yield SortEvent("write", k=t, val=arr[t], lo=lo, hi=hi-1)

            width *= 2
        yield SortEvent("done")

    @staticmethod
    def quick_3way(arr, m: SortMetrics, fx_compare=1.0, pivot_mode="median3"):
        def pick_pivot(lo, hi):
            if pivot_mode == "random":
                return arr[random.randint(lo, hi)]
            if pivot_mode == "middle":
                return arr[(lo + hi) // 2]
            a = arr[lo]
            b = arr[(lo + hi) // 2]
            c = arr[hi]
            if a < b:
                if b < c:
                    return b
                return c if a < c else a
            else:
                if a < c:
                    return a
                return c if b < c else b

        stack = [(0, len(arr) - 1)]
        while stack:
            lo, hi = stack.pop()
            if lo >= hi:
                continue

            pivot = pick_pivot(lo, hi)
            yield SortEvent("pivot", pivot=(lo + hi)//2, lo=lo, hi=hi, msg=f"pivot={pivot}")

            lt = lo
            i = lo
            gt = hi
            while i <= gt:
                m.comparisons += 1
                m.steps += 1
                if random.random() < fx_compare:
                    yield SortEvent("compare", i=i, j=-1, lo=lo, hi=hi, pivot=(lo+hi)//2)
                if arr[i] < pivot:
                    if i != lt:
                        arr[i], arr[lt] = arr[lt], arr[i]
                        m.swaps += 1
                        m.steps += 1
                        yield SortEvent("swap", i=i, j=lt, lo=lo, hi=hi, pivot=(lo+hi)//2)
                    i += 1
                    lt += 1
                elif arr[i] > pivot:
                    if i != gt:
                        arr[i], arr[gt] = arr[gt], arr[i]
                        m.swaps += 1
                        m.steps += 1
                        yield SortEvent("swap", i=i, j=gt, lo=lo, hi=hi, pivot=(lo+hi)//2)
                    gt -= 1
                else:
                    i += 1

            left = (lo, lt - 1)
            right = (gt + 1, hi)
            if (left[1] - left[0]) > (right[1] - right[0]):
                if left[0] < left[1]:
                    stack.append(left)
                if right[0] < right[1]:
                    stack.append(right)
            else:
                if right[0] < right[1]:
                    stack.append(right)
                if left[0] < left[1]:
                    stack.append(left)

        yield SortEvent("done")

    @staticmethod
    def radix_256(arr, m: SortMetrics, fx_compare=1.0):
        n = len(arr)
        if n <= 1:
            yield SortEvent("done")
            return

        max_val = max(arr)
        out = [0] * n

        shift = 0
        while (max_val >> shift) > 0:
            count = [0] * 256
            yield SortEvent("range", lo=0, hi=n-1, msg=f"radix shift={shift}")

            for i in range(n):
                b = (arr[i] >> shift) & 0xFF
                count[b] += 1
                m.reads += 1
                m.steps += 1
                if (i & 63) == 0:
                    yield SortEvent("read", i=i, val=arr[i])

            total = 0
            for i in range(256):
                c = count[i]
                count[i] = total + c
                total += c

            for i in range(n-1, -1, -1):
                b = (arr[i] >> shift) & 0xFF
                count[b] -= 1
                out[count[b]] = arr[i]
                m.writes += 1
                m.steps += 1
                if (i & 63) == 0:
                    yield SortEvent("write", k=count[b], val=out[count[b]], i=i)

            for i in range(n):
                arr[i] = out[i]
                m.writes += 1
                m.steps += 1
                if (i & 63) == 0:
                    yield SortEvent("write", k=i, val=arr[i], i=i)

            shift += 8

        yield SortEvent("done")

    @staticmethod
    def counting(arr, m: SortMetrics, fx_compare=1.0):
        n = len(arr)
        if n <= 1:
            yield SortEvent("done")
            return
        mn = min(arr)
        mx = max(arr)
        rng = mx - mn + 1

        yield SortEvent("range", lo=0, hi=n-1, msg=f"counting range={rng}")

        if rng > 8192:
            for ev in SortLibrary.merge(arr, m, fx_compare=fx_compare):
                yield ev
            return

        count = [0] * rng
        for i in range(n):
            count[arr[i] - mn] += 1
            m.reads += 1
            m.steps += 1
            if (i & 63) == 0:
                yield SortEvent("read", i=i, val=arr[i])

        idx = 0
        for v in range(rng):
            c = count[v]
            if c:
                val = v + mn
                for _ in range(c):
                    arr[idx] = val
                    m.writes += 1
                    m.steps += 1
                    if (idx & 31) == 0:
                        yield SortEvent("write", k=idx, val=val)
                    idx += 1

        yield SortEvent("done")

    @staticmethod
    def cycle(arr, m: SortMetrics, fx_compare=1.0):
        n = len(arr)
        for cycle_start in range(0, n-1):
            item = arr[cycle_start]
            pos = cycle_start

            for i in range(cycle_start+1, n):
                m.comparisons += 1
                m.steps += 1
                if random.random() < fx_compare:
                    yield SortEvent("compare", i=i, j=cycle_start, lo=cycle_start, hi=n-1)
                if arr[i] < item:
                    pos += 1

            if pos == cycle_start:
                continue

            while item == arr[pos]:
                pos += 1

            arr[pos], item = item, arr[pos]
            m.writes += 1
            m.steps += 1
            yield SortEvent("write", k=pos, val=arr[pos], lo=cycle_start, hi=n-1)

            while pos != cycle_start:
                pos = cycle_start
                for i in range(cycle_start+1, n):
                    m.comparisons += 1
                    m.steps += 1
                    if random.random() < fx_compare:
                        yield SortEvent("compare", i=i, j=cycle_start, lo=cycle_start, hi=n-1)
                    if arr[i] < item:
                        pos += 1
                while item == arr[pos]:
                    pos += 1

                arr[pos], item = item, arr[pos]
                m.writes += 1
                m.steps += 1
                yield SortEvent("write", k=pos, val=arr[pos], lo=cycle_start, hi=n-1)

        yield SortEvent("done")

    @staticmethod
    def pancake(arr, m: SortMetrics, fx_compare=1.0):
        def flip(k):
            i, j = 0, k
            while i < j:
                arr[i], arr[j] = arr[j], arr[i]
                m.swaps += 1
                m.steps += 1
                yield SortEvent("swap", i=i, j=j, lo=0, hi=k, msg=f"flip {k+1}")
                i += 1
                j -= 1

        n = len(arr)
        for size in range(n, 1, -1):
            max_i = 0
            for i in range(1, size):
                m.comparisons += 1
                m.steps += 1
                if random.random() < fx_compare:
                    yield SortEvent("compare", i=i, j=max_i, lo=0, hi=size-1)
                if arr[i] > arr[max_i]:
                    max_i = i
            if max_i == size - 1:
                continue
            if max_i != 0:
                for ev in flip(max_i):
                    yield ev
            for ev in flip(size - 1):
                yield ev

        yield SortEvent("done")

    @staticmethod
    def bitonic(arr, m: SortMetrics, fx_compare=1.0):
        n0 = len(arr)
        if n0 <= 1:
            yield SortEvent("done")
            return

        n = 1
        while n < n0:
            n <<= 1
        pad_val = max(arr) + 1
        if n != n0:
            arr.extend([pad_val] * (n - n0))

        def comp_swap(i, j, ascending):
            m.comparisons += 1
            m.steps += 1
            if random.random() < fx_compare:
                yield SortEvent("compare", i=i, j=j, lo=0, hi=n-1)
            if (arr[i] > arr[j]) == ascending:
                arr[i], arr[j] = arr[j], arr[i]
                m.swaps += 1
                m.steps += 1
                yield SortEvent("swap", i=i, j=j, lo=0, hi=n-1)

        def bitonic_merge(lo, cnt, ascending):
            if cnt > 1:
                k = cnt // 2
                for i in range(lo, lo + k):
                    for ev in comp_swap(i, i + k, ascending):
                        yield ev
                for ev in bitonic_merge(lo, k, ascending):
                    yield ev
                for ev in bitonic_merge(lo + k, k, ascending):
                    yield ev

        def bitonic_sort(lo, cnt, ascending):
            if cnt > 1:
                k = cnt // 2
                for ev in bitonic_sort(lo, k, True):
                    yield ev
                for ev in bitonic_sort(lo + k, k, False):
                    yield ev
                for ev in bitonic_merge(lo, cnt, ascending):
                    yield ev

        yield SortEvent("range", lo=0, hi=n-1, msg=f"bitonic n={n}")
        for ev in bitonic_sort(0, n, True):
            yield ev

        if n != n0:
            del arr[n0:]

        yield SortEvent("done")

    @staticmethod
    def timsortish(arr, m: SortMetrics, fx_compare=1.0):
        n = len(arr)
        if n <= 1:
            yield SortEvent("done")
            return

        min_run = 32
        for start in range(0, n, min_run):
            end = min(start + min_run, n)
            yield SortEvent("range", lo=start, hi=end-1, msg=f"run sort {start}:{end}")
            for i in range(start+1, end):
                key = arr[i]
                j = i - 1
                while j >= start:
                    m.comparisons += 1
                    m.steps += 1
                    if random.random() < fx_compare:
                        yield SortEvent("compare", i=j, j=i, lo=start, hi=end-1)
                    if arr[j] > key:
                        arr[j+1] = arr[j]
                        m.writes += 1
                        m.steps += 1
                        yield SortEvent("write", k=j+1, val=arr[j], lo=start, hi=end-1)
                        j -= 1
                    else:
                        break
                arr[j+1] = key
                m.writes += 1
                m.steps += 1
                yield SortEvent("write", k=j+1, val=key, lo=start, hi=end-1)

        aux = arr[:]
        size = min_run
        while size < n:
            for left in range(0, n, 2 * size):
                mid = min(left + size, n)
                right = min(left + 2 * size, n)
                if mid >= right:
                    continue
                yield SortEvent("range", lo=left, hi=right-1, msg=f"merge runs size={size}")

                i, j, k = left, mid, left
                while i < mid and j < right:
                    m.comparisons += 1
                    m.steps += 1
                    if random.random() < fx_compare:
                        yield SortEvent("compare", i=i, j=j, lo=left, hi=right-1)
                    if arr[i] <= arr[j]:
                        aux[k] = arr[i]
                        i += 1
                    else:
                        aux[k] = arr[j]
                        j += 1
                    m.writes += 1
                    m.steps += 1
                    yield SortEvent("write", k=k, val=aux[k], lo=left, hi=right-1)
                    k += 1

                while i < mid:
                    aux[k] = arr[i]
                    i += 1
                    m.writes += 1
                    m.steps += 1
                    yield SortEvent("write", k=k, val=aux[k], lo=left, hi=right-1)
                    k += 1

                while j < right:
                    aux[k] = arr[j]
                    j += 1
                    m.writes += 1
                    m.steps += 1
                    yield SortEvent("write", k=k, val=aux[k], lo=left, hi=right-1)
                    k += 1

                for t in range(left, right):
                    arr[t] = aux[t]
                    m.writes += 1
                    m.steps += 1
                    if (t & 31) == 0:
                        yield SortEvent("write", k=t, val=arr[t], lo=left, hi=right-1)

            size *= 2

        yield SortEvent("done")

# ===========================
# UI system (scroll-aware)
# ===========================

class FontPack:
    def __init__(self, ui_scale=1.0):
        pygame.font.init()
        s = ui_scale
        self.h1 = pygame.font.SysFont("Segoe UI", int(24*s), bold=True)
        self.h2 = pygame.font.SysFont("Segoe UI", int(18*s), bold=True)
        self.body = pygame.font.SysFont("Segoe UI", int(16*s), bold=False)
        self.body_b = pygame.font.SysFont("Segoe UI", int(16*s), bold=True)
        self.small = pygame.font.SysFont("Segoe UI", int(14*s), bold=False)
        self.mono = pygame.font.SysFont("Consolas", int(14*s), bold=False)

def draw_round_rect(surf, rect, color, radius=10, width=0):
    pygame.draw.rect(surf, color, rect, width, border_radius=radius)

def blit_text(surf, font, text, color, pos):
    t = font.render(text, True, color)
    surf.blit(t, pos)
    return t.get_width(), t.get_height()

class Widget:
    def __init__(self, rect):
        self.base_rect = pygame.Rect(rect)  # content space (screen coords before scroll)
        self.rect = pygame.Rect(rect)       # screen space (after scroll)
        self.enabled = True

    def apply_scroll(self, scroll_y: float):
        self.rect = self.base_rect.move(0, int(-scroll_y))

    def set_bounds(self, bounds_rect: pygame.Rect):
        # only used by dropdown overlays
        pass

    def handle(self, e): ...
    def draw(self, surf, fonts): ...
    def draw_overlay(self, surf, fonts): ...
    def wants_overlay(self): return False

class Button(Widget):
    def __init__(self, rect, label, on_click, hotkey=None):
        super().__init__(rect)
        self.label = label
        self.on_click = on_click
        self.hotkey = hotkey
        self.hover = False
        self.down = False

    def handle(self, e):
        if not self.enabled:
            return
        if e.type == pygame.MOUSEMOTION:
            self.hover = self.rect.collidepoint(e.pos)
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            if self.rect.collidepoint(e.pos):
                self.down = True
        elif e.type == pygame.MOUSEBUTTONUP and e.button == 1:
            if self.down and self.rect.collidepoint(e.pos):
                self.on_click()
            self.down = False
        elif e.type == pygame.KEYDOWN and self.hotkey:
            if e.key == self.hotkey:
                self.on_click()

    def draw(self, surf, fonts):
        if not self.rect.colliderect(surf.get_rect()):
            return

        r = self.rect
        base = (30, 38, 55)
        if not self.enabled:
            base = (20, 24, 34)
        elif self.down:
            base = (44, 60, 92)
        elif self.hover:
            base = (36, 50, 78)

        draw_round_rect(surf, r, base, radius=12)
        draw_round_rect(surf, r, (255, 255, 255, 45), radius=12, width=1)

        color = TEXT if self.enabled else MUTED2
        t = fonts.body.render(self.label, True, color)
        surf.blit(t, (r.x + 12, r.y + (r.h - t.get_height()) // 2))

class Slider(Widget):
    def __init__(self, rect, label, vmin, vmax, value, on_change=None, fmt=None):
        super().__init__(rect)
        self.label = label
        self.vmin = vmin
        self.vmax = vmax
        self.value = value
        self.on_change = on_change
        self.drag = False
        self.hover = False
        self.fmt = fmt

    def set_value(self, v):
        self.value = clamp(v, self.vmin, self.vmax)
        if self.on_change:
            self.on_change(self.value)

    def handle(self, e):
        if not self.enabled:
            return
        if e.type == pygame.MOUSEMOTION:
            self.hover = self.rect.collidepoint(e.pos)
            if self.drag:
                self._update_from_pos(e.pos[0])
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            if self.rect.collidepoint(e.pos):
                self.drag = True
                self._update_from_pos(e.pos[0])
        elif e.type == pygame.MOUSEBUTTONUP and e.button == 1:
            self.drag = False

    def _update_from_pos(self, x):
        track = pygame.Rect(self.rect.x + 12, self.rect.y + 34, self.rect.w - 24, 8)
        t = (x - track.x) / max(1, track.w)
        v = lerp(self.vmin, self.vmax, clamp(t, 0.0, 1.0))
        self.set_value(v)

    def draw(self, surf, fonts):
        if not self.rect.colliderect(surf.get_rect()):
            return

        r = self.rect
        bg = (18, 22, 32) if self.enabled else (14, 16, 22)
        draw_round_rect(surf, r, bg, radius=12)
        draw_round_rect(surf, r, (255, 255, 255, 28), radius=12, width=1)

        blit_text(surf, fonts.body, self.label, TEXT if self.enabled else MUTED2, (r.x + 12, r.y + 8))

        val_txt = self.fmt(self.value) if self.fmt else f"{self.value:.2f}"
        t = fonts.mono.render(val_txt, True, MUTED if self.enabled else MUTED2)
        surf.blit(t, (r.right - 12 - t.get_width(), r.y + 8))

        track = pygame.Rect(r.x + 12, r.y + 36, r.w - 24, 8)
        draw_round_rect(surf, track, (35, 45, 65), radius=99)

        tnorm = (self.value - self.vmin) / (self.vmax - self.vmin)
        fill = pygame.Rect(track.x, track.y, int(track.w * clamp(tnorm, 0.0, 1.0)), track.h)
        draw_round_rect(surf, fill, (70, 130, 220), radius=99)

        knob_x = int(track.x + track.w * clamp(tnorm, 0.0, 1.0))
        knob = pygame.Rect(knob_x - 7, track.y - 6, 14, 20)
        draw_round_rect(surf, knob, (210, 235, 255), radius=8)

class Toggle(Widget):
    def __init__(self, rect, label, value, on_change=None):
        super().__init__(rect)
        self.label = label
        self.value = bool(value)
        self.on_change = on_change
        self.hover = False

    def set_value(self, v):
        self.value = bool(v)
        if self.on_change:
            self.on_change(self.value)

    def handle(self, e):
        if not self.enabled:
            return
        if e.type == pygame.MOUSEMOTION:
            self.hover = self.rect.collidepoint(e.pos)
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            if self.rect.collidepoint(e.pos):
                self.set_value(not self.value)

    def draw(self, surf, fonts):
        if not self.rect.colliderect(surf.get_rect()):
            return

        r = self.rect
        bg = (18, 22, 32) if self.enabled else (14, 16, 22)
        draw_round_rect(surf, r, bg, radius=12)
        draw_round_rect(surf, r, (255, 255, 255, 28), radius=12, width=1)

        blit_text(surf, fonts.body, self.label, TEXT if self.enabled else MUTED2, (r.x + 12, r.y + 10))

        sw = pygame.Rect(r.right - 60, r.y + (r.h - 24)//2, 48, 24)
        draw_round_rect(surf, sw, (35, 45, 65), radius=99)
        if self.value:
            fill = pygame.Rect(sw.x, sw.y, sw.w, sw.h)
            draw_round_rect(surf, fill, (70, 160, 255), radius=99)
        knob_x = sw.x + (sw.w - 22 if self.value else 2)
        knob = pygame.Rect(knob_x, sw.y + 2, 20, 20)
        draw_round_rect(surf, knob, (240, 245, 255), radius=99)

class Dropdown(Widget):
    def __init__(self, rect, label, options, index=0, on_change=None, max_visible=9):
        super().__init__(rect)
        self.label = label
        self.options = list(options)
        self.index = int(clamp(index, 0, len(self.options)-1))
        self.on_change = on_change
        self.open = False
        self.hover = False
        self.max_visible = max_visible
        self.scroll = 0
        self.hover_idx = -1
        self._bounds = None  # screen rect bounds for popup flip

    def set_bounds(self, bounds_rect: pygame.Rect):
        self._bounds = bounds_rect

    def value(self):
        return self.options[self.index]

    def set_index(self, i):
        i = int(clamp(i, 0, len(self.options)-1))
        self.index = i
        if self.on_change:
            self.on_change(self.index)

    def handle(self, e):
        if not self.enabled:
            if self.open and e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                self.open = False
            return

        if e.type == pygame.MOUSEMOTION:
            self.hover = self.rect.collidepoint(e.pos)
            if self.open:
                self._update_hover(e.pos)
        elif e.type == pygame.MOUSEWHEEL:
            if self.open:
                self.scroll -= e.y
                self.scroll = int(clamp(self.scroll, 0, max(0, len(self.options)-self.max_visible)))
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            if self.rect.collidepoint(e.pos):
                self.open = not self.open
                if self.open:
                    self.scroll = int(clamp(self.index - self.max_visible//2, 0, max(0, len(self.options)-self.max_visible)))
                    self._update_hover(e.pos)
            elif self.open:
                if self._popup_rect().collidepoint(e.pos):
                    idx = self._index_from_pos(e.pos)
                    if idx != -1:
                        self.set_index(idx)
                self.open = False
        elif e.type == pygame.KEYDOWN:
            if e.key == pygame.K_ESCAPE and self.open:
                self.open = False

    def _popup_rect(self):
        opt_h = 30
        visible = min(self.max_visible, len(self.options))
        height = opt_h * visible + 10
        x = self.rect.x
        w = self.rect.w

        bounds = self._bounds if self._bounds else pygame.Rect(0, 0, 999999, 999999)
        below_y = self.rect.bottom + 6
        above_y = self.rect.top - 6 - height

        can_below = (below_y + height) <= bounds.bottom
        can_above = above_y >= bounds.top

        if can_below or not can_above:
            y = below_y
        else:
            y = above_y

        y = int(clamp(y, bounds.top + 2, bounds.bottom - height - 2))
        return pygame.Rect(int(x), y, int(w), int(height))

    def _index_from_pos(self, pos):
        opt_h = 30
        popup = self._popup_rect()
        inner = pygame.Rect(popup.x + 6, popup.y + 6, popup.w - 12, popup.h - 12)
        if not inner.collidepoint(pos):
            return -1
        rel_y = pos[1] - inner.y
        row = rel_y // opt_h
        idx = int(self.scroll + row)
        if 0 <= idx < len(self.options):
            return idx
        return -1

    def _update_hover(self, pos):
        self.hover_idx = self._index_from_pos(pos)

    def wants_overlay(self):
        return self.open

    def draw(self, surf, fonts):
        if not self.rect.colliderect(surf.get_rect()):
            return

        r = self.rect
        bg = (18, 22, 32) if self.enabled else (14, 16, 22)
        draw_round_rect(surf, r, bg, radius=12)
        draw_round_rect(surf, r, (255, 255, 255, 28), radius=12, width=1)

        blit_text(surf, fonts.body, self.label, TEXT if self.enabled else MUTED2, (r.x + 12, r.y + 8))

        val_box = pygame.Rect(r.x + 10, r.y + 30, r.w - 20, r.h - 40)
        base = (28, 36, 54) if self.hover else (24, 30, 46)
        if not self.enabled:
            base = (18, 22, 32)
        draw_round_rect(surf, val_box, base, radius=10)
        draw_round_rect(surf, val_box, (255, 255, 255, 30), radius=10, width=1)

        val_color = (255, 255, 255) if (self.enabled and not self.hover) else (110, 220, 255) if self.enabled else MUTED2
        txt = fonts.body.render(self.value(), True, val_color)
        surf.blit(txt, (val_box.x + 10, val_box.y + (val_box.h - txt.get_height())//2))

        cx = val_box.right - 18
        cy = val_box.y + val_box.h//2 + 1
        pygame.draw.polygon(surf, MUTED2 if not self.enabled else MUTED, [(cx-6, cy-4), (cx+6, cy-4), (cx, cy+5)])

    def draw_overlay(self, surf, fonts):
        if not self.open:
            return
        popup = self._popup_rect()
        overlay = pygame.Surface((popup.w, popup.h), pygame.SRCALPHA)
        draw_round_rect(overlay, overlay.get_rect(), (12, 16, 26, 245), radius=12)
        draw_round_rect(overlay, overlay.get_rect(), (255, 255, 255, 40), radius=12, width=1)

        inner = pygame.Rect(6, 6, popup.w - 12, popup.h - 12)
        draw_round_rect(overlay, inner, (18, 22, 34, 220), radius=10)

        opt_h = 30
        visible = min(self.max_visible, len(self.options))
        start = self.scroll
        end = min(len(self.options), start + visible)

        for row, idx in enumerate(range(start, end)):
            rr = pygame.Rect(inner.x, inner.y + row * opt_h, inner.w, opt_h)
            is_sel = (idx == self.index)
            is_hov = (idx == self.hover_idx)

            if is_sel:
                draw_round_rect(overlay, rr.inflate(-2, -4), (60, 90, 150, 220), radius=10)
            elif is_hov:
                draw_round_rect(overlay, rr.inflate(-2, -4), (40, 55, 90, 200), radius=10)

            t = fonts.body.render(self.options[idx], True, TEXT if (is_sel or is_hov) else MUTED)
            overlay.blit(t, (rr.x + 10, rr.y + 6))

        if len(self.options) > self.max_visible:
            hint = fonts.small.render("scroll", True, MUTED2)
            overlay.blit(hint, (popup.w - 6 - hint.get_width(), 6))

        surf.blit(overlay, (popup.x, popup.y))

class Card(Widget):
    def __init__(self, rect, title, body_lines_fn, height=None):
        super().__init__(rect)
        self.title = title
        self.body_lines_fn = body_lines_fn
        if height is not None:
            self.base_rect.h = height
            self.rect.h = height

    def draw(self, surf, fonts):
        if not self.rect.colliderect(surf.get_rect()):
            return

        r = self.rect
        draw_round_rect(surf, r, (18, 22, 32), radius=14)
        draw_round_rect(surf, r, (255, 255, 255, 25), radius=14, width=1)

        blit_text(surf, fonts.h2, self.title, TEXT, (r.x + 12, r.y + 10))
        lines = self.body_lines_fn()
        yy = r.y + 40
        for s, col in lines:
            t = fonts.mono.render(s, True, col)
            surf.blit(t, (r.x + 12, yy))
            yy += 18
            if yy > r.bottom - 10:
                break

# ===========================
# Visualization lanes
# ===========================

class Lane:
    def __init__(self, name, algo_key, algo_fn, pan=0.0):
        self.name = name
        self.algo_key = algo_key
        self.algo_fn = algo_fn
        self.pan = pan

        self.arr = []
        self.base_arr = []
        self.metrics = SortMetrics()

        self.gen = None
        self.sorting = False

        self.active_i = -1
        self.active_j = -1
        self.active_k = -1
        self.pivot_idx = -1
        self.range_lo = -1
        self.range_hi = -1

        self.sorted_flags = []
        self.trail = []
        self.last_msg = ""

    def set_data(self, arr):
        self.base_arr = list(arr)
        self.arr = list(arr)
        self.sorted_flags = [False] * len(self.arr)
        self.trail.clear()
        self.reset_highlights()

    def reset_highlights(self):
        self.active_i = self.active_j = self.active_k = -1
        self.pivot_idx = -1
        self.range_lo = self.range_hi = -1

    def start(self, make_gen):
        self.arr = list(self.base_arr)
        self.sorted_flags = [False] * len(self.arr)
        self.trail.clear()
        self.metrics.reset()
        self.metrics.start()
        self.sorting = True
        self.reset_highlights()
        self.gen = make_gen(self.arr, self.metrics)
        self.last_msg = f"Sorting: {self.name}"

    def stop(self):
        self.metrics.stop()
        self.sorting = False
        self.gen = None

    def mark_sorted(self):
        ok = True
        for i in range(1, len(self.arr)):
            if self.arr[i-1] > self.arr[i]:
                ok = False
                break
        if ok:
            self.sorted_flags = [True] * len(self.arr)

# ===========================
# Main App
# ===========================

class SortingSymphonyApp:
    def __init__(self):
        if AUDIO_ENABLED and not is_headless():
            pygame.mixer.pre_init(AUDIO_SAMPLE_RATE, AUDIO_BITS, AUDIO_CHANNELS, AUDIO_BUFFER)
        pygame.init()
        pygame.display.set_caption(APP_TITLE)
        self.screen = pygame.display.set_mode((DEFAULT_W, DEFAULT_H), pygame.RESIZABLE)
        self.clock = pygame.time.Clock()

        self.mode = "single"
        self.seed = random.randint(0, 999999)
        self.rng = random.Random(self.seed)

        self.n = DEFAULT_N
        self.speed = DEFAULT_SPEED
        self.compare_fx = DEFAULT_COMPARE_FX
        self.ui_scale = 1.0

        self.bar_thickness = DEFAULT_BAR_THICKNESS
        self.bar_gap = DEFAULT_BAR_GAP
        self.glow = DEFAULT_GLOW
        self.trail_strength = DEFAULT_TRAIL
        self.height_curve = DEFAULT_HEIGHT_CURVE

        self.shuffle_type = 0

        self.sound_on = True
        self.synth = SoftSynth(enabled=AUDIO_ENABLED)
        self.synth.set_master(AUDIO_MASTER_VOL)
        self.sound_density = DEFAULT_SOUND_DENSITY
        self.synth.set_density(self.sound_density)

        self.algorithms = self._build_algorithms()
        self.algo_keys_order, self.algo_names_order = self._algo_options()

        self.single_lane = Lane("Quick (3-way)", "quick3", self.algorithms["quick3"]["fn"], pan=0.0)

        self.lanes_count = DEFAULT_LANES
        self.lanes = []
        self._init_lanes()

        self.base_data = []
        self.make_data()

        self.paused = False
        self.step_once = False

        self.fonts = FontPack(ui_scale=self.ui_scale)
        self.widgets = []
        self.panel_scroll = 0.0
        self.panel_content_h = 0
        self.panel_viewport = pygame.Rect(0, 0, 1, 1)
        self.panel_rect = pygame.Rect(0, 0, 1, 1)

        self._build_ui()

        self.last_msg = "Ready."

    # ---------- Algo registry ----------

    def _build_algorithms(self):
        def wrap_simple(fn):
            def builder(arr, m):
                return fn(arr, m, fx_compare=self.compare_fx)
            return builder

        def builder_quick3(arr, m):
            return SortLibrary.quick_3way(arr, m, fx_compare=self.compare_fx, pivot_mode="median3")

        def builder_quick3_random(arr, m):
            return SortLibrary.quick_3way(arr, m, fx_compare=self.compare_fx, pivot_mode="random")

        def builder_merge(arr, m):
            return SortLibrary.merge(arr, m, fx_compare=self.compare_fx)

        def builder_heap(arr, m):
            return SortLibrary.heap(arr, m, fx_compare=self.compare_fx)

        def builder_radix(arr, m):
            return SortLibrary.radix_256(arr, m, fx_compare=self.compare_fx)

        def builder_counting(arr, m):
            return SortLibrary.counting(arr, m, fx_compare=self.compare_fx)

        def builder_bitonic(arr, m):
            return SortLibrary.bitonic(arr, m, fx_compare=self.compare_fx)

        def builder_timsortish(arr, m):
            return SortLibrary.timsortish(arr, m, fx_compare=self.compare_fx)

        return {
            "quick3": {"name": "Quick (3-way, median3)", "fn": builder_quick3},
            "quick3r": {"name": "Quick (3-way, random)", "fn": builder_quick3_random},
            "tims": {"name": "Timsort-ish", "fn": builder_timsortish},
            "merge": {"name": "Merge (bottom-up)", "fn": builder_merge},
            "heap": {"name": "Heap", "fn": builder_heap},
            "radix": {"name": "Radix (base 256)", "fn": builder_radix},
            "count": {"name": "Counting (range small)", "fn": builder_counting},
            "shell": {"name": "Shell", "fn": wrap_simple(SortLibrary.shell)},
            "insert": {"name": "Insertion", "fn": wrap_simple(SortLibrary.insertion)},
            "select": {"name": "Selection", "fn": wrap_simple(SortLibrary.selection)},
            "comb": {"name": "Comb", "fn": wrap_simple(SortLibrary.comb)},
            "gnome": {"name": "Gnome", "fn": wrap_simple(SortLibrary.gnome)},
            "oddeven": {"name": "Odd-Even", "fn": wrap_simple(SortLibrary.odd_even)},
            "cycle": {"name": "Cycle (min writes)", "fn": wrap_simple(SortLibrary.cycle)},
            "pancake": {"name": "Pancake (flips)", "fn": wrap_simple(SortLibrary.pancake)},
            "bitonic": {"name": "Bitonic (network)", "fn": builder_bitonic},
            "cocktail": {"name": "Cocktail", "fn": wrap_simple(SortLibrary.cocktail)},
            "bubble": {"name": "Bubble (ancient)", "fn": wrap_simple(SortLibrary.bubble)},
        }

    def _algo_options(self):
        order = [
            "quick3", "quick3r", "tims", "merge", "heap", "radix", "count",
            "shell", "insert", "select", "comb", "gnome", "oddeven", "cycle", "pancake", "bitonic",
            "cocktail", "bubble",
        ]
        names = [self.algorithms[k]["name"] for k in order]
        return order, names

    # ---------- Lanes ----------

    def _init_lanes(self):
        self.lanes = []
        picks = ["quick3", "tims", "merge", "radix", "heap", "cycle"]
        for i in range(self.lanes_count):
            key = picks[i % len(picks)]
            name = self.algorithms[key]["name"]
            pan = lerp(-0.75, 0.75, i / max(1, self.lanes_count - 1))
            lane = Lane(name, key, self.algorithms[key]["fn"], pan=pan)
            self.lanes.append(lane)

    # ---------- Data ----------

    def make_data(self):
        self.shuffle()

    def shuffle(self):
        n = int(self.n)
        arr = list(range(1, n + 1))
        t = SHUFFLES[self.shuffle_type]

        if t == "Random":
            self.rng.shuffle(arr)
        elif t == "Reversed":
            arr.reverse()
        elif t == "Nearly Sorted":
            swaps = max(1, n // 20)
            for _ in range(swaps):
                i = self.rng.randrange(n)
                j = self.rng.randrange(n)
                arr[i], arr[j] = arr[j], arr[i]
        elif t == "Few Unique":
            buckets = max(4, min(32, n // 20))
            for i in range(n):
                arr[i] = (arr[i] * buckets) // n
            self.rng.shuffle(arr)
        elif t == "Sawtooth":
            period = max(8, min(64, n // 10))
            for i in range(n):
                arr[i] = (i % period) + 1
            self.rng.shuffle(arr)
        elif t == "Gaussian":
            mu = (n + 1) / 2
            sigma = n / 6
            for i in range(n):
                v = int(clamp(round(self.rng.gauss(mu, sigma)), 1, n))
                arr[i] = v
            self.rng.shuffle(arr)

        self.base_data = arr

        self.single_lane.set_data(self.base_data)
        for lane in self.lanes:
            lane.set_data(self.base_data)

        self.paused = False
        self.step_once = False
        self.last_msg = f"Shuffled: {t}"

    # ---------- Panel / UI build ----------

    def _panel_geometry(self):
        w, h = self.screen.get_size()
        panel_rect = pygame.Rect(w - PANEL_W, 0, PANEL_W, h)
        viewport = pygame.Rect(
            panel_rect.x,
            panel_rect.y + PANEL_HEADER_H,
            panel_rect.w,
            panel_rect.h - PANEL_HEADER_H - PANEL_FOOTER_H
        )
        return panel_rect, viewport

    def _build_ui(self):
        self.widgets.clear()
        self.fonts = FontPack(ui_scale=self.ui_scale)
        self.panel_rect, self.panel_viewport = self._panel_geometry()

        x = self.panel_rect.x + PAD
        y = self.panel_rect.y + PANEL_HEADER_H + PAD
        w = self.panel_rect.w - PAD*2

        def add_card(title, lines_fn, height):
            nonlocal y
            c = Card((x, y, w, height), title, lines_fn, height=height)
            self.widgets.append(c)
            y += height + 12
            return c

        def add_dd(label, opts, idx, cb, max_visible=11):
            nonlocal y
            d = Dropdown((x, y, w, 72), label, opts, idx, on_change=cb, max_visible=max_visible)
            self.widgets.append(d)
            y += 86
            return d

        def add_slider(label, vmin, vmax, value, cb, fmt=None):
            nonlocal y
            s = Slider((x, y, w, 60), label, vmin, vmax, value, on_change=cb, fmt=fmt)
            self.widgets.append(s)
            y += 72
            return s

        def add_btn(label, fn, hotkey=None):
            nonlocal y
            b = Button((x, y, w, 40), label, fn, hotkey=hotkey)
            self.widgets.append(b)
            y += 52
            return b

        def add_toggle(label, value, cb):
            nonlocal y
            t = Toggle((x, y, w, 46), label, value, on_change=cb)
            self.widgets.append(t)
            y += 58
            return t

        # Metrics card lives INSIDE the scroll (so it never covers stuff)
        def metrics_lines():
            if self.mode == "single":
                m = self.single_lane.metrics
                name = self.single_lane.name
                lines = [
                    (f"{name}", MUTED),
                    (f"time: {fmt_ms(m.elapsed_ms())}", MUTED),
                    (f"comparisons: {fmt_big(m.comparisons)}", MUTED),
                    (f"swaps:       {fmt_big(m.swaps)}", MUTED),
                    (f"writes:      {fmt_big(m.writes)}", MUTED),
                    (f"reads:       {fmt_big(m.reads)}", MUTED),
                    (f"steps:       {fmt_big(m.steps)}", MUTED),
                ]
            else:
                lanes = [self.lanes[i] for i in range(self.lanes_count)]
                ranked = sorted(lanes, key=lambda l: (0 if l.metrics.done else 1, l.metrics.elapsed_ms()))
                top = ranked[0] if ranked else None
                if top:
                    lines = [
                        (f"Leader: {top.name}", MUTED),
                        (f"time: {fmt_ms(top.metrics.elapsed_ms())}", MUTED),
                        (f"steps: {fmt_big(top.metrics.steps)}", MUTED),
                        ("", MUTED2),
                        ("Tip: drop Compare FX for smoother visuals", MUTED2),
                    ]
                else:
                    lines = [("No lanes", MUTED)]
            return lines

        add_card("Metrics", metrics_lines, height=170)

        self.btn_mode = add_btn("Toggle Mode: Single / Race (TAB)", self.toggle_mode, hotkey=pygame.K_TAB)

        self.dd_shuffle = add_dd("Shuffle Type", SHUFFLES, self.shuffle_type, self._on_shuffle)

        self.sl_size = add_slider("Size", MIN_N, MAX_N, self.n, self._on_size, fmt=lambda v: f"{int(v)}")
        self.sl_speed = add_slider("Speed", SPEED_MIN, SPEED_MAX, self.speed, self._on_speed, fmt=lambda v: f"{v:.2f}×")
        self.sl_compare = add_slider("Compare FX", 0.0, 1.0, self.compare_fx, self._on_compare, fmt=lambda v: f"{int(v*100)}%")

        self.sl_sound = add_slider("Sound Density", 0.0, 1.0, self.sound_density, self._on_sound_density, fmt=lambda v: f"{int(v*100)}%")
        self.sl_vol = add_slider("Volume", 0.0, 1.0, self.synth.master if self.synth.enabled else AUDIO_MASTER_VOL, self._on_volume, fmt=lambda v: f"{int(v*100)}%")
        self.tg_audio = add_toggle("Audio", self.sound_on and self.synth.enabled, self._on_audio_toggle)

        self.sl_thick = add_slider("Bar Thickness", 0.35, 2.6, self.bar_thickness, self._on_thick, fmt=lambda v: f"{v:.2f}×")
        self.sl_gap = add_slider("Bar Gap", 0.0, 6.0, self.bar_gap, self._on_gap, fmt=lambda v: f"{v:.1f}px")
        self.sl_glow = add_slider("Glow", 0.0, 1.0, self.glow, self._on_glow, fmt=lambda v: f"{int(v*100)}%")
        self.sl_trail = add_slider("Trail", 0.0, 1.0, self.trail_strength, self._on_trail, fmt=lambda v: f"{int(v*100)}%")
        self.sl_curve = add_slider("Height Curve", 0.35, 2.4, self.height_curve, self._on_curve, fmt=lambda v: f"{v:.2f}")

        self.dd_single_algo = add_dd("Single: Algorithm", self.algo_names_order, self.algo_keys_order.index(self.single_lane.algo_key), self._on_single_algo, max_visible=12)

        self.sl_lanes = add_slider("Race: Lane Count", MIN_LANES, MAX_LANES, self.lanes_count, self._on_lanes, fmt=lambda v: f"{int(v)}")

        self.dd_lane = []
        for i in range(MAX_LANES):
            d = add_dd(f"Lane {i+1}", self.algo_names_order, 0, lambda idx, lane=i: self._on_lane_algo(lane, idx), max_visible=12)
            self.dd_lane.append(d)

        self.btn_shuffle_now = add_btn("Shuffle (R)", self.shuffle, hotkey=pygame.K_r)
        self.btn_start = add_btn("Start / Restart (Space)", self.toggle_start, hotkey=pygame.K_SPACE)
        self.btn_pause = add_btn("Pause / Resume (P)", self.toggle_pause, hotkey=pygame.K_p)
        self.btn_step = add_btn("Step Once (.)", self.step_once_now, hotkey=pygame.K_PERIOD)
        self.btn_seed = add_btn("New Seed (N)", self.new_seed, hotkey=pygame.K_n)

        # Compute content height
        bottom = max(w.base_rect.bottom for w in self.widgets) if self.widgets else (self.panel_rect.y + PANEL_HEADER_H)
        self.panel_content_h = int(bottom - (self.panel_rect.y + PANEL_HEADER_H) + PAD)
        self._sync_lane_dropdowns()
        self._clamp_scroll()

    def _sync_lane_dropdowns(self):
        for i in range(MAX_LANES):
            if i < len(self.lanes):
                key = self.lanes[i].algo_key
                idx = self.algo_keys_order.index(key) if key in self.algo_keys_order else 0
                self.dd_lane[i].index = idx

    def _clamp_scroll(self):
        viewport_h = self.panel_viewport.h
        max_scroll = max(0, self.panel_content_h - viewport_h)
        self.panel_scroll = clamp(self.panel_scroll, 0, max_scroll)

    def _apply_scroll_to_widgets(self):
        for wgt in self.widgets:
            wgt.apply_scroll(self.panel_scroll)

            # enable/disable lane dropdowns above lane count
            if isinstance(wgt, Dropdown) and wgt in getattr(self, "dd_lane", []):
                idx = self.dd_lane.index(wgt)
                wgt.enabled = (idx < self.lanes_count)
                if not wgt.enabled:
                    wgt.open = False

        # dropdowns need screen bounds for popup flipping
        bounds = self.screen.get_rect()
        for wgt in self.widgets:
            if isinstance(wgt, Dropdown):
                wgt.set_bounds(bounds)

    def any_dropdown_open(self):
        return any(isinstance(w, Dropdown) and w.open for w in self.widgets)

    # ---------- UI callbacks ----------

    def _on_shuffle(self, idx):
        self.shuffle_type = idx
        self.shuffle()

    def _on_size(self, v):
        self.n = int(v)
        self.make_data()
        self.last_msg = f"Size={self.n}"

    def _on_speed(self, v):
        self.speed = float(v)

    def _on_compare(self, v):
        self.compare_fx = float(v)

    def _on_sound_density(self, v):
        self.sound_density = float(v)
        if self.synth.enabled:
            self.synth.set_density(self.sound_density)

    def _on_volume(self, v):
        if self.synth.enabled:
            self.synth.set_master(v)

    def _on_thick(self, v):
        self.bar_thickness = float(v)

    def _on_gap(self, v):
        self.bar_gap = float(v)

    def _on_glow(self, v):
        self.glow = float(v)

    def _on_trail(self, v):
        self.trail_strength = float(v)

    def _on_curve(self, v):
        self.height_curve = float(v)

    def _on_single_algo(self, idx):
        key = self.algo_keys_order[idx]
        self.single_lane.algo_key = key
        self.single_lane.name = self.algorithms[key]["name"]
        self.single_lane.algo_fn = self.algorithms[key]["fn"]
        self.last_msg = f"Single algo: {self.single_lane.name}"
        self.stop_all()

    def _on_lanes(self, v):
        self.lanes_count = int(v)
        old = self.lanes
        self._init_lanes()
        for i in range(min(len(old), len(self.lanes))):
            self.lanes[i].algo_key = old[i].algo_key
            self.lanes[i].name = old[i].name
            self.lanes[i].algo_fn = old[i].algo_fn
            self.lanes[i].pan = lerp(-0.75, 0.75, i / max(1, self.lanes_count - 1))

        for lane in self.lanes:
            lane.set_data(self.base_data)
        self._sync_lane_dropdowns()
        self.stop_all()
        self.last_msg = f"Lanes={self.lanes_count}"

    def _on_lane_algo(self, lane_idx, dd_idx):
        if lane_idx >= self.lanes_count:
            return
        key = self.algo_keys_order[dd_idx]
        lane = self.lanes[lane_idx]
        lane.algo_key = key
        lane.name = self.algorithms[key]["name"]
        lane.algo_fn = self.algorithms[key]["fn"]
        self.last_msg = f"Lane {lane_idx+1}: {lane.name}"
        self.stop_all()

    def _on_audio_toggle(self, v):
        self.sound_on = bool(v)
        self.last_msg = "Audio: ON" if self.sound_on else "Audio: OFF"

    # ---------- Control ----------

    def toggle_mode(self):
        self.mode = "race" if self.mode == "single" else "single"
        self.stop_all()
        self.last_msg = f"Mode: {self.mode.upper()}"

    def new_seed(self):
        self.seed = random.randint(0, 999999)
        self.rng = random.Random(self.seed)
        self.shuffle()
        self.last_msg = f"Seed: {self.seed}"

    def toggle_pause(self):
        self.paused = not self.paused
        self.last_msg = "Paused" if self.paused else "Resumed"

    def step_once_now(self):
        self.step_once = True
        self.paused = True

    def toggle_start(self):
        if self.is_sorting():
            self.start_all(restart=True)
        else:
            self.start_all(restart=False)

    def stop_all(self):
        self.single_lane.stop()
        for lane in self.lanes:
            lane.stop()
        self.paused = False
        self.step_once = False

    def start_all(self, restart=False):
        self.single_lane.set_data(self.base_data)
        for lane in self.lanes:
            lane.set_data(self.base_data)

        def make_gen_for_lane(lane: Lane):
            return lane.algo_fn

        if self.mode == "single":
            self.single_lane.start(make_gen_for_lane(self.single_lane))
            self.last_msg = f"Sorting: {self.single_lane.name}"
        else:
            for i in range(self.lanes_count):
                lane = self.lanes[i]
                lane.start(make_gen_for_lane(lane))
            self.last_msg = "Race started."

        self.paused = False
        self.step_once = False

    def is_sorting(self):
        if self.mode == "single":
            return self.single_lane.sorting
        return any(self.lanes[i].sorting for i in range(self.lanes_count))

    # ---------- Events / audio / trails ----------

    def _value_norm(self, arr, idx):
        if idx < 0 or idx >= len(arr):
            return 0.0
        mn = min(arr) if arr else 1
        mx = max(2, max(arr)) if arr else 2
        v = arr[idx]
        return (v - mn) / max(1, (mx - mn))

    def _trail_add(self, lane: Lane, idx, intensity):
        if idx < 0 or idx >= len(lane.arr):
            return
        lane.trail.append([idx, float(intensity)])

    def _trail_decay(self, lane: Lane, dt):
        if not lane.trail:
            return
        base = lerp(0.72, 0.94, self.trail_strength)
        decay = base ** (dt * 60.0)
        newt = []
        for idx, it in lane.trail:
            it *= decay
            if it > 0.06:
                newt.append([idx, it])
        if len(newt) > 1200:
            newt = newt[-1200:]
        lane.trail = newt

    def _apply_event(self, lane: Lane, ev: SortEvent):
        if ev.msg:
            lane.last_msg = ev.msg

        lane.active_i = lane.active_j = lane.active_k = -1
        pan = lane.pan if self.mode == "race" else 0.0

        if ev.kind == "compare":
            lane.active_i = ev.i
            lane.active_j = ev.j
            lane.range_lo = ev.lo
            lane.range_hi = ev.hi
            lane.pivot_idx = ev.pivot if ev.pivot != -1 else lane.pivot_idx

            if self.sound_on and self.synth.enabled:
                if len(lane.arr) <= 360:
                    v = self._value_norm(lane.arr, ev.i if ev.i != -1 else 0)
                    self.synth.event_sound("compare", v, pan=pan)

            self._trail_add(lane, ev.i, 1.0)
            self._trail_add(lane, ev.j, 1.0)

        elif ev.kind == "swap":
            lane.active_i = ev.i
            lane.active_j = ev.j
            lane.range_lo = ev.lo if ev.lo != -1 else lane.range_lo
            lane.range_hi = ev.hi if ev.hi != -1 else lane.range_hi
            lane.pivot_idx = ev.pivot if ev.pivot != -1 else lane.pivot_idx

            if self.sound_on and self.synth.enabled:
                v = 0.5 * (self._value_norm(lane.arr, ev.i) + self._value_norm(lane.arr, ev.j))
                self.synth.event_sound("swap", v, pan=pan)

            self._trail_add(lane, ev.i, 1.0)
            self._trail_add(lane, ev.j, 1.0)

        elif ev.kind == "write":
            lane.active_k = ev.k
            lane.range_lo = ev.lo if ev.lo != -1 else lane.range_lo
            lane.range_hi = ev.hi if ev.hi != -1 else lane.range_hi

            if self.sound_on and self.synth.enabled:
                v = self._value_norm(lane.arr, ev.k if ev.k != -1 else 0)
                self.synth.event_sound("write", v, pan=pan)

            self._trail_add(lane, ev.k, 1.0)

        elif ev.kind == "pivot":
            lane.pivot_idx = ev.pivot
            lane.range_lo = ev.lo
            lane.range_hi = ev.hi
            self._trail_add(lane, lane.pivot_idx, 1.0)

        elif ev.kind in ("range", "gap", "select", "key", "read"):
            idx = ev.i if ev.i != -1 else (ev.k if ev.k != -1 else 0)
            self._trail_add(lane, idx, 0.8)

        elif ev.kind == "done":
            lane.stop()
            lane.mark_sorted()
            if self.sound_on and self.synth.enabled:
                self.synth.play_tone(220.0, 60, 0.10, pan=pan)
                self.synth.play_tone(277.2, 60, 0.10, pan=pan)
                self.synth.play_tone(329.6, 60, 0.10, pan=pan)

    # ---------- Update loop ----------

    def update_sorting(self, dt):
        if self.paused and not self.step_once:
            if self.mode == "single":
                self._trail_decay(self.single_lane, dt)
            else:
                for i in range(self.lanes_count):
                    self._trail_decay(self.lanes[i], dt)
            return

        steps = int((self.speed ** 1.35) * 2)
        steps = int(clamp(steps, 1, 5000))
        if self.step_once:
            steps = 1

        if self.mode == "single":
            lane = self.single_lane
            if lane.sorting and lane.gen:
                for _ in range(steps):
                    try:
                        ev = next(lane.gen)
                    except StopIteration:
                        ev = SortEvent("done")
                    self._apply_event(lane, ev)
                    if ev.kind == "done":
                        break
            self._trail_decay(lane, dt)
        else:
            active_lanes = [self.lanes[i] for i in range(self.lanes_count) if self.lanes[i].sorting]
            if not active_lanes:
                return
            per_lane = max(1, steps // max(1, len(active_lanes)))
            for lane in active_lanes:
                for _ in range(per_lane):
                    try:
                        ev = next(lane.gen)
                    except StopIteration:
                        ev = SortEvent("done")
                    self._apply_event(lane, ev)
                    if ev.kind == "done":
                        break
                self._trail_decay(lane, dt)

        if self.step_once:
            self.step_once = False

    # ---------- Input ----------

    def handle_events(self):
        # layout must be current for accurate hit tests
        self.panel_rect, self.panel_viewport = self._panel_geometry()
        self._clamp_scroll()
        self._apply_scroll_to_widgets()

        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                pygame.quit()
                sys.exit(0)

            elif e.type == pygame.VIDEORESIZE:
                self.screen = pygame.display.set_mode((e.w, e.h), pygame.RESIZABLE)
                self.panel_scroll = 0.0
                self._build_ui()
                continue

            elif e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    pygame.quit()
                    sys.exit(0)
                if e.key == pygame.K_UP:
                    self.speed = clamp(self.speed * 1.15, SPEED_MIN, SPEED_MAX)
                    self.sl_speed.set_value(self.speed)
                if e.key == pygame.K_DOWN:
                    self.speed = clamp(self.speed / 1.15, SPEED_MIN, SPEED_MAX)
                    self.sl_speed.set_value(self.speed)
                if e.key == pygame.K_LEFT:
                    self.n = int(clamp(self.n - 25, MIN_N, MAX_N))
                    self.sl_size.set_value(self.n)
                if e.key == pygame.K_RIGHT:
                    self.n = int(clamp(self.n + 25, MIN_N, MAX_N))
                    self.sl_size.set_value(self.n)

            # Panel scrolling
            if e.type == pygame.MOUSEWHEEL:
                mx, my = pygame.mouse.get_pos()
                if self.panel_viewport.collidepoint((mx, my)) and not self.any_dropdown_open():
                    self.panel_scroll -= e.y * PANEL_SCROLL_STEP
                    self._clamp_scroll()
                    self._apply_scroll_to_widgets()
                    continue  # don't also pass to widgets

            # Feed events to widgets (scrollable area is clipped; widgets off-screen won't collide anyway)
            for w in self.widgets:
                w.handle(e)

            # click outside closes dropdowns (global)
            if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                if not any(isinstance(w, Dropdown) and w.open and (w.rect.collidepoint(e.pos) or w._popup_rect().collidepoint(e.pos)) for w in self.widgets if isinstance(w, Dropdown)):
                    for w in self.widgets:
                        if isinstance(w, Dropdown):
                            w.open = False

    # ---------- Rendering ----------

    def draw(self):
        surf = self.screen
        w, h = surf.get_size()
        surf.fill(BG)

        vis_rect = pygame.Rect(0, 0, w - PANEL_W, h)
        self.panel_rect, self.panel_viewport = self._panel_geometry()

        self._draw_visual(surf, vis_rect)
        self._draw_panel(surf, self.panel_rect, self.panel_viewport)

        # overlays on top, no clip
        for wgt in self.widgets:
            if hasattr(wgt, "wants_overlay") and wgt.wants_overlay():
                wgt.draw_overlay(surf, self.fonts)

        pygame.display.flip()

    def _draw_visual(self, surf, rect):
        title = "Sorting Symphony"
        mode_txt = f"MODE: {self.mode.upper()}"
        blit_text(surf, self.fonts.h1, title, TEXT, (PAD, PAD))
        blit_text(surf, self.fonts.body, mode_txt, ACCENT2, (PAD, PAD + 28))
        hint = "Space=start/restart • P=pause • R=shuffle • .=step • TAB=mode • arrows=size/speed"
        blit_text(surf, self.fonts.small, hint, MUTED, (PAD, PAD + 52))

        if self.mode == "single":
            lane_rect = pygame.Rect(rect.x, rect.y + 80, rect.w, rect.h - 100)
            self._draw_lane(surf, self.single_lane, lane_rect, show_label=True)
        else:
            top = rect.y + 80
            bottom = rect.bottom - PAD
            usable_h = bottom - top
            lane_h = usable_h / max(1, self.lanes_count)
            self._draw_leaderboard(surf, rect)
            for i in range(self.lanes_count):
                lr = pygame.Rect(rect.x, int(top + i*lane_h), rect.w, int(lane_h))
                self._draw_lane(surf, self.lanes[i], lr, show_label=True)

    def _draw_leaderboard(self, surf, rect):
        lanes = [self.lanes[i] for i in range(self.lanes_count)]
        ranked = sorted(lanes, key=lambda l: (0 if l.metrics.done else 1, l.metrics.elapsed_ms()))
        x = PAD
        y = rect.y + 82
        box = pygame.Rect(x, y, rect.w - PAD*2, 46)
        bg = pygame.Surface((box.w, box.h), pygame.SRCALPHA)
        draw_round_rect(bg, bg.get_rect(), (10, 14, 22, 160), radius=12)
        draw_round_rect(bg, bg.get_rect(), (255, 255, 255, 35), radius=12, width=1)
        surf.blit(bg, (box.x, box.y))

        tx = box.x + 12
        ty = box.y + 12
        s = " | ".join([f"{i+1}.{l.name.split('(')[0].strip()} {fmt_ms(l.metrics.elapsed_ms())}" for i, l in enumerate(ranked[:6])])
        t = self.fonts.small.render(s, True, MUTED)
        surf.blit(t, (tx, ty))

    def _draw_lane(self, surf, lane: Lane, rect, show_label=True):
        if show_label:
            name = lane.name
            status = "DONE" if lane.metrics.done else ("RUN" if lane.sorting else "READY")
            ms = lane.metrics.elapsed_ms()
            left = rect.x + PAD
            top = rect.y + 6
            blit_text(surf, self.fonts.body_b, name, TEXT, (left, top))
            blit_text(surf, self.fonts.small, f"{status} • {fmt_ms(ms)} • steps {fmt_big(lane.metrics.steps)}", MUTED, (left, top + 22))

        arr = lane.arr
        n = len(arr)
        if n <= 0:
            return

        left = rect.x + PAD
        right = rect.right - PAD
        top = rect.y + 52
        bottom = rect.bottom - 10
        usable_w = max(1, right - left)
        usable_h = max(1, bottom - top)

        if lane.range_lo != -1 and lane.range_hi != -1:
            lo = int(clamp(lane.range_lo, 0, n-1))
            hi = int(clamp(lane.range_hi, 0, n-1))
            shade_x0 = left + int((lo / n) * usable_w)
            shade_x1 = left + int(((hi + 1) / n) * usable_w)
            shade = pygame.Surface((max(1, shade_x1 - shade_x0), usable_h), pygame.SRCALPHA)
            shade.fill((80, 120, 255, 22))
            surf.blit(shade, (shade_x0, top))

        trail_map = None
        if n <= 900:
            trail_map = [0.0] * n
            for idx, it in lane.trail:
                if 0 <= idx < n:
                    trail_map[idx] = max(trail_map[idx], it)

        mx = max(2, max(arr))
        mn = min(arr)
        denom = max(1, mx - mn)

        base_bw = usable_w / n
        bw = base_bw * self.bar_thickness
        gap = self.bar_gap

        if bw >= 2.0:
            for i, v in enumerate(arr):
                t = (v - mn) / denom
                t = exp_curve(t, self.height_curve)
                bh = int(lerp(6, usable_h, t))
                x = left + i * base_bw
                y = bottom - bh
                wbar = max(1, int(bw - gap))
                rr = pygame.Rect(int(x), int(y), wbar + 1, bh)

                c = BAR_BASE
                if lane.sorted_flags and lane.sorted_flags[i]:
                    c = BAR_SORTED
                if i == lane.active_i or i == lane.active_j:
                    c = BAR_ACTIVE
                if i == lane.pivot_idx and lane.pivot_idx != -1:
                    c = BAR_PIVOT
                if i == lane.active_k and lane.active_k != -1:
                    c = BAR_ACTIVE2

                glow = 0.0
                if trail_map is not None:
                    glow = trail_map[i] * self.glow

                if glow > 0.08:
                    g = int(120 * glow)
                    glow_s = pygame.Surface((rr.w + 10, rr.h + 10), pygame.SRCALPHA)
                    pygame.draw.rect(glow_s, (160, 220, 255, g), glow_s.get_rect(), border_radius=10)
                    surf.blit(glow_s, (rr.x - 5, rr.y - 5))

                pygame.draw.rect(surf, c, rr, border_radius=max(1, int(min(10, bw * 0.25))))
        elif bw >= 1.0:
            thickness = max(1, int(bw))
            for i, v in enumerate(arr):
                t = (v - mn) / denom
                t = exp_curve(t, self.height_curve)
                bh = int(lerp(6, usable_h, t))
                x = int(left + i * base_bw)

                c = BAR_BASE
                if lane.sorted_flags and lane.sorted_flags[i]:
                    c = BAR_SORTED
                if i == lane.active_i or i == lane.active_j:
                    c = BAR_ACTIVE
                if i == lane.pivot_idx and lane.pivot_idx != -1:
                    c = BAR_PIVOT
                if i == lane.active_k and lane.active_k != -1:
                    c = BAR_ACTIVE2

                pygame.draw.line(surf, c, (x, bottom), (x, bottom - bh), thickness)
        else:
            cols = int(usable_w)
            if cols <= 1:
                return
            step = n / cols
            for cidx in range(cols):
                i = int(cidx * step)
                if i >= n:
                    break
                v = arr[i]
                t = (v - mn) / denom
                t = exp_curve(t, self.height_curve)
                bh = int(lerp(6, usable_h, t))
                x = left + cidx

                color = BAR_BASE
                if i == lane.active_i or i == lane.active_j:
                    color = BAR_ACTIVE
                if i == lane.pivot_idx and lane.pivot_idx != -1:
                    color = BAR_PIVOT
                if i == lane.active_k and lane.active_k != -1:
                    color = BAR_ACTIVE2

                pygame.draw.line(surf, color, (x, bottom), (x, bottom - bh), 1)

    def _draw_panel(self, surf, rect, viewport):
        draw_round_rect(surf, rect, PANEL_BG, radius=0)
        pygame.draw.line(surf, (255, 255, 255, 40), (rect.x, rect.y), (rect.x, rect.bottom), 1)

        # header
        blit_text(surf, self.fonts.h2, "Controls", TEXT, (rect.x + PAD, PAD))
        blit_text(surf, self.fonts.small, f"seed {self.seed}", MUTED, (rect.x + PAD, PAD + 22))
        blit_text(surf, self.fonts.small, "scroll: mouse wheel over panel", MUTED2, (rect.x + PAD, PAD + 40))

        # live labels
        self.btn_pause.label = "Resume (P)" if self.paused else "Pause / Resume (P)"
        self.btn_start.label = "Restart (Space)" if self.is_sorting() else "Start / Restart (Space)"

        # ensure widget rects reflect current scroll
        self._apply_scroll_to_widgets()

        # clip widgets to viewport
        old_clip = surf.get_clip()
        surf.set_clip(viewport)

        for wgt in self.widgets:
            if not wgt.rect.colliderect(viewport):
                continue
            wgt.draw(surf, self.fonts)

        surf.set_clip(old_clip)

        # scrollbar
        self._draw_scrollbar(surf, viewport)

        # footer status
        footer = pygame.Rect(rect.x, rect.bottom - PANEL_FOOTER_H, rect.w, PANEL_FOOTER_H)
        bar = pygame.Surface((footer.w, footer.h), pygame.SRCALPHA)
        bar.fill((8, 10, 16, 170))
        surf.blit(bar, footer.topleft)
        pygame.draw.line(surf, (255, 255, 255, 25), (footer.x, footer.y), (footer.right, footer.y), 1)

        if self.last_msg:
            blit_text(surf, self.fonts.body, self.last_msg, ACCENT2, (footer.x + PAD, footer.y + 7))

    def _draw_scrollbar(self, surf, viewport):
        content_h = max(1, self.panel_content_h)
        view_h = max(1, viewport.h)
        if content_h <= view_h:
            return

        track = pygame.Rect(viewport.right - 10, viewport.y + 6, 6, viewport.h - 12)
        pygame.draw.rect(surf, (255, 255, 255, 25), track, border_radius=9)

        max_scroll = max(1, content_h - view_h)
        t = self.panel_scroll / max_scroll
        thumb_h = max(24, int(track.h * (view_h / content_h)))
        thumb_y = int(track.y + t * (track.h - thumb_h))
        thumb = pygame.Rect(track.x, thumb_y, track.w, thumb_h)
        pygame.draw.rect(surf, (180, 220, 255), thumb, border_radius=9)

    # ---------- Main loop ----------

    def run(self):
        while True:
            dt = self.clock.tick(FPS) / 1000.0
            self.handle_events()
            self.update_sorting(dt)
            self.draw()

def main():
    app = SortingSymphonyApp()
    app.run()

if __name__ == "__main__":
    main()
