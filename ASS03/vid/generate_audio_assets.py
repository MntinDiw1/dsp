#!/usr/bin/env python3
"""Generate 100% original, copyright-free audio assets using pure-Python DSP.

All musical cues share a cohesive C-major / A-minor 90s infomercial palette
(warm Rhodes electric piano, Karplus-Strong nylon ukulele/guitar, wooden marimba,
warm upright bass, and light brushed percussion) so the entire video feels
scored as one unified commercial:

  - assets/music_scn1_problem.wav : Wry 90s "problem" A-minor Rhodes & bass (92 BPM)
  - assets/music_scn2_idea.wav    : Bright lightbulb G7 -> Cmaj9 Rhodes + vibraphone swell
  - assets/office_music.wav       : Cheerful corporate ukulele/marimba/bass jingle (122 BPM)
  - assets/music_scn3_frantic.wav : Driving comedic hustle/panic groove for ULTRA typing (158 BPM)
  - assets/music_scn4_smug.wav    : Silky smooth lounge-bossa Rhodes/guitar for coffee sip (102 BPM)
  - assets/music_outro_cta.wav    : Upbeat 90s infomercial CTA jingle bed with resolved end chime
  - assets/office_ambience.wav    : Subtle, organic indoor office room-tone ambience

Pure Python standard library only (zero external dependencies).
"""

from __future__ import annotations

import array
import json
import math
import random
import wave
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ASSETS_DIR = SCRIPT_DIR / "assets"
CONFIG_PATH = SCRIPT_DIR / "edit_config.json"
SR = 48000


def note_freq(midi: int) -> float:
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))


def write_stereo_wav(path: Path, left: list[float], right: list[float], peak_target: float = 0.86) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    peak = max(max((abs(x) for x in left), default=1e-9), max((abs(x) for x in right), default=1e-9))
    scale = peak_target / max(peak, 1e-9)
    interleaved = array.array("h")
    for l_val, r_val in zip(left, right):
        li = max(-32767, min(32767, int(math.tanh(l_val * scale) * 32767)))
        ri = max(-32767, min(32767, int(math.tanh(r_val * scale) * 32767)))
        interleaved.append(li)
        interleaved.append(ri)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(interleaved.tobytes())


def add_karplus_pluck(
    buf_l: list[float],
    buf_r: list[float],
    start_s: float,
    freq: float,
    dur_s: float,
    amp: float,
    pan: float,
    damping: float,
    rng: random.Random,
    warmth: float = 0.22,
) -> None:
    """Warm nylon-string ukulele/bossa-guitar pluck via Karplus-Strong physical modeling."""
    period = max(2, int(round(SR / freq)))
    n_samples = int(dur_s * SR)
    i0 = int(start_s * SR)
    if i0 >= len(buf_l) or n_samples <= 0:
        return
    n_samples = min(n_samples, len(buf_l) - i0)

    ring = [0.0] * period
    prev = 0.0
    for k in range(period):
        x = rng.uniform(-1.0, 1.0)
        prev = 0.58 * prev + 0.42 * x
        ring[k] = prev
    mean_v = sum(ring) / period
    ring = [v - mean_v for v in ring]

    gain_l = amp * math.cos((pan + 1.0) * math.pi * 0.25)
    gain_r = amp * math.sin((pan + 1.0) * math.pi * 0.25)

    attack_n = max(1, int(0.003 * SR))
    release_n = max(1, int(0.035 * SR))
    idx = 0
    lp_state = 0.0
    for n in range(n_samples):
        nxt = idx + 1 if idx + 1 < period else 0
        val = ring[idx]
        ring[idx] = damping * (0.52 * val + 0.48 * ring[nxt])
        idx = nxt

        lp_state = warmth * lp_state + (1.0 - warmth) * val
        env = 1.0
        if n < attack_n:
            env = n / attack_n
        elif n > n_samples - release_n:
            env = (n_samples - n) / release_n
        out = lp_state * env
        buf_l[i0 + n] += out * gain_l
        buf_r[i0 + n] += out * gain_r


