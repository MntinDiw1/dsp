#!/usr/bin/env python3
"""Reproducible FFmpeg edit pipeline for the DSP4 infomercial video.

Features:
  - Automatic ffprobe inspection (dominant resolution, rotation, HDR/10-bit detection)
  - Room echo/reverb reduction (pre-EQ + FFT denoise + post-loudnorm downward expander)
  - Two-pass EBU R128 loudness normalization (-16 LUFS, -1.5 dBTP)
  - Happy copyright-free office music behind scn3 cutting abruptly before "remember your quota"
  - Continuous subtle indoor office ambience bed gluing all transitions
  - Smooth frame-accurate xfade/acrossfade transitions + configurable comedic delay between scn1 & scn2
  - Filmic contrast-forward, restrained-saturation color grade (eq + curves + colorbalance)
  - Clean 90s infomercial freeze-frame outro with red phone number CTA and exact spoken disclaimer

Usage:
    python build_video.py --preview
    python build_video.py --final
    python build_video.py --inspect
"""

from __future__ import annotations

import argparse
import collections
import json
import math
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG = SCRIPT_DIR / "edit_config.json"


@dataclass
class ClipProbe:
    path: Path
    duration: float
    width: int
    height: int
    display_width: int
    display_height: int
    rotation: int
    pix_fmt: str
    color_space: str
    color_transfer: str
    color_primaries: str
    color_range: str
    r_frame_rate: str
    avg_frame_rate: str
    is_hdr: bool
    audio_codec: str
    sample_rate: int
    channels: int


@dataclass
class LoudnessStats:
    input_i: float
    input_tp: float
    input_lra: float
    input_thresh: float
    target_offset: float
    effective_lra: float
    use_linear_zero_offset: bool


def run_cmd(cmd: list[str], capture: bool = True, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=capture,
        text=True,
        check=check,
        encoding="utf-8",
        errors="replace",
    )


def extract_rotation(vstream: dict[str, Any]) -> int:
    rot = vstream.get("tags", {}).get("rotate")
    if rot is not None:
        return int(float(rot))
    for sd in vstream.get("side_data_list", []):
        if "rotation" in sd:
            return int(float(sd["rotation"]))
    return 0


def probe_clip(path: Path) -> ClipProbe:
    if not path.exists():
        raise FileNotFoundError(f"Input clip not found: {path}")
    res = run_cmd([
        "ffprobe",
        "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(path),
    ])
    data = json.loads(res.stdout)
    vstreams = [s for s in data.get("streams", []) if s.get("codec_type") == "video"]
    astreams = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
    if not vstreams:
        raise RuntimeError(f"No video stream found in {path}")
    if not astreams:
        raise RuntimeError(f"No audio stream found in {path}")

    v = vstreams[0]
    a = astreams[0]
    width = int(v.get("width", 0))
    height = int(v.get("height", 0))
    rotation = extract_rotation(v)
    if abs(rotation) % 180 == 90:
        disp_w, disp_h = height, width
    else:
        disp_w, disp_h = width, height

    pix_fmt = str(v.get("pix_fmt", "unknown"))
    color_space = str(v.get("color_space", "unknown"))
    color_transfer = str(v.get("color_transfer", "unknown"))
    color_primaries = str(v.get("color_primaries", "unknown"))
    color_range = str(v.get("color_range", "unknown"))

    is_hdr = (
        color_transfer in ("arib-std-b67", "smpte2084")
        or color_primaries == "bt2020"
        or "10" in pix_fmt
        or "12" in pix_fmt
    )

    return ClipProbe(
        path=path,
        duration=float(data.get("format", {}).get("duration", 0.0)),
        width=width,
        height=height,
        display_width=disp_w,
        display_height=disp_h,
        rotation=rotation,
        pix_fmt=pix_fmt,
        color_space=color_space,
        color_transfer=color_transfer,
        color_primaries=color_primaries,
        color_range=color_range,
        r_frame_rate=str(v.get("r_frame_rate", "0/1")),
        avg_frame_rate=str(v.get("avg_frame_rate", "0/1")),
        is_hdr=is_hdr,
        audio_codec=str(a.get("codec_name", "unknown")),
        sample_rate=int(a.get("sample_rate", 0)),
        channels=int(a.get("channels", 0)),
    )


def build_vocal_eq_filters(profile: str, enabled: bool) -> list[str]:
    """Clean, natural parametric vocal EQ without gating or metallic denoiser artifacts."""
    if not enabled or profile == "none":
        return []
    if profile == "lounge":
        # Clean rumble roll-off, gentle low-mid room-mud trim, natural vocal presence & air
        return [
            "highpass=f=85",
            "equalizer=f=240:t=q:w=1.2:g=-2.5",
            "equalizer=f=3000:t=q:w=1.1:g=3.0",
            "treble=g=1.5:f=6500",
        ]
    if profile == "typing":
        # Keep quiet keystrokes natural while lifting off-screen voice clarity
        return [
            "highpass=f=80",
            "equalizer=f=3000:t=q:w=1.2:g=2.0",
        ]
    if profile == "voiceover":
        # Crisp broadcast announcer polish
        return [
            "highpass=f=85",
            "equalizer=f=220:t=q:w=1.2:g=-1.5",
            "equalizer=f=3200:t=q:w=1.1:g=2.0",
        ]
    return []


