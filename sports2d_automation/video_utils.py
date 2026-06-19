from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class OrientationInfo:
    rotation_degrees: int
    raw_width: int | None
    raw_height: int | None
    normalized: bool
    source: str


def normalize_video_orientation(src: Path, dst: Path) -> OrientationInfo:
    """Create an upright analysis video only when rotation metadata is present."""
    ffmpeg = _ffmpeg_exe()
    metadata = _probe_video(ffmpeg, src)
    rotation = _parse_rotation(metadata)
    width, height = _parse_dimensions(metadata)

    if rotation == 0:
        _link_or_copy(src, dst)
        return OrientationInfo(0, width, height, False, "none")

    dst = dst.with_suffix(".mp4")
    command = [
        ffmpeg,
        "-y",
        "-i",
        str(src),
        "-map",
        "0:v:0",
        "-vf",
        "format=yuv420p",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-movflags",
        "+faststart",
        "-metadata:s:v:0",
        "rotate=0",
        "-an",
        str(dst),
    ]
    subprocess.run(command, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
    return OrientationInfo(rotation, width, height, True, "metadata")


def _probe_video(ffmpeg: str, src: Path) -> str:
    result = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(src)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
    )
    return result.stdout + "\n" + result.stderr


def _parse_rotation(text: str) -> int:
    patterns = [
        r"rotation of\s+(-?\d+(?:\.\d+)?)\s+degrees",
        r"rotate\s*:\s*(-?\d+(?:\.\d+)?)",
        r"com\.apple\.quicktime\.video-orientation:\s*(-?\d+(?:\.\d+)?)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            value = int(round(float(match.group(1))))
            normalized = value % 360
            return 0 if normalized == 360 else normalized
    return 0


def _parse_dimensions(text: str) -> tuple[int | None, int | None]:
    match = re.search(r"Video:.*?,\s*(\d{2,5})x(\d{2,5})(?:\s|,|\[)", text)
    if not match:
        return None, None
    return int(match.group(1)), int(match.group(2))


def _ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def _link_or_copy(src: Path, dst: Path) -> None:
    import os
    import shutil

    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)