def add_rhodes_note(
    buf_l: list[float],
    buf_r: list[float],
    start_s: float,
    freq: float,
    dur_s: float,
    amp: float,
    pan: float = 0.0,
    tremolo_hz: float = 3.2,
    tremolo_depth: float = 0.12,
    tine_brightness: float = 0.14,
) -> None:
    """Warm 90s Rhodes electric piano tone (soft fundamental + decaying bell-tine + gentle stereo tremolo)."""
    i0 = int(start_s * SR)
    n_samples = min(int(dur_s * SR), len(buf_l) - i0)
    if n_samples <= 0 or i0 >= len(buf_l):
        return
    gain_l = amp * math.cos((pan + 1.0) * math.pi * 0.25)
    gain_r = amp * math.sin((pan + 1.0) * math.pi * 0.25)

    w1 = 2.0 * math.pi * freq / SR
    w2 = 2.0 * math.pi * (freq * 2.0) / SR
    w3 = 2.0 * math.pi * (freq * 3.0) / SR
    w_tine = 2.0 * math.pi * (freq * 7.0) / SR
    w_tr = 2.0 * math.pi * tremolo_hz / SR

    tau1 = max(0.35, dur_s * 0.85) * SR
    tau2 = 0.22 * SR
    tau_tine = 0.045 * SR
    att = max(1, int(0.010 * SR))
    rel = max(1, int(0.060 * SR))

    for n in range(n_samples):
        if n < att:
            env = n / att
        elif n > n_samples - rel:
            env = (n_samples - n) / rel
        else:
            env = 1.0
        tone = (
            math.sin(w1 * n) * math.exp(-n / tau1)
            + 0.22 * math.sin(w2 * n) * math.exp(-n / tau2)
            + 0.06 * math.sin(w3 * n) * math.exp(-n / (0.12 * SR))
            + tine_brightness * math.sin(w_tine * n) * math.exp(-n / tau_tine)
        )
        tr_l = 1.0 + tremolo_depth * math.sin(w_tr * n)
        tr_r = 1.0 - tremolo_depth * math.sin(w_tr * n)
        val = tone * env
        buf_l[i0 + n] += val * gain_l * tr_l
        buf_r[i0 + n] += val * gain_r * tr_r


def add_marimba_note(
    buf_l: list[float],
    buf_r: list[float],
    start_s: float,
    freq: float,
    dur_s: float,
    amp: float,
    pan: float,
    decay_s: float = 0.21,
) -> None:
    """Warm wooden marimba / vibraphone bar hit."""
    i0 = int(start_s * SR)
    n_samples = min(int(dur_s * SR), len(buf_l) - i0)
    if n_samples <= 0 or i0 >= len(buf_l):
        return
    gain_l = amp * math.cos((pan + 1.0) * math.pi * 0.25)
    gain_r = amp * math.sin((pan + 1.0) * math.pi * 0.25)
    w1 = 2.0 * math.pi * freq / SR
    w2 = 2.0 * math.pi * (freq * 2.0) / SR
    w4 = 2.0 * math.pi * (freq * 3.98) / SR
    tau1 = decay_s * SR
    tau2 = 0.08 * SR
    tau4 = 0.035 * SR
    att = max(1, int(0.0035 * SR))
    for n in range(n_samples):
        a = (n / att) if n < att else 1.0
        s = (
            math.sin(w1 * n) * math.exp(-n / tau1)
            + 0.09 * math.sin(w2 * n) * math.exp(-n / tau2)
            + 0.16 * math.sin(w4 * n) * math.exp(-n / tau4)
        )
        out = s * a
        buf_l[i0 + n] += out * gain_l
        buf_r[i0 + n] += out * gain_r


def add_bass_note(
    buf_l: list[float],
    buf_r: list[float],
    start_s: float,
    freq: float,
    dur_s: float,
    amp: float,
    decay_s: float = 0.34,
) -> None:
    """Warm plucked acoustic upright bass."""
    i0 = int(start_s * SR)
    n_samples = min(int(dur_s * SR), len(buf_l) - i0)
    if n_samples <= 0 or i0 >= len(buf_l):
        return
    w1 = 2.0 * math.pi * freq / SR
    w2 = 2.0 * math.pi * (freq * 2.0) / SR
    w3 = 2.0 * math.pi * (freq * 3.0) / SR
    tau1 = decay_s * SR
    tau2 = 0.14 * SR
    att = max(1, int(0.008 * SR))
    rel = max(1, int(0.030 * SR))
    for n in range(n_samples):
        a = (n / att) if n < att else (1.0 if n < n_samples - rel else (n_samples - n) / rel)
        s = (
            math.sin(w1 * n) * math.exp(-n / tau1)
            + 0.28 * math.sin(w2 * n) * math.exp(-n / tau2)
            + 0.08 * math.sin(w3 * n) * math.exp(-n / (0.06 * SR))
        )
        out = s * a * amp * 0.707
        buf_l[i0 + n] += out
        buf_r[i0 + n] += out


def add_shaker(
    buf_l: list[float],
    buf_r: list[float],
    start_s: float,
    amp: float,
    pan: float,
    rng: random.Random,
    accent: bool = False,
) -> None:
    """Soft crisp brushed shaker/rim percussion hit."""
    dur_s = 0.055 if accent else 0.036
    i0 = int(start_s * SR)
    n_samples = min(int(dur_s * SR), len(buf_l) - i0)
    if n_samples <= 0 or i0 >= len(buf_l):
        return
    gain_l = amp * math.cos((pan + 1.0) * math.pi * 0.25)
    gain_r = amp * math.sin((pan + 1.0) * math.pi * 0.25)
    tau = (0.014 if accent else 0.009) * SR
    att = max(1, int(0.004 * SR))
    prev1 = 0.0
    prev2 = 0.0
    for n in range(n_samples):
        x = rng.uniform(-1.0, 1.0)
        hp = x - 0.82 * prev1
        bp = 0.55 * hp + 0.45 * prev2
        prev1 = x
        prev2 = bp
        env = ((n / att) if n < att else 1.0) * math.exp(-n / tau)
        out = bp * env
        buf_l[i0 + n] += out * gain_l
        buf_r[i0 + n] += out * gain_r