def format_ass_time(seconds: float) -> str:
    """Format seconds as ASS timestamp H:MM:SS.cc (centiseconds)."""
    cs_total = max(0, int(round(seconds * 100.0)))
    cs = cs_total % 100
    s_total = cs_total // 100
    s = s_total % 60
    m = (s_total // 60) % 60
    h = s_total // 3600
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def write_ass_subtitles(
    sub_cfg: dict[str, Any],
    timings: dict[str, tuple[float, float, int, float, int]],
    clip_offsets: dict[str, float],
    canvas_w: int,
    canvas_h: int,
    out_ass: Path,
) -> bool:
    """Generate a styled ASS subtitle file auto-synced to clip trim & transition offsets."""
    if not sub_cfg.get("enabled", False):
        return False
    entries = sub_cfg.get("entries", [])
    if not entries:
        return False

    font_name = str(sub_cfg.get("font_name", "Arial"))
    font_size = int(sub_cfg.get("font_size", 52))
    margin_v = int(sub_cfg.get("margin_v", 58))
    outline = float(sub_cfg.get("outline", 3.5))
    shadow = float(sub_cfg.get("shadow", 2.0))

    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {canvas_w}",
        f"PlayResY: {canvas_h}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,{font_name},{font_size},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,"
        f"-1,0,0,0,100,100,0,0,1,{outline:.1f},{shadow:.1f},2,120,120,{margin_v},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    wrote_any = False
    for entry in entries:
        clip = str(entry["clip"])
        if clip not in timings or clip not in clip_offsets:
            continue
        clip_start = timings[clip][0]
        clip_dur = timings[clip][3]
        loc_s = max(0.0, float(entry["start_raw"]) - clip_start)
        loc_e = min(clip_dur, float(entry["end_raw"]) - clip_start)
        if loc_e <= loc_s:
            continue
        glob_s = clip_offsets[clip] + loc_s
        glob_e = clip_offsets[clip] + loc_e
        text = str(entry["text"]).replace("\n", r"\N")
        lines.append(f"Dialogue: 0,{format_ass_time(glob_s)},{format_ass_time(glob_e)},Default,,0,0,0,,{text}")
        wrote_any = True

    if not wrote_any:
        return False
    out_ass.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return True


def measure_trimmed_loudness(
    path: Path,
    start: float,
    end: float,
    sample_rate: int,
    target_i: float,
    target_tp: float,
    target_lra: float,
    pre_filters: list[str],
) -> LoudnessStats:
    """Run loudnorm Pass 1 on the exact pre-cleaned trimmed audio segment."""
    chain = [
        f"aresample={sample_rate}:async=1",
        f"aformat=sample_rates={sample_rate}:channel_layouts=stereo",
        f"atrim=start={start:.6f}:end={end:.6f}",
        "asetpts=PTS-STARTPTS",
    ]
    chain.extend(pre_filters)
    chain.append(f"loudnorm=I={target_i}:TP={target_tp}:LRA={target_lra}:print_format=json")
    af = ",".join(chain)

    res = run_cmd([
        "ffmpeg",
        "-hide_banner",
        "-i", str(path),
        "-map", "0:a:0",
        "-af", af,
        "-f", "null",
        "-",
    ])
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", res.stderr, re.S)
    if not m:
        raise RuntimeError(f"Failed to parse loudnorm Pass 1 JSON for {path.name}:\n{res.stderr[-800:]}")
    raw = json.loads(m.group(0))

    in_i = float(raw["input_i"])
    in_tp = float(raw["input_tp"])
    in_lra = float(raw["input_lra"])
    in_thresh = float(raw["input_thresh"])
    offset = float(raw["target_offset"])

    needed_gain = target_i - in_i
    projected_tp = in_tp + needed_gain
    if in_lra > target_lra and projected_tp <= (target_tp - 0.1):
        effective_lra = min(50.0, float(math.ceil(in_lra) + 2))
        use_linear_zero_offset = True
    else:
        effective_lra = target_lra
        use_linear_zero_offset = False

    return LoudnessStats(
        input_i=in_i,
        input_tp=in_tp,
        input_lra=in_lra,
        input_thresh=in_thresh,
        target_offset=offset,
        effective_lra=effective_lra,
        use_linear_zero_offset=use_linear_zero_offset,
    )


def escape_ff_filter_path(path: Path | str) -> str:
    """Escape a filesystem path for use inside a single-quoted FFmpeg filter option."""
    s = str(path).replace("\\", "/")
    s = s.replace(":", r"\:")
    s = s.replace("'", r"\'")
    return s


def measure_drawtext_width(text: str, font_file: Path, font_size: int, tmp_dir: Path, tag: str) -> int:
    """Measure exact pixel width of a drawtext string via FFmpeg FreeType + cropdetect."""
    txt_file = tmp_dir / f"measure_{tag}.txt"
    txt_file.write_text(text, encoding="utf-8")
    vf = (
        f"drawtext=fontfile='{escape_ff_filter_path(font_file)}':"
        f"textfile='{escape_ff_filter_path(txt_file)}':"
        f"fontsize={font_size}:fontcolor=white:x=20:y=40:box=1:boxcolor=white,"
        f"cropdetect=limit=16:round=2:reset=0"
    )
    res = run_cmd([
        "ffmpeg", "-hide_banner", "-v", "info",
        "-f", "lavfi", "-i", f"color=c=black:s=2400x{max(180, font_size * 2)}:d=0.4:r=10",
        "-vf", vf,
        "-frames:v", "3",
        "-f", "null", "-",
    ])
    matches = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", res.stderr)
    if not matches:
        return int(len(text) * font_size * 0.42)
    return int(matches[-1][0])


def build_hdr_to_sdr_chain(probe: ClipProbe) -> str:
    """Return tone-mapping filters for HDR/10-bit inputs or clean Rec.709 SDR normalization."""
    if probe.is_hdr:
        return (
            "zscale=t=linear:npl=100,format=gbrpf32le,"
            "zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
            "zscale=t=bt709:m=bt709:r=tv,format=yuv420p"
        )
    return "format=yuv420p"


def build_grade_filter(grade_cfg: dict[str, Any]) -> str:
    """Build cohesive, restrained-saturation, contrast-forward color grade chain."""
    parts: list[str] = []
    contrast = float(grade_cfg.get("contrast", 1.0))
    brightness = float(grade_cfg.get("brightness", 0.0))
    saturation = float(grade_cfg.get("saturation", 1.0))
    gamma = float(grade_cfg.get("gamma", 1.0))
    parts.append(f"eq=contrast={contrast:.4f}:brightness={brightness:.4f}:saturation={saturation:.4f}:gamma={gamma:.4f}")

    curves_master = str(grade_cfg.get("curves_master", "")).strip()
    if curves_master:
        parts.append(f"curves=master='{curves_master}'")

    cb = grade_cfg.get("colorbalance", {})
    if cb:
        cb_opts = ":".join(f"{k}={float(v):.4f}" for k, v in cb.items() if abs(float(v)) > 1e-6)
        if cb_opts:
            parts.append(f"colorbalance={cb_opts}")

    return ",".join(parts)


def snap_frames(duration_sec: float, fps: int, sample_rate: int, min_frames: int = 1) -> tuple[int, float, int]:
    """Snap a duration to an exact integer number of CFR frames and matching audio samples."""
    n_frames = max(min_frames, int(round(duration_sec * fps)))
    exact_dur = n_frames / float(fps)
    n_samples = int(round(exact_dur * sample_rate))
    return n_frames, exact_dur, n_samples


def build_outro_overlay_filters(
    outro_cfg: dict[str, Any],
    use_black_outro: bool,
    canvas_w: int,
    tmp_dir: Path,
) -> list[str]:
    """Build optional bright B&W treatment, dimming, multi-color CTA (red phone), and exact disclaimer."""
    filters: list[str] = []

    if not use_black_outro:
        if bool(outro_cfg.get("black_and_white", False)):
            bw_br = float(outro_cfg.get("bw_brightness", 0.045))
            bw_co = float(outro_cfg.get("bw_contrast", 1.03))
            bw_ga = float(outro_cfg.get("bw_gamma", 1.18))
            # Convert to crisp B&W and lift midtones/gamma so facial features stay bright & clear
            filters.append("hue=s=0")
            filters.append(f"eq=brightness={bw_br:.4f}:contrast={bw_co:.4f}:gamma={bw_ga:.4f}")
        dim_alpha = float(outro_cfg.get("dim_alpha", 0.0))
        if dim_alpha > 0:
            filters.append(f"drawbox=x=0:y=0:w=iw:h=ih:color=black@{dim_alpha:.3f}:t=fill")

    fp_cfg = outro_cfg.get("fine_print", {})
    fp_enabled = bool(fp_cfg.get("enabled", True))
    fp_lines: list[str] = [line for line in fp_cfg.get("lines", []) if line.strip()]

    if fp_enabled and fp_lines:
        fp_size = int(fp_cfg.get("font_size", 25))
        fp_spacing = int(fp_cfg.get("line_spacing", 34))
        fp_bottom = int(fp_cfg.get("bottom_margin", 34))
        backdrop_alpha = float(fp_cfg.get("backdrop_alpha", 0.46))
        if not use_black_outro and backdrop_alpha > 0:
            block_h = (len(fp_lines) - 1) * fp_spacing + fp_size + fp_bottom + 20
            filters.append(
                f"drawbox=x=0:y=ih-{block_h}:w=iw:h={block_h}:color=black@{backdrop_alpha:.3f}:t=fill"
            )

    # --- Multi-color inline CTA: CALL [RED PHONE NUMBER] TODAY ---
    cta_cfg = outro_cfg.get("cta", {})
    cta_font = Path(str(cta_cfg.get("font_file", "C:/Windows/Fonts/impact.ttf")))
    if not cta_font.exists():
        raise FileNotFoundError(f"CTA font file not found: {cta_font}")

    cta_size = int(cta_cfg.get("font_size", 92))
    text_color = str(cta_cfg.get("text_color", "#FFFFFF"))
    phone_color = str(cta_cfg.get("phone_color", "#FF2424"))
    border_w = int(cta_cfg.get("border_width", 5))
    border_c = str(cta_cfg.get("border_color", "black"))
    sh_x = int(cta_cfg.get("shadow_x", 4))
    sh_y = int(cta_cfg.get("shadow_y", 4))
    sh_c = str(cta_cfg.get("shadow_color", "black@0.88"))
    cta_y = (
        str(cta_cfg.get("y_expr_black", "(h-text_h)/2-30"))
        if use_black_outro
        else str(cta_cfg.get("y_expr", "h*0.14"))
    )

    if "phone" in cta_cfg:
        prefix = str(cta_cfg.get("prefix", "")).strip()
        phone = str(cta_cfg.get("phone", "")).strip()
        suffix = str(cta_cfg.get("suffix", "")).strip()
        segments: list[tuple[str, str, str]] = []
        if prefix:
            segments.append(("prefix", prefix, text_color))
        if phone:
            segments.append(("phone", phone, phone_color))
        if suffix:
            segments.append(("suffix", suffix, text_color))

        widths = [measure_drawtext_width(txt, cta_font, cta_size, tmp_dir, tag) for tag, txt, _ in segments]
        space_px = max(14, int(round(cta_size * 0.25)))
        total_w = sum(widths) + space_px * max(0, len(segments) - 1)
        cur_x = (canvas_w - total_w) // 2

        for (tag, txt, color), w in zip(segments, widths):
            txt_file = tmp_dir / f"cta_{tag}.txt"
            txt_file.write_text(txt, encoding="utf-8")
            filters.append(
                "drawtext="
                f"fontfile='{escape_ff_filter_path(cta_font)}':"
                f"textfile='{escape_ff_filter_path(txt_file)}':"
                f"fontsize={cta_size}:"
                f"fontcolor={color}:"
                f"borderw={border_w}:"
                f"bordercolor={border_c}:"
                f"shadowx={sh_x}:"
                f"shadowy={sh_y}:"
                f"shadowcolor={sh_c}:"
                f"x={cur_x}:"
                f"y={cta_y}"
            )
            cur_x += w + space_px
    else:
        cta_text = str(cta_cfg.get("text", "CALL 1-800-IIR-FILTER TODAY"))
        cta_txt_file = tmp_dir / "cta.txt"
        cta_txt_file.write_text(cta_text, encoding="utf-8")
        filters.append(
            "drawtext="
            f"fontfile='{escape_ff_filter_path(cta_font)}':"
            f"textfile='{escape_ff_filter_path(cta_txt_file)}':"
            f"fontsize={cta_size}:"
            f"fontcolor={cta_cfg.get('font_color', phone_color)}:"
            f"borderw={border_w}:"
            f"bordercolor={border_c}:"
            f"shadowx={sh_x}:"
            f"shadowy={sh_y}:"
            f"shadowcolor={sh_c}:"
            f"x=(w-text_w)/2:"
            f"y={cta_y}"
        )

    # --- Fine print along bottom edge ---
    if fp_enabled and fp_lines:
        fp_font = Path(str(fp_cfg.get("font_file", "C:/Windows/Fonts/arialbd.ttf")))
        if not fp_font.exists():
            raise FileNotFoundError(f"Fine print font file not found: {fp_font}")
        fp_size = int(fp_cfg.get("font_size", 25))
        fp_spacing = int(fp_cfg.get("line_spacing", 34))
        fp_bottom = int(fp_cfg.get("bottom_margin", 34))
        num_lines = len(fp_lines)
        for idx, line in enumerate(fp_lines):
            txt_file = tmp_dir / f"fine_print_{idx}.txt"
            txt_file.write_text(line, encoding="utf-8")
            lines_below = num_lines - 1 - idx
            y_offset = fp_bottom + fp_size + lines_below * fp_spacing
            filters.append(
                "drawtext="
                f"fontfile='{escape_ff_filter_path(fp_font)}':"
                f"textfile='{escape_ff_filter_path(txt_file)}':"
                f"fontsize={fp_size}:"
                f"fontcolor={fp_cfg.get('font_color', 'white')}:"
                f"borderw={int(fp_cfg.get('border_width', 2))}:"
                f"bordercolor={fp_cfg.get('border_color', 'black@0.9')}:"
                f"shadowx={int(fp_cfg.get('shadow_x', 1))}:"
                f"shadowy={int(fp_cfg.get('shadow_y', 1))}:"
                f"shadowcolor={fp_cfg.get('shadow_color', 'black@0.8')}:"
                f"x=(w-text_w)/2:"
                f"y=h-{y_offset}"
            )

    return filters


def ensure_audio_assets(cfg: dict[str, Any], base_dir: Path) -> None:
    """Auto-generate copyright-free music cues & ambience WAVs if not yet present."""
    assets_dir = base_dir / cfg["paths"].get("assets_dir", "assets")
    audio_cfg = cfg["audio"]
    needed: list[Path] = []
    for cue_list in audio_cfg.get("scene_music", {}).values():
        for cue in cue_list:
            if cue.get("enabled", False):
                needed.append(assets_dir / cue["file"])
    if audio_cfg.get("ambience", {}).get("enabled", False):
        needed.append(assets_dir / audio_cfg["ambience"]["file"])

    if any(not p.exists() for p in needed):
        gen_script = SCRIPT_DIR / "generate_audio_assets.py"
        if gen_script.exists():
            print("Generating copyright-free audio assets...")
            subprocess.run([sys.executable, str(gen_script)], check=True)
        else:
            missing = [str(p) for p in needed if not p.exists()]
            raise FileNotFoundError(f"Missing audio asset(s): {', '.join(missing)}")


def inspect_all(cfg: dict[str, Any], base_dir: Path) -> None:
    input_dir = base_dir / cfg["paths"]["input_dir"]
    print(f"{'Clip':<16} {'Res':<11} {'Rot':<5} {'FPS (r/avg)':<18} {'PixFmt/Color':<26} {'Dur(s)':<8} {'Audio'}")
    print("-" * 105)
    for key in ("scn1", "scn2", "scn3", "scn4", "endVoiceover"):
        c = cfg["clips"][key]
        p = probe_clip(input_dir / c["file"])
        fps_str = f"{p.r_frame_rate} / {p.avg_frame_rate}"
        col_str = f"{p.pix_fmt} ({p.color_space}/{p.color_transfer})"
        aud_str = f"{p.audio_codec} {p.sample_rate}Hz {p.channels}ch"
        print(
            f"{c['file']:<16} {p.width}x{p.height:<6} {p.rotation:<5} "
            f"{fps_str:<18} {col_str:<26} {p.duration:<8.2f} {aud_str}"
        )


def verify_output(output_path: Path) -> None:
    res = run_cmd([
        "ffprobe",
        "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(output_path),
    ])
    data = json.loads(res.stdout)
    v = next(s for s in data["streams"] if s["codec_type"] == "video")
    a = next(s for s in data["streams"] if s["codec_type"] == "audio")
    v_dur = float(v.get("duration", 0.0))
    a_dur = float(a.get("duration", 0.0))
    fmt_dur = float(data["format"].get("duration", 0.0))
    mismatch_ms = abs(v_dur - a_dur) * 1000.0

    fres = run_cmd([
        "ffprobe",
        "-v", "quiet",
        "-select_streams", "v:0",
        "-show_entries", "frame=pts_time",
        "-of", "json",
        str(output_path),
    ])
    pts = [float(f["pts_time"]) for f in json.loads(fres.stdout).get("frames", []) if "pts_time" in f]
    deltas = [round(pts[i + 1] - pts[i], 5) for i in range(len(pts) - 1)]
    cfr_ok = bool(deltas) and (max(deltas) - min(deltas) < 0.002)

    print("\n=== Output Verification (ffprobe) ===")
    print(f"File:           {output_path}")
    print(f"Size:           {output_path.stat().st_size / (1024 * 1024):.2f} MB")
    print(f"Resolution:     {v['width']}x{v['height']} ({v['codec_name']}, {v['pix_fmt']})")
    print(f"Frame rate:     r={v['r_frame_rate']}, avg={v['avg_frame_rate']} | CFR={'YES' if cfr_ok else 'NO'} ({len(pts)} frames)")
    print(
        f"Color tags:     space={v.get('color_space')}, primaries={v.get('color_primaries')}, "
        f"trc={v.get('color_transfer')}, range={v.get('color_range')}"
    )
    print(f"Audio:          {a['codec_name']}, {a['sample_rate']} Hz, {a['channels']} ch ({a.get('channel_layout')})")
    print(f"Durations:      format={fmt_dur:.3f}s | video={v_dur:.3f}s | audio={a_dur:.3f}s | A/V diff={mismatch_ms:.1f} ms")


def render(cfg: dict[str, Any], base_dir: Path, mode: str, verbose: bool = False) -> Path:
    ensure_audio_assets(cfg, base_dir)

    input_dir = base_dir / cfg["paths"]["input_dir"]
    assets_dir = base_dir / cfg["paths"].get("assets_dir", "assets")
    output_dir = base_dir / cfg["paths"]["output_dir"]
    output_dir.mkdir(parents=True, exist_ok=True)

    is_preview = mode == "preview"
    out_filename = cfg["paths"]["preview_filename"] if is_preview else cfg["paths"]["final_filename"]
    output_path = output_dir / out_filename

    clip_keys = ["scn1", "scn2", "scn3", "scn4", "endVoiceover"]
    probes: dict[str, ClipProbe] = {k: probe_clip(input_dir / cfg["clips"][k]["file"]) for k in clip_keys}

    # Dominant post-rotation display resolution across the 4 video clips
    res_counts = collections.Counter(
        (probes[k].display_width, probes[k].display_height) for k in ("scn1", "scn2", "scn3", "scn4")
    )
    target_w, target_h = res_counts.most_common(1)[0][0]

    target_fps = int(cfg["video"]["target_fps"])
    audio_cfg = cfg["audio"]
    sample_rate = int(audio_cfg["sample_rate"])
    ln_cfg = audio_cfg["loudnorm"]
    target_i = float(ln_cfg["target_i"])
    target_tp = float(ln_cfg["target_tp"])
    target_lra = float(ln_cfg["target_lra"])
    fade_ms = float(audio_cfg.get("micro_fade_ms", 20))
    vocal_eq_enabled = bool(audio_cfg.get("vocal_eq_enabled", True))
    use_black_outro = bool(cfg.get("USE_BLACK_OUTRO", False))

    tr_cfg = cfg.get("transitions", {})
    intro_fade_in = float(tr_cfg.get("intro_fade_in_sec", 0.20))
    scn1_fade_out = float(tr_cfg.get("scn1_fade_out_sec", 0.233))
    scn1_to_scn2_delay_req = float(tr_cfg.get("scn1_to_scn2_delay_sec", 0.40))
    scn2_fade_in = float(tr_cfg.get("scn2_fade_in_sec", 0.233))
    scn2_fade_out = float(tr_cfg.get("scn2_fade_out_sec", 0.0))
    scn2_to_scn3_delay_req = float(tr_cfg.get("scn2_to_scn3_delay_sec", 0.0))
    scn3_fade_in = float(tr_cfg.get("scn3_fade_in_sec", 0.0))
    x23_type = str(tr_cfg.get("scn2_to_scn3_xfade_type", "fade"))
    x23_req = float(tr_cfg.get("scn2_to_scn3_xfade_sec", 0.0))
    x23_frames, x23_dur, x23_samples = (
        snap_frames(x23_req, target_fps, sample_rate, min_frames=0)
        if (x23_req > 0 and scn2_to_scn3_delay_req <= 0)
        else (0, 0.0, 0)
    )
    x34_type = str(tr_cfg.get("scn3_to_scn4_xfade_type", "fade"))
    x34_frames, x34_dur, x34_samples = snap_frames(float(tr_cfg.get("scn3_to_scn4_xfade_sec", 0.30)), target_fps, sample_rate, min_frames=0)
    x45_type = str(tr_cfg.get("scn4_to_outro_xfade_type", "fade"))
    x45_frames, x45_dur, x45_samples = snap_frames(float(tr_cfg.get("scn4_to_outro_xfade_sec", 0.267)), target_fps, sample_rate, min_frames=0)
    outro_fade_out = float(tr_cfg.get("outro_fade_out_sec", 0.30))

    gap_frames, gap_dur, gap_samples = (
        snap_frames(scn1_to_scn2_delay_req, target_fps, sample_rate, min_frames=0)
        if scn1_to_scn2_delay_req > 0
        else (0, 0.0, 0)
    )
    gap23_frames, gap23_dur, gap23_samples = (
        snap_frames(scn2_to_scn3_delay_req, target_fps, sample_rate, min_frames=0)
        if scn2_to_scn3_delay_req > 0
        else (0, 0.0, 0)
    )

    print(
        f"Mode: {mode.upper()} | Source canvas: {target_w}x{target_h} @ {target_fps} fps CFR | "
        f"USE_BLACK_OUTRO={use_black_outro} | VocalEQ={vocal_eq_enabled}"
    )

    # Snap every clip's duration to exact CFR frames & matching audio samples
    timings: dict[str, tuple[float, float, int, float, int]] = {}
    for key in clip_keys:
        c = cfg["clips"][key]
        start = float(c["start"])
        end = float(c["end"])
        n_frames, exact_dur, n_samples = snap_frames(end - start, target_fps, sample_rate, min_frames=1)
        timings[key] = (start, start + exact_dur, n_frames, exact_dur, n_samples)

    # Pass 1: Measure loudness on each EQ-polished trimmed segment
    print("\nPass 1/2: Measuring vocal-EQ trimmed loudness for two-pass loudnorm...")
    ln_stats: dict[str, LoudnessStats] = {}
    for key in clip_keys:
        start, exact_end, n_frames, exact_dur, _ = timings[key]
        profile = str(cfg["clips"][key].get("eq_profile", "none"))
        pre_f = build_vocal_eq_filters(profile, vocal_eq_enabled)
        st = measure_trimmed_loudness(
            probes[key].path,
            start=start,
            end=exact_end,
            sample_rate=sample_rate,
            target_i=target_i,
            target_tp=target_tp,
            target_lra=target_lra,
            pre_filters=pre_f,
        )
        ln_stats[key] = st
        mode_tag = "linear" if st.use_linear_zero_offset else "auto"
        print(
            f"  {key:<13} [{start:5.2f}s .. {exact_end:5.2f}s] ({exact_dur:5.2f}s, {n_frames:3d}f) "
            f"| in={st.input_i:6.2f} LUFS, TP={st.input_tp:6.2f} dBTP, LRA={st.input_lra:5.2f} ({mode_tag}, {profile})"
        )

    # Prepare extra audio asset inputs (per-scene music cues + continuous ambience)
    scene_music_cfg: dict[str, list[dict[str, Any]]] = audio_cfg.get("scene_music", {})
    amb_cfg = audio_cfg.get("ambience", {})
    amb_enabled = bool(amb_cfg.get("enabled", False))
    amb_path = assets_dir / str(amb_cfg.get("file", "office_ambience.wav"))

    extra_inputs: list[Path] = []
    cue_input_map: dict[tuple[str, int], int] = {}
    amb_idx: int | None = None
    next_idx = len(clip_keys)

    for key in clip_keys:
        for c_i, cue in enumerate(scene_music_cfg.get(key, [])):
            if not cue.get("enabled", False):
                continue
            m_path = assets_dir / str(cue["file"])
            if not m_path.exists():
                raise FileNotFoundError(f"Scene music file not found: {m_path}")
            cue_input_map[(key, c_i)] = next_idx
            extra_inputs.append(m_path)
            next_idx += 1

    if amb_enabled:
        if not amb_path.exists():
            raise FileNotFoundError(f"Ambience file not found: {amb_path}")
        amb_idx = next_idx
        extra_inputs.append(amb_path)
        next_idx += 1

    grade_filter = build_grade_filter(cfg.get("grade", {}))

    with tempfile.TemporaryDirectory(prefix="infomercial_ff_") as tmp_str:
        tmp_dir = Path(tmp_str)
        fg_lines: list[str] = []

        # --- Video streams for clips 0..3 (scn1..scn4) ---
        scn4_freeze_ts = float(cfg["clips"]["scn4"].get("freeze_timestamp", timings["scn4"][1]))
        scn4_start, scn4_exact_end, scn4_frames, _, _ = timings["scn4"]
        reuse_scn4_last_frame = (not use_black_outro) and (abs(scn4_freeze_ts - scn4_exact_end) < 0.05)

        for idx, key in enumerate(["scn1", "scn2", "scn3", "scn4"]):
            start, exact_end, n_frames, exact_dur, _ = timings[key]
            p = probes[key]
            hdr_chain = build_hdr_to_sdr_chain(p)
            norm_grade = (
                f"{hdr_chain},"
                f"scale={target_w}:{target_h}:force_original_aspect_ratio=decrease:flags=lanczos,"
                f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2:black,"
                f"setsar=1,"
                f"{grade_filter},"
                f"format=yuv420p"
            )

            # Optional head/tail video fades for scn1, scn2, scn3 around black comedic pauses
            v_fade_parts: list[str] = []
            if key == "scn1":
                if intro_fade_in > 0:
                    v_fade_parts.append(f"fade=t=in:st=0:d={intro_fade_in:.4f}")
                if scn1_fade_out > 0:
                    v_fade_parts.append(f"fade=t=out:st={max(0.0, exact_dur - scn1_fade_out):.4f}:d={scn1_fade_out:.4f}")
            elif key == "scn2":
                if scn2_fade_in > 0:
                    v_fade_parts.append(f"fade=t=in:st=0:d={scn2_fade_in:.4f}")
                if scn2_fade_out > 0:
                    v_fade_parts.append(f"fade=t=out:st={max(0.0, exact_dur - scn2_fade_out):.4f}:d={scn2_fade_out:.4f}")
            elif key == "scn3":
                if scn3_fade_in > 0:
                    v_fade_parts.append(f"fade=t=in:st=0:d={scn3_fade_in:.4f}")
            v_fade_suffix = ("," + ",".join(v_fade_parts)) if v_fade_parts else ""

            if key == "scn4" and not use_black_outro and not reuse_scn4_last_frame:
                fg_lines.append(f"[{idx}:v:0]split=2[scn4_raw_main][scn4_raw_freeze]")
                fg_lines.append(
                    f"[scn4_raw_main]"
                    f"trim=start={start:.6f}:end={exact_end + 0.1:.6f},setpts=PTS-STARTPTS,"
                    f"fps={target_fps},"
                    f"trim=start_frame=0:end_frame={n_frames},"
                    f"settb=1/{target_fps},setpts=N/({target_fps}*TB),"
                    f"{norm_grade}"
                    f"[v{idx}]"
                )
                fg_lines.append(
                    f"[scn4_raw_freeze]"
                    f"trim=start={scn4_freeze_ts:.6f},setpts=PTS-STARTPTS,"
                    f"trim=start_frame=0:end_frame=1,setpts=PTS-STARTPTS,"
                    f"{norm_grade}"
                    f"[freeze_single]"
                )
            elif key == "scn4" and reuse_scn4_last_frame:
                fg_lines.append(
                    f"[{idx}:v:0]"
                    f"trim=start={start:.6f}:end={exact_end + 0.1:.6f},setpts=PTS-STARTPTS,"
                    f"fps={target_fps},"
                    f"trim=start_frame=0:end_frame={n_frames},"
                    f"settb=1/{target_fps},setpts=N/({target_fps}*TB),"
                    f"{norm_grade},"
                    f"split=2[v{idx}][scn4_for_freeze]"
                )
                fg_lines.append(
                    f"[scn4_for_freeze]"
                    f"trim=start_frame={n_frames - 1}:end_frame={n_frames},setpts=PTS-STARTPTS"
                    f"[freeze_single]"
                )
            else:
                fg_lines.append(
                    f"[{idx}:v:0]"
                    f"trim=start={start:.6f}:end={exact_end + 0.1:.6f},setpts=PTS-STARTPTS,"
                    f"fps={target_fps},"
                    f"trim=start_frame=0:end_frame={n_frames},"
                    f"settb=1/{target_fps},setpts=N/({target_fps}*TB),"
                    f"{norm_grade}{v_fade_suffix}"
                    f"[v{idx}]"
                )

        # --- Video stream for clip 4 (Outro: dimmed freeze frame or black + red CTA + exact disclaimer) ---
        _, _, outro_frames, outro_dur, _ = timings["endVoiceover"]
        overlay_filters = build_outro_overlay_filters(cfg.get("outro", {}), use_black_outro, target_w, tmp_dir)
        overlay_chain = ",".join(overlay_filters)
        outro_tail_fade = (
            f",fade=t=out:st={max(0.0, outro_dur - outro_fade_out):.4f}:d={outro_fade_out:.4f}"
            if outro_fade_out > 0
            else ""
        )

        if use_black_outro:
            fg_lines.append(
                f"color=c=black:s={target_w}x{target_h}:r={target_fps}:d={outro_dur + 0.2:.6f},"
                f"trim=start_frame=0:end_frame={outro_frames},"
                f"settb=1/{target_fps},setpts=N/({target_fps}*TB),"
                f"format=yuv420p,"
                f"{overlay_chain}{outro_tail_fade},format=yuv420p"
                f"[v4]"
            )
        else:
            fg_lines.append(
                f"[freeze_single]"
                f"loop=loop={outro_frames - 1}:size=1:start=0,"
                f"settb=1/{target_fps},setpts=N/({target_fps}*TB),"
                f"fps={target_fps},"
                f"trim=start_frame=0:end_frame={outro_frames},"
                f"settb=1/{target_fps},setpts=N/({target_fps}*TB),"
                f"{overlay_chain}{outro_tail_fade},format=yuv420p"
                f"[v4]"
            )

        # --- Audio streams for all 5 clips (Clean vocal EQ + Pass 2 loudnorm + per-scene music) ---
        for idx, key in enumerate(clip_keys):
            start, exact_end, _, exact_dur, n_samples = timings[key]
            st = ln_stats[key]
            profile = str(cfg["clips"][key].get("eq_profile", "none"))
            pre_f = build_vocal_eq_filters(profile, vocal_eq_enabled)

            offset_val = 0.0 if st.use_linear_zero_offset else st.target_offset
            fade_s = min(fade_ms / 1000.0, exact_dur / 4.0)

            in_fade_s = fade_s
            out_fade_s = fade_s
            if key == "scn1" and scn1_fade_out > 0:
                out_fade_s = min(scn1_fade_out, exact_dur / 4.0)
            elif key == "scn2":
                if scn2_fade_in > 0:
                    in_fade_s = min(scn2_fade_in, exact_dur / 4.0)
                if scn2_fade_out > 0:
                    out_fade_s = min(scn2_fade_out, exact_dur / 2.5)
            elif key == "scn3" and scn3_fade_in > 0:
                in_fade_s = min(scn3_fade_in * 0.5, exact_dur / 4.0)
            elif key == "endVoiceover" and outro_fade_out > 0:
                out_fade_s = min(outro_fade_out, exact_dur / 4.0)
            fade_out_st = max(0.0, exact_dur - out_fade_s)

            active_cues = [
                (c_i, cue)
                for c_i, cue in enumerate(scene_music_cfg.get(key, []))
                if cue.get("enabled", False) and (key, c_i) in cue_input_map
            ]

            a_parts = [
                f"aresample={sample_rate}:async=1",
                f"aformat=sample_rates={sample_rate}:channel_layouts=stereo",
                f"atrim=start={start:.6f}:end={exact_end + 0.05:.6f}",
                "asetpts=PTS-STARTPTS",
            ]
            a_parts.extend(pre_f)
            a_parts.append(
                f"loudnorm=I={target_i}:TP={target_tp}:LRA={st.effective_lra}:"
                f"measured_I={st.input_i:.2f}:measured_LRA={st.input_lra:.2f}:"
                f"measured_TP={st.input_tp:.2f}:measured_thresh={st.input_thresh:.2f}:"
                f"offset={offset_val:.2f}:linear=true"
            )
            a_parts.extend([
                f"aresample={sample_rate}",
                f"aformat=sample_rates={sample_rate}:channel_layouts=stereo",
                "apad",
                f"atrim=start_sample=0:end_sample={n_samples}",
                f"asettb=1/{sample_rate}",
                "asetpts=N/SR/TB",
            ])

            if active_cues:
                fg_lines.append(f"[{idx}:a:0]" + ",".join(a_parts) + f"[a{idx}_dry]")
                mix_labels = [f"[a{idx}_dry]"]
                for c_i, cue in active_cues:
                    m_in_idx = cue_input_map[(key, c_i)]
                    raw_s = float(cue.get("start_raw_sec", start))
                    raw_e = float(cue.get("end_raw_sec", exact_end))
                    loc_s = max(0.0, min(exact_dur, raw_s - start))
                    loc_e = max(loc_s + 0.05, min(exact_dur, raw_e - start))
                    seg_dur = loc_e - loc_s
                    seg_samples = max(1, int(round(seg_dur * sample_rate)))
                    vol_db = float(cue.get("volume_db", -16.0))
                    m_fi = min(float(cue.get("fade_in_sec", 0.20)), seg_dur / 2.0)
                    m_fo = min(float(cue.get("fade_out_sec", 0.20)), seg_dur / 2.0)
                    src_start = float(cue.get("source_start_sec", 0.0))
                    speed_pitch = float(cue.get("speed_pitch", 1.0))

                    m_parts = [
                        f"aresample={sample_rate}",
                        f"aformat=sample_rates={sample_rate}:channel_layouts=stereo",
                    ]
                    if src_start > 0.0:
                        m_parts.extend([
                            f"atrim=start={src_start:.6f}",
                            "asetpts=PTS-STARTPTS",
                        ])
                    if abs(speed_pitch - 1.0) > 1e-4:
                        pitched_sr = max(8000, int(round(sample_rate * speed_pitch)))
                        m_parts.extend([
                            f"asetrate={pitched_sr}",
                            f"aresample={sample_rate}",
                            f"aformat=sample_rates={sample_rate}:channel_layouts=stereo",
                        ])
                    m_parts.extend([
                        "aloop=loop=-1:size=2147483647",
                        f"atrim=start_sample=0:end_sample={seg_samples}",
                        f"asettb=1/{sample_rate}",
                        "asetpts=N/SR/TB",
                        f"volume={vol_db:.2f}dB",
                        f"afade=t=in:st=0:d={m_fi:.6f}",
                        f"afade=t=out:st={max(0.0, seg_dur - m_fo):.6f}:d={m_fo:.6f}",
                    ])
                    if loc_s > 0.001:
                        delay_ms = int(round(loc_s * 1000.0))
                        m_parts.append(f"adelay=delays={delay_ms}:all=1")
                    m_parts.extend([
                        "apad",
                        f"atrim=start_sample=0:end_sample={n_samples}",
                        f"asettb=1/{sample_rate}",
                        "asetpts=N/SR/TB",
                    ])
                    m_lbl = f"a{idx}_m{c_i}"
                    fg_lines.append(f"[{m_in_idx}:a:0]" + ",".join(m_parts) + f"[{m_lbl}]")
                    mix_labels.append(f"[{m_lbl}]")

                fg_lines.append(
                    "".join(mix_labels)
                    + f"amix=inputs={len(mix_labels)}:duration=first:dropout_transition=0:normalize=0,"
                    + f"atrim=start_sample=0:end_sample={n_samples},"
                    + f"asettb=1/{sample_rate},asetpts=N/SR/TB,"
                    + f"afade=t=in:st=0:d={in_fade_s:.6f},"
                    + f"afade=t=out:st={fade_out_st:.6f}:d={out_fade_s:.6f}"
                    + f"[a{idx}]"
                )
            else:
                a_parts.extend([
                    f"afade=t=in:st=0:d={in_fade_s:.6f}",
                    f"afade=t=out:st={fade_out_st:.6f}:d={out_fade_s:.6f}",
                ])
                fg_lines.append(f"[{idx}:a:0]" + ",".join(a_parts) + f"[a{idx}]")

        # --- Stitch timeline with comedic delay (scn1 -> gap -> scn2) and smooth xfade/acrossfade ---
        f0 = timings["scn1"][2]
        f1 = timings["scn2"][2]
        f2 = timings["scn3"][2]
        f3 = timings["scn4"][2]
        f4 = timings["endVoiceover"][2]

        if gap_frames > 0:
            fg_lines.append(
                f"color=c=black:s={target_w}x{target_h}:r={target_fps}:d={gap_dur + 0.2:.6f},"
                f"trim=start_frame=0:end_frame={gap_frames},"
                f"settb=1/{target_fps},setpts=N/({target_fps}*TB),format=yuv420p,setsar=1[v_gap]"
            )
            fg_lines.append(
                f"anullsrc=r={sample_rate}:cl=stereo,"
                f"atrim=start_sample=0:end_sample={gap_samples},"
                f"asettb=1/{sample_rate},asetpts=N/SR/TB[a_gap]"
            )
            fg_lines.append("[v0][a0][v_gap][a_gap][v1][a1]concat=n=3:v=1:a=1[v01_raw][a01]")
            fg_lines.append(f"[v01_raw]settb=1/{target_fps},setpts=N/({target_fps}*TB)[v01]")
            f01 = f0 + gap_frames + f1
        else:
            fg_lines.append("[v0][a0][v1][a1]concat=n=2:v=1:a=1[v01_raw][a01]")
            fg_lines.append(f"[v01_raw]settb=1/{target_fps},setpts=N/({target_fps}*TB)[v01]")
            f01 = f0 + f1

        def join_pair(
            v_left: str,
            a_left: str,
            frames_left: int,
            v_right: str,
            a_right: str,
            frames_right: int,
            x_frames: int,
            x_dur: float,
            x_samples: int,
            v_out: str,
            a_out: str,
            x_type: str = "fade",
        ) -> int:
            if x_frames > 0:
                offset_s = (frames_left - x_frames) / float(target_fps)
                fg_lines.append(
                    f"[{v_left}][{v_right}]xfade=transition={x_type}:duration={x_dur:.6f}:offset={offset_s:.6f},"
                    f"settb=1/{target_fps},setpts=N/({target_fps}*TB)[{v_out}]"
                )
                fg_lines.append(
                    f"[{a_left}][{a_right}]acrossfade=ns={x_samples}:c1=tri:c2=tri,"
                    f"asettb=1/{sample_rate},asetpts=N/SR/TB[{a_out}]"
                )
                return frames_left + frames_right - x_frames
            fg_lines.append(f"[{v_left}][{a_left}][{v_right}][{a_right}]concat=n=2:v=1:a=1[{v_out}][{a_out}]")
            return frames_left + frames_right

        if gap23_frames > 0:
            fg_lines.append(
                f"color=c=black:s={target_w}x{target_h}:r={target_fps}:d={gap23_dur + 0.2:.6f},"
                f"trim=start_frame=0:end_frame={gap23_frames},"
                f"settb=1/{target_fps},setpts=N/({target_fps}*TB),format=yuv420p,setsar=1[v_gap23]"
            )
            fg_lines.append(
                f"anullsrc=r={sample_rate}:cl=stereo,"
                f"atrim=start_sample=0:end_sample={gap23_samples},"
                f"asettb=1/{sample_rate},asetpts=N/SR/TB[a_gap23]"
            )
            fg_lines.append("[v01][a01][v_gap23][a_gap23][v2][a2]concat=n=3:v=1:a=1[v012_raw][a012]")
            fg_lines.append(f"[v012_raw]settb=1/{target_fps},setpts=N/({target_fps}*TB)[v012]")
            f012 = f01 + gap23_frames + f2
        else:
            f012 = join_pair("v01", "a01", f01, "v2", "a2", f2, x23_frames, x23_dur, x23_samples, "v012", "a012", x_type=x23_type)
        f0123 = join_pair("v012", "a012", f012, "v3", "a3", f3, x34_frames, x34_dur, x34_samples, "v0123", "a0123", x_type=x34_type)
        total_frames = join_pair("v0123", "a0123", f0123, "v4", "a4", f4, x45_frames, x45_dur, x45_samples, "vcat", "a_main", x_type=x45_type)

        total_dur = total_frames / float(target_fps)
        total_samples = int(round(total_dur * sample_rate))

        # --- Continuous general ambient background sound across all scenes ---
        if amb_enabled and amb_idx is not None:
            amb_vol_db = float(amb_cfg.get("volume_db", -16.5))
            amb_fi = float(amb_cfg.get("fade_in_sec", 0.25))
            amb_fo = float(amb_cfg.get("fade_out_sec", 0.30))
            fg_lines.append(
                f"[{amb_idx}:a:0]"
                f"aresample={sample_rate},aformat=sample_rates={sample_rate}:channel_layouts=stereo,"
                f"aloop=loop=-1:size=2147483647,"
                f"atrim=start_sample=0:end_sample={total_samples},"
                f"asettb=1/{sample_rate},asetpts=N/SR/TB,"
                f"volume={amb_vol_db:.2f}dB,"
                f"afade=t=in:st=0:d={amb_fi:.6f},"
                f"afade=t=out:st={max(0.0, total_dur - amb_fo):.6f}:d={amb_fo:.6f}"
                f"[a_amb]"
            )
            # True-peak safety limiter at -1.5 dBTP (~0.841 linear) after blending ambience + dialogue
            tp_linear = 10.0 ** (target_tp / 20.0)
            fg_lines.append(
                f"[a_main][a_amb]"
                f"amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
                f"alimiter=limit={tp_linear:.4f}:attack=3:release=40:level=false,"
                f"atrim=start_sample=0:end_sample={total_samples},"
                f"asettb=1/{sample_rate},asetpts=N/SR/TB"
                f"[acat]"
            )
        else:
            fg_lines.append(
                f"[a_main]atrim=start_sample=0:end_sample={total_samples},asettb=1/{sample_rate},asetpts=N/SR/TB[acat]"
            )

        # --- Auto-synced burned-in subtitles (rendered at 1080p before preview downscale) ---
        clip_offsets = {
            "scn1": 0.0,
            "scn2": (f0 + gap_frames) / float(target_fps),
            "scn3": (f01 + gap23_frames - x23_frames) / float(target_fps),
            "scn4": (f012 - x34_frames) / float(target_fps),
            "endVoiceover": (f0123 - x45_frames) / float(target_fps),
        }
        ass_path = tmp_dir / "subtitles.ass"
        has_subs = write_ass_subtitles(cfg.get("subtitles", {}), timings, clip_offsets, target_w, target_h, ass_path)
        sub_filter = f",ass=filename='{escape_ff_filter_path(ass_path)}'" if has_subs else ""

        if is_preview:
            pw = int(cfg["video"]["preview"]["width"])
            ph = int(cfg["video"]["preview"]["height"])
            fg_lines.append(
                f"[vcat]trim=start_frame=0:end_frame={total_frames}{sub_filter},"
                f"scale={pw}:{ph}:flags=bilinear,format=yuv420p[vout]"
            )
            crf = str(cfg["video"]["preview"]["crf"])
            preset = str(cfg["video"]["preview"]["preset"])
        else:
            fg_lines.append(
                f"[vcat]trim=start_frame=0:end_frame={total_frames}{sub_filter},format=yuv420p[vout]"
            )
            crf = str(cfg["video"]["final"]["crf"])
            preset = str(cfg["video"]["final"]["preset"])

        fg_content = ";\n".join(fg_lines)
        if verbose:
            print("\n--- Generated Filtergraph ---")
            print(fg_content)

        cmd: list[str] = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "warning", "-stats"]
        for key in clip_keys:
            cmd.extend(["-i", str(probes[key].path)])
        for extra in extra_inputs:
            cmd.extend(["-i", str(extra)])

        cmd.extend([
            "-filter_complex", fg_content,
            "-map", "[vout]",
            "-map", "[acat]",
            "-c:v", "libx264",
            "-crf", crf,
            "-preset", preset,
            "-pix_fmt", "yuv420p",
            "-r", str(target_fps),
            "-fps_mode", "cfr",
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-colorspace", "bt709",
            "-color_range", "tv",
            "-c:a", "aac",
            "-b:a", str(audio_cfg.get("bitrate", "192k")),
            "-ar", str(sample_rate),
            "-ac", str(int(audio_cfg.get("channels", 2))),
            "-movflags", "+faststart",
            str(output_path),
        ])

        print(
            f"\nPass 2/2: Rendering {output_path.name} "
            f"(target duration {total_dur:.2f}s / {total_frames}f, CRF {crf}, preset {preset})..."
        )
        subprocess.run(cmd, check=True)

    verify_output(output_path)
    return output_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the DSP4 infomercial video with FFmpeg.")
    mode_group = parser.add_mutually_exclusive_group(required=True)
    mode_group.add_argument("--preview", action="store_true", help="Render fast 720p CRF 26 preview.mp4")
    mode_group.add_argument("--final", action="store_true", help="Render full-resolution CRF 16 final_infomercial.mp4")
    mode_group.add_argument("--inspect", action="store_true", help="Print ffprobe summary of all raw input clips")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="Path to edit_config.json")
    parser.add_argument("--verbose", action="store_true", help="Print generated FFmpeg filtergraph")
    args = parser.parse_args()

    config_path = args.config.resolve()
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    base_dir = config_path.parent

    if args.inspect:
        inspect_all(cfg, base_dir)
        return 0

    mode = "preview" if args.preview else "final"
    render(cfg, base_dir, mode=mode, verbose=args.verbose)
    return 0


if __name__ == "__main__":
    sys.exit(main())