def add_soft_kick(buf_l: list[float], buf_r: list[float], start_s: float, amp: float) -> None:
    """Warm, punchy acoustic kick drum thump for upbeat rhythms."""
    dur_s = 0.13
    i0 = int(start_s * SR)
    n_samples = min(int(dur_s * SR), len(buf_l) - i0)
    if n_samples <= 0 or i0 >= len(buf_l):
        return
    phase = 0.0
    for n in range(n_samples):
        t = n / SR
        freq = 54.0 + 78.0 * math.exp(-t / 0.022)
        phase += 2.0 * math.pi * freq / SR
        env = math.exp(-t / 0.042)
        out = math.sin(phase) * env * amp * 0.707
        buf_l[i0 + n] += out
        buf_r[i0 + n] += out


def apply_short_room_reverb(buf_l: list[float], buf_r: list[float], wet: float = 0.18) -> None:
    """Light, warm early reflections so instruments blend into one cohesive space."""
    n = len(buf_l)
    taps_l = [(int(0.017 * SR), 0.45), (int(0.031 * SR), 0.30), (int(0.047 * SR), 0.18)]
    taps_r = [(int(0.021 * SR), 0.45), (int(0.037 * SR), 0.30), (int(0.053 * SR), 0.18)]
    orig_l = buf_l[:]
    orig_r = buf_r[:]
    for d, g in taps_l:
        for i in range(d, n):
            buf_l[i] += wet * g * orig_r[i - d]
    for d, g in taps_r:
        for i in range(d, n):
            buf_r[i] += wet * g * orig_l[i - d]


# ---------------------------------------------------------------------------
# Cue 1: Scene 1 — Wry 90s "Has this ever happened to you?" A-minor Rhodes
# ---------------------------------------------------------------------------
def generate_scn1_problem_music(out_path: Path, total_sec: float = 8.0) -> None:
    rng = random.Random(1001)
    bpm = 92.0
    beat = 60.0 / bpm
    n_total = int(total_sec * SR)
    buf_l = [0.0] * n_total
    buf_r = [0.0] * n_total

    # Mildly gloomy/exasperated Better-Call-Saul minor progression: Am7 -> Fmaj7 -> Dm7 -> E7
    chords = [
        ([57, 60, 64, 67], 45, 52),  # Am7
        ([53, 57, 60, 64], 41, 48),  # Fmaj7
        ([50, 57, 60, 65], 50, 45),  # Dm7
        ([52, 56, 59, 62], 40, 47),  # E7
    ]
    # Plodding little wry sighing top notes
    top_notes = [
        (0, 0.5, 72), (0, 2.5, 71),
        (1, 0.5, 69), (1, 2.5, 67),
        (2, 0.5, 65), (2, 2.5, 64),
        (3, 0.5, 64), (3, 2.0, 62),
    ]

    for bar in range(4):
        bar_t = bar * 4 * beat
        if bar_t >= total_sec:
            break
        notes, root_m, fifth_m = chords[bar % 4]
        # Warm rolled Rhodes chord on beat 1 & gentle re-voice on beat 3
        for idx, m in enumerate(notes):
            add_rhodes_note(buf_l, buf_r, bar_t + idx * 0.025, note_freq(m), 2.2 * beat, 0.22, pan=-0.12 + idx * 0.08, tine_brightness=0.09)
            add_rhodes_note(buf_l, buf_r, bar_t + 2.0 * beat + idx * 0.02, note_freq(m), 1.9 * beat, 0.16, pan=-0.12 + idx * 0.08, tine_brightness=0.07)

        # Plodding mellow bass
        add_bass_note(buf_l, buf_r, bar_t + 0.0 * beat, note_freq(root_m), 1.7 * beat, 0.42, decay_s=0.55)
        add_bass_note(buf_l, buf_r, bar_t + 2.0 * beat, note_freq(fifth_m), 1.6 * beat, 0.34, decay_s=0.48)

        # Very soft lazy brushed pulse
        for q in range(4):
            add_shaker(buf_l, buf_r, bar_t + q * beat, amp=0.07 if q in (1, 3) else 0.035, pan=0.15 if q % 2 else -0.15, rng=rng, accent=(q in (1, 3)))

    for bar, b_off, midi in top_notes:
        t = (bar * 4 + b_off) * beat
        if t < total_sec:
            add_marimba_note(buf_l, buf_r, t, note_freq(midi), 0.7, 0.16, pan=0.22, decay_s=0.35)

    apply_short_room_reverb(buf_l, buf_r, wet=0.22)
    write_stereo_wav(out_path, buf_l, buf_r, peak_target=0.84)
    print(f"Generated scn1 problem music: {out_path} ({total_sec:.2f}s)")


# ---------------------------------------------------------------------------
# Cue 2: Scene 2 — Cheeky "But what if..." lightbulb pivot (G7 -> Cmaj9 swell)
# ---------------------------------------------------------------------------
def generate_scn2_idea_music(out_path: Path, total_sec: float = 3.5) -> None:
    n_total = int(total_sec * SR)
    buf_l = [0.0] * n_total
    buf_r = [0.0] * n_total

    # Warm expectant G9sus4 chord right as he sits up (0.05s)
    for idx, m in enumerate([55, 60, 62, 65, 69]):
        add_rhodes_note(buf_l, buf_r, 0.04 + idx * 0.035, note_freq(m), 1.15, 0.22, pan=-0.2 + idx * 0.1, tine_brightness=0.14)
    add_bass_note(buf_l, buf_r, 0.04, note_freq(43), 0.95, 0.40, decay_s=0.55)

    # Sparkly ascending vibraphone/marimba "lightbulb!" arpeggio right around "But what if..." (0.65s..1.4s)
    arp = [(0.55, 74), (0.72, 76), (0.89, 79), (1.06, 83), (1.24, 84)]
    for idx, (t, m) in enumerate(arp):
        add_marimba_note(buf_l, buf_r, t, note_freq(m), 1.0, 0.24 + idx * 0.02, pan=-0.25 + idx * 0.12, decay_s=0.45)

    # Bright hopeful Cmaj9 resolution blooming right into Scene 3!
    for idx, m in enumerate([60, 64, 67, 71, 74]):
        add_rhodes_note(buf_l, buf_r, 1.15 + idx * 0.03, note_freq(m), 2.1, 0.24, pan=-0.2 + idx * 0.1, tine_brightness=0.16)
    add_bass_note(buf_l, buf_r, 1.15, note_freq(48), 2.0, 0.42, decay_s=0.75)

    apply_short_room_reverb(buf_l, buf_r, wet=0.25)
    write_stereo_wav(out_path, buf_l, buf_r, peak_target=0.84)
    print(f"Generated scn2 lightbulb music: {out_path} ({total_sec:.2f}s)")


# ---------------------------------------------------------------------------
# Cue 3a: Scene 3 (Slow typing) — Happy upbeat corporate office ukulele/marimba
# ---------------------------------------------------------------------------
def generate_office_music(out_path: Path, total_bars: int = 8) -> None:
    rng = random.Random(4053)
    bpm = 122.0
    beat = 60.0 / bpm
    total_sec = total_bars * 4 * beat + 1.0
    n_total = int(total_sec * SR)
    buf_l = [0.0] * n_total
    buf_r = [0.0] * n_total

    chords = [
        ([67, 60, 64, 72], 48, 43),  # C major
        ([67, 59, 62, 67], 43, 50),  # G major
        ([69, 60, 64, 69], 45, 52),  # A minor
        ([69, 60, 65, 69], 41, 48),  # F major
    ]
    strum_pattern = [
        (0.0, True, 0.34, 1.4),
        (1.0, True, 0.24, 0.7),
        (1.5, False, 0.20, 0.6),
        (2.5, False, 0.23, 0.7),
        (3.0, True, 0.28, 0.7),
        (3.5, False, 0.21, 0.6),
    ]
    melody_phrase = [
        (0, 0.0, 76, 0.34), (0, 0.5, 79, 0.28), (0, 1.0, 84, 0.36), (0, 1.5, 79, 0.26),
        (0, 2.0, 81, 0.32), (0, 2.5, 79, 0.26), (0, 3.0, 76, 0.32),
        (1, 0.0, 74, 0.34), (1, 0.5, 79, 0.28), (1, 1.0, 83, 0.36), (1, 1.5, 79, 0.26),
        (1, 2.0, 81, 0.32), (1, 2.5, 79, 0.26), (1, 3.0, 74, 0.30),
        (2, 0.0, 76, 0.34), (2, 0.5, 81, 0.28), (2, 1.0, 84, 0.36), (2, 1.5, 83, 0.28),
        (2, 2.0, 81, 0.32), (2, 2.5, 79, 0.26), (2, 3.0, 76, 0.32),
        (3, 0.0, 77, 0.34), (3, 0.5, 81, 0.28), (3, 1.0, 84, 0.36), (3, 1.5, 81, 0.26),
        (3, 2.0, 79, 0.30), (3, 2.5, 76, 0.26), (3, 3.0, 74, 0.28), (3, 3.5, 76, 0.28),
    ]

    for bar in range(total_bars):
        bar_t = bar * 4 * beat
        strings, root_m, fifth_m = chords[bar % 4]
        for b_off, is_down, vel, d_beats in strum_pattern:
            order = strings if is_down else list(reversed(strings))
            t_base = bar_t + b_off * beat
            for s_idx, midi in enumerate(order):
                add_karplus_pluck(
                    buf_l, buf_r, t_base + s_idx * 0.013, note_freq(midi),
                    d_beats * beat, vel * 0.42, pan=-0.26, damping=0.992, rng=rng,
                )
        add_bass_note(buf_l, buf_r, bar_t + 0.0 * beat, note_freq(root_m), 1.2 * beat, 0.44)
        add_bass_note(buf_l, buf_r, bar_t + 2.0 * beat, note_freq(fifth_m), 0.9 * beat, 0.36)
        add_bass_note(buf_l, buf_r, bar_t + 3.0 * beat, note_freq(root_m), 0.8 * beat, 0.32)
        for eighth in range(8):
            is_accent = eighth in (2, 6)
            add_shaker(buf_l, buf_r, bar_t + eighth * 0.5 * beat, 0.14 if is_accent else 0.06, 0.18 if (eighth % 2 == 0) else -0.18, rng, accent=is_accent)

    for cycle in range(total_bars // 4):
        for rel_bar, b_off, midi, vel in melody_phrase:
            t_note = (cycle * 4 + rel_bar) * 4 * beat + b_off * beat
            add_marimba_note(buf_l, buf_r, t_note, note_freq(midi), 0.62, vel, pan=0.25)

    apply_short_room_reverb(buf_l, buf_r, wet=0.18)
    write_stereo_wav(out_path, buf_l, buf_r, peak_target=0.85)
    print(f"Generated happy office music: {out_path} ({total_sec:.2f}s)")


# ---------------------------------------------------------------------------
# Cue 3b: Scene 3 (Fast ULTRA typing) — Frantic comedic productivity hustle!
# ---------------------------------------------------------------------------
def generate_scn3_frantic_music(out_path: Path, total_bars: int = 8) -> None:
    rng = random.Random(3003)
    bpm = 158.0
    beat = 60.0 / bpm
    total_sec = total_bars * 4 * beat + 0.5
    n_total = int(total_sec * SR)
    buf_l = [0.0] * n_total
    buf_r = [0.0] * n_total

    # Energetic frantic comedy-chase/hustle progression: Am -> G -> F -> E7 -> C -> G -> Dm -> G7
    chords = [
        ([69, 72, 76], 45, 52),  # Am
        ([67, 71, 74], 43, 50),  # G
        ([65, 69, 72], 41, 48),  # F
        ([64, 68, 71], 40, 47),  # E
    ]
    # Rapid staccato comedic marimba ostinato (classic "busy worker panic" vibe)
    ostinato_offsets = [0, 1, 2, 1, 2, 1, 0, 2]

    for bar in range(total_bars):
        bar_t = bar * 4 * beat
        triad, root_m, fifth_m = chords[bar % 4]
        # Driving 4-on-the-floor soft kick + brisk offbeat shakers
        for q in range(4):
            add_soft_kick(buf_l, buf_r, bar_t + q * beat, 0.34 if q in (0, 2) else 0.22)
        for eighth in range(8):
            is_acc = eighth in (2, 6)
            add_shaker(buf_l, buf_r, bar_t + eighth * 0.5 * beat, 0.18 if is_acc else 0.08, 0.22 if eighth % 2 else -0.22, rng, accent=is_acc)
            # Staccato marimba hustle pulse
            m = triad[ostinato_offsets[eighth]] + (12 if eighth == 4 else 0)
            add_marimba_note(buf_l, buf_r, bar_t + eighth * 0.5 * beat, note_freq(m), 0.26, 0.27 if eighth % 2 == 0 else 0.21, pan=0.22 if eighth % 2 == 0 else -0.22, decay_s=0.11)
        # Bouncy double-time walking bass
        add_bass_note(buf_l, buf_r, bar_t + 0.0 * beat, note_freq(root_m), 0.85 * beat, 0.44, decay_s=0.20)
        add_bass_note(buf_l, buf_r, bar_t + 1.0 * beat, note_freq(fifth_m), 0.85 * beat, 0.36, decay_s=0.18)
        add_bass_note(buf_l, buf_r, bar_t + 2.0 * beat, note_freq(root_m + 12), 0.85 * beat, 0.40, decay_s=0.20)
        add_bass_note(buf_l, buf_r, bar_t + 3.0 * beat, note_freq(fifth_m), 0.85 * beat, 0.36, decay_s=0.18)
        # Crisp choppy ukulele offbeat stabs
        for b_off in (0.5, 1.5, 2.5, 3.5):
            for s_idx, m in enumerate(triad):
                add_karplus_pluck(buf_l, buf_r, bar_t + b_off * beat + s_idx * 0.008, note_freq(m), 0.35 * beat, 0.14, pan=-0.25, damping=0.985, rng=rng)

    apply_short_room_reverb(buf_l, buf_r, wet=0.14)
    write_stereo_wav(out_path, buf_l, buf_r, peak_target=0.85)
    print(f"Generated scn3 frantic hustle music: {out_path} ({total_sec:.2f}s)")


# ---------------------------------------------------------------------------
# Cue 4: Scene 4 — Smooth smug 90s lounge-bossa executive victory (102 BPM)
# ---------------------------------------------------------------------------
def generate_scn4_smug_music(out_path: Path, total_bars: int = 6) -> None:
    rng = random.Random(4004)
    bpm = 102.0
    beat = 60.0 / bpm
    total_sec = total_bars * 4 * beat + 1.0
    n_total = int(total_sec * SR)
    buf_l = [0.0] * n_total
    buf_r = [0.0] * n_total

    # Silky executive lounge-bossa progression: Cmaj7 -> Am9 -> Dm9 -> G13
    chords = [
        ([60, 64, 67, 71], 48, 43),  # Cmaj7
        ([57, 60, 64, 67], 45, 52),  # Am7
        ([57, 60, 64, 69], 50, 45),  # Dm9
        ([55, 59, 64, 65], 43, 50),  # G13
    ]
    # Classic bossa nova syncopated chord rhythm (beats 1, 2.5, 4)
    bossa_hits = [(0.0, 1.8, 0.24), (1.5, 1.2, 0.18), (3.0, 1.1, 0.20)]

    for bar in range(total_bars):
        bar_t = bar * 4 * beat
        notes, root_m, fifth_m = chords[bar % 4]

        # Warm velvety Rhodes comping
        for b_off, d_b, vel in bossa_hits:
            for idx, m in enumerate(notes):
                add_rhodes_note(
                    buf_l, buf_r, bar_t + b_off * beat + idx * 0.018, note_freq(m),
                    d_b * beat, vel, pan=-0.18 + idx * 0.12, tremolo_hz=3.5, tremolo_depth=0.14, tine_brightness=0.11,
                )

        # Gentle nylon bossa guitar plucks on syncopations
        for b_off in (0.0, 1.5, 2.5, 3.5):
            for idx, m in enumerate(notes[:3]):
                add_karplus_pluck(
                    buf_l, buf_r, bar_t + b_off * beat + idx * 0.014, note_freq(m),
                    0.9 * beat, 0.14, pan=-0.30, damping=0.992, rng=rng, warmth=0.30,
                )

        # Classic bossa bass (1, 2.5, 3, 4.5)
        add_bass_note(buf_l, buf_r, bar_t + 0.0 * beat, note_freq(root_m), 1.4 * beat, 0.42, decay_s=0.45)
        add_bass_note(buf_l, buf_r, bar_t + 1.5 * beat, note_freq(fifth_m), 0.45 * beat, 0.28, decay_s=0.25)
        add_bass_note(buf_l, buf_r, bar_t + 2.0 * beat, note_freq(fifth_m), 1.4 * beat, 0.36, decay_s=0.45)
        add_bass_note(buf_l, buf_r, bar_t + 3.5 * beat, note_freq(root_m), 0.45 * beat, 0.28, decay_s=0.25)

        # Silky smooth brushed bossa shaker
        for eighth in range(8):
            add_shaker(buf_l, buf_r, bar_t + eighth * 0.5 * beat, 0.11 if eighth in (2, 6) else 0.05, 0.20 if eighth % 2 else -0.20, rng, accent=(eighth in (2, 6)))

    # Smooth little triumphant vibraphone motif in bars 0-3
    smug_motif = [
        (0, 0.0, 76), (0, 1.5, 79), (0, 2.5, 83),
        (1, 0.5, 81), (1, 2.0, 79), (1, 3.0, 76),
        (2, 0.0, 77), (2, 1.5, 81), (2, 3.0, 79),
        (3, 0.0, 74), (3, 1.5, 76), (3, 2.5, 79),
    ]
    for bar, b_off, midi in smug_motif:
        if bar < total_bars:
            add_marimba_note(buf_l, buf_r, (bar * 4 + b_off) * beat, note_freq(midi), 0.85, 0.18, pan=0.28, decay_s=0.38)

    apply_short_room_reverb(buf_l, buf_r, wet=0.22)
    write_stereo_wav(out_path, buf_l, buf_r, peak_target=0.84)
    print(f"Generated scn4 smug lounge-bossa music: {out_path} ({total_sec:.2f}s)")


# ---------------------------------------------------------------------------
# Cue 5: Outro — Upbeat 90s Infomercial CTA Jingle Bed + Resolved End Chime
# ---------------------------------------------------------------------------
def generate_outro_cta_music(out_path: Path, target_dur: float = 9.27) -> None:
    rng = random.Random(5005)
    # Pick tempo so 4.5 bars land the classic resolved G7 -> Cmaj9 jingle button cleanly near the end!
    bpm = 118.0
    beat = 60.0 / bpm
    total_sec = max(target_dur + 0.5, 10.5)
    n_total = int(total_sec * SR)
    buf_l = [0.0] * n_total
    buf_r = [0.0] * n_total

    # Classic sunny 90s Better-Call-Saul infomercial bed: C -> G -> Am -> F (4 bars = ~8.14s) + Cmaj9 button!
    chords = [
        ([60, 64, 67, 72], 48, 43),  # C
        ([59, 62, 67, 71], 43, 50),  # G
        ([60, 64, 69, 72], 45, 52),  # Am
        ([60, 65, 69, 72], 41, 48),  # F
    ]

    for bar in range(4):
        bar_t = bar * 4 * beat
        notes, root_m, fifth_m = chords[bar % 4]

        # Warm upbeat Rhodes bed (subtle enough that fast disclaimer speech stays 100% intelligible!)
        for idx, m in enumerate(notes):
            add_rhodes_note(buf_l, buf_r, bar_t + idx * 0.015, note_freq(m), 2.1 * beat, 0.20, pan=-0.15 + idx * 0.10, tine_brightness=0.10)
            add_rhodes_note(buf_l, buf_r, bar_t + 2.0 * beat + idx * 0.015, note_freq(m), 1.9 * beat, 0.16, pan=-0.15 + idx * 0.10, tine_brightness=0.09)

        # Light buoyant ukulele strums on beats 1, 2.5, 3
        for b_off, vel in ((0.0, 0.22), (1.5, 0.15), (2.5, 0.16), (3.0, 0.19)):
            for idx, m in enumerate(notes):
                add_karplus_pluck(buf_l, buf_r, bar_t + b_off * beat + idx * 0.012, note_freq(m), 0.9 * beat, vel * 0.42, pan=-0.26, damping=0.991, rng=rng)

        # Crisp walking bass & light groove
        add_bass_note(buf_l, buf_r, bar_t + 0.0 * beat, note_freq(root_m), 1.3 * beat, 0.40)
        add_bass_note(buf_l, buf_r, bar_t + 2.0 * beat, note_freq(fifth_m), 1.1 * beat, 0.34)
        add_bass_note(buf_l, buf_r, bar_t + 3.0 * beat, note_freq(root_m), 0.9 * beat, 0.30)
        add_soft_kick(buf_l, buf_r, bar_t + 0.0 * beat, 0.22)
        add_soft_kick(buf_l, buf_r, bar_t + 2.0 * beat, 0.18)

        for eighth in range(8):
            add_shaker(buf_l, buf_r, bar_t + eighth * 0.5 * beat, 0.11 if eighth in (2, 6) else 0.045, 0.18 if eighth % 2 else -0.18, rng, accent=(eighth in (2, 6)))

    # Classic bright 90s infomercial cadence button right at ~8.14s..9.25s ("Call 1-800-IIR-FILTER today!")
    btn_t = 4 * 4 * beat  # ~8.136s
    # Quick G7 pickup -> bright Cmaj9 resolved chord + ascending bell chime!
    for idx, m in enumerate([59, 62, 65, 67]):
        add_rhodes_note(buf_l, buf_r, btn_t + idx * 0.012, note_freq(m), 0.45, 0.22, pan=-0.15 + idx * 0.10, tine_brightness=0.14)
    add_bass_note(buf_l, buf_r, btn_t, note_freq(43), 0.42, 0.38)

    res_t = btn_t + 0.42  # ~8.56s (right on "today!")
    for idx, m in enumerate([60, 64, 67, 71, 74]):
        add_rhodes_note(buf_l, buf_r, res_t + idx * 0.022, note_freq(m), 1.6, 0.26, pan=-0.20 + idx * 0.10, tine_brightness=0.18)
    for idx, m in enumerate([76, 79, 84]):
        add_marimba_note(buf_l, buf_r, res_t + 0.04 + idx * 0.07, note_freq(m), 1.2, 0.26, pan=0.15 + idx * 0.08, decay_s=0.50)
    add_bass_note(buf_l, buf_r, res_t, note_freq(48), 1.4, 0.44, decay_s=0.65)
    add_soft_kick(buf_l, buf_r, res_t, 0.26)

    apply_short_room_reverb(buf_l, buf_r, wet=0.20)
    write_stereo_wav(out_path, buf_l, buf_r, peak_target=0.85)
    print(f"Generated outro CTA jingle bed: {out_path} ({total_sec:.2f}s)")


# ---------------------------------------------------------------------------
# Continuous subtle indoor office ambience bed
# ---------------------------------------------------------------------------
def generate_pink_channel(n_samples: int, seed: int) -> list[float]:
    rng = random.Random(seed)
    b0 = b1 = b2 = b3 = b4 = b5 = b6 = 0.0
    hp_a = math.exp(-2.0 * math.pi * 85.0 / SR)
    lp_a = math.exp(-2.0 * math.pi * 880.0 / SR)
    hp_prev_x = hp_prev_y = lp1 = lp2 = 0.0
    murm_lp1 = murm_lp2 = 0.0
    murm_a = math.exp(-2.0 * math.pi * 420.0 / SR)

    out = [0.0] * n_samples
    w_drift1 = 2.0 * math.pi * 0.09 / SR
    w_drift2 = 2.0 * math.pi * 0.21 / SR
    phase_offset = rng.uniform(0.0, 2.0 * math.pi)

    for i in range(n_samples):
        white = rng.uniform(-1.0, 1.0)
        b0 = 0.99886 * b0 + white * 0.0555179
        b1 = 0.99332 * b1 + white * 0.0750759
        b2 = 0.96900 * b2 + white * 0.1538520
        b3 = 0.86650 * b3 + white * 0.3104856
        b4 = 0.55000 * b4 + white * 0.5329522
        b5 = -0.7616 * b5 - white * 0.0168980
        pink = (b0 + b1 + b2 + b3 + b4 + b5 + b6 + white * 0.5362) * 0.11
        b6 = white * 0.115926

        hp = hp_a * (hp_prev_y + pink - hp_prev_x)
        hp_prev_x = pink
        hp_prev_y = hp
        lp1 = (1.0 - lp_a) * hp + lp_a * lp1
        lp2 = (1.0 - lp_a) * lp1 + lp_a * lp2

        murm_lp1 = (1.0 - murm_a) * hp + murm_a * murm_lp1
        murm_lp2 = (1.0 - murm_a) * murm_lp1 + murm_a * murm_lp2
        swell = 0.5 + 0.5 * math.sin(w_drift2 * i + phase_offset)
        drift = 1.0 + 0.08 * math.sin(w_drift1 * i + phase_offset)
        out[i] = (lp2 * drift) + 0.18 * murm_lp2 * swell
    return out


def generate_office_ambience(out_path: Path, loop_sec: float = 14.0, total_sec: float = 50.0) -> None:
    n_loop = int(loop_sec * SR)
    xfade_n = int(1.5 * SR)
    n_gen = n_loop + xfade_n

    raw_l = generate_pink_channel(n_gen, seed=101)
    raw_r = generate_pink_channel(n_gen, seed=202)

    loop_l = [0.0] * n_loop
    loop_r = [0.0] * n_loop
    for i in range(n_loop):
        mid = 0.65 * (raw_l[i] + raw_r[i]) * 0.5
        loop_l[i] = mid + 0.35 * raw_l[i]
        loop_r[i] = mid + 0.35 * raw_r[i]

    for i in range(xfade_n):
        t = i / xfade_n
        w_in = math.sin(t * math.pi * 0.5)
        w_out = math.cos(t * math.pi * 0.5)
        tail_l = 0.65 * (raw_l[n_loop + i] + raw_r[n_loop + i]) * 0.5 + 0.35 * raw_l[n_loop + i]
        tail_r = 0.65 * (raw_l[n_loop + i] + raw_r[n_loop + i]) * 0.5 + 0.35 * raw_r[n_loop + i]
        loop_l[i] = loop_l[i] * w_in + tail_l * w_out
        loop_r[i] = loop_r[i] * w_in + tail_r * w_out

    n_total = int(total_sec * SR)
    full_l = [loop_l[i % n_loop] for i in range(n_total)]
    full_r = [loop_r[i % n_loop] for i in range(n_total)]

    write_stereo_wav(out_path, full_l, full_r, peak_target=0.25)
    print(f"Generated general office ambience: {out_path} ({total_sec:.2f}s)")


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    outro_dur = 9.27
    if CONFIG_PATH.exists():
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        ev = cfg.get("clips", {}).get("endVoiceover", {})
        if "start" in ev and "end" in ev:
            outro_dur = max(3.0, float(ev["end"]) - float(ev["start"]))

    generate_scn1_problem_music(ASSETS_DIR / "music_scn1_problem.wav", total_sec=8.0)
    generate_scn2_idea_music(ASSETS_DIR / "music_scn2_idea.wav", total_sec=3.5)
    generate_office_music(ASSETS_DIR / "office_music.wav", total_bars=8)
    generate_scn3_frantic_music(ASSETS_DIR / "music_scn3_frantic.wav", total_bars=8)
    generate_scn4_smug_music(ASSETS_DIR / "music_scn4_smug.wav", total_bars=6)
    generate_outro_cta_music(ASSETS_DIR / "music_outro_cta.wav", target_dur=outro_dur)
    generate_office_ambience(ASSETS_DIR / "office_ambience.wav", loop_sec=14.0, total_sec=50.0)


if __name__ == "__main__":
    main()
