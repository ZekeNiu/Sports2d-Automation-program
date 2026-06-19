from __future__ import annotations

import copy
import hashlib
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Callable

import toml

from .opensim_utils import fix_mot_headers_in_dir, write_compatibility_report
from .reports import generate_reports
from .settings import (
    INPUTS_DIR,
    OUTPUTS_DIR,
    PYTHON_EXE,
    SPORTS2D_DEMO_VIDEO,
    SPORTS2D_EXE,
    VIDEO_EXTENSIONS,
    WORK_DIR,
    RunSettings,
)
from .video_utils import OrientationInfo, normalize_video_orientation

LogFn = Callable[[str], None]


@dataclass(frozen=True)
class VideoJob:
    video_path: Path
    input_group: str
    output_parent_name: str | None = None


@dataclass(frozen=True)
class RunResult:
    video_path: Path
    output_dir: Path
    success: bool


def discover_videos(inputs_dir: Path = INPUTS_DIR) -> list[VideoJob]:
    jobs: list[VideoJob] = []
    if not inputs_dir.exists():
        return jobs

    for path in sorted(inputs_dir.rglob("*")):
        if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS:
            try:
                rel = path.relative_to(inputs_dir)
                group = rel.parts[0] if len(rel.parts) > 1 else path.parent.name
            except ValueError:
                group = path.parent.name
            jobs.append(VideoJob(path.resolve(), group))
    return jobs


def official_demo_job() -> VideoJob:
    return VideoJob(SPORTS2D_DEMO_VIDEO.resolve(), "Sports2D official demo", "official_demo_benchmark")


def official_demo_settings() -> RunSettings:
    return RunSettings(
        first_person_height=1.65,
        participant_masses=(55.0, 67.0),
        visible_side="left,front",
        time_start=1.2,
        time_end=2.7,
        nb_persons_to_detect="all",
        person_ordering_method="greatest_displacement",
        do_ik=True,
        use_augmentation=True,
        save_img=False,
        save_vid=True,
        show_realtime_results=False,
        mode="balanced",
        backend="auto",
        device="auto",
        det_frequency=4,
        feet_on_floor=False,
    )


def run_job(
    job: VideoJob,
    settings: RunSettings,
    log: LogFn = print,
    stop_event: Event | None = None,
) -> RunResult:
    stop_event = stop_event or Event()
    started = time.strftime("%Y%m%d_%H%M%S")
    token = hashlib.sha1(str(job.video_path).encode("utf-8")).hexdigest()[:8]
    run_root = WORK_DIR / "_runtime" / f"{started}_{token}"
    input_dir = run_root / "input"
    result_dir = run_root / "results"
    input_dir.mkdir(parents=True, exist_ok=True)
    result_dir.mkdir(parents=True, exist_ok=True)

    safe_group = _safe_name(job.output_parent_name or job.input_group, "group")
    safe_stem = _safe_name(job.video_path.stem, "video")
    safe_video = input_dir / f"{safe_stem}_{token}{job.video_path.suffix.lower()}"
    analysis_video, orientation = prepare_analysis_video(job.video_path, safe_video)

    config_path = run_root / "config.toml"
    config = build_config(analysis_video.name, input_dir, result_dir, settings)
    config_path.write_text(toml.dumps(config), encoding="utf-8")

    output_parent = OUTPUTS_DIR / safe_group if job.output_parent_name else OUTPUTS_DIR / f"{safe_group}_{token}"
    output_parent.mkdir(parents=True, exist_ok=True)
    final_output = _available_output_dir(output_parent / f"{analysis_video.stem}_Sports2D")
    final_output.mkdir(parents=True, exist_ok=True)
    _write_display_name(final_output, job, safe_group, analysis_video.stem, orientation)
    run_log = final_output / "run.log"

    _emit_log(log, f"Starting: {job.video_path}")
    _emit_log(log, f"Runtime directory: {run_root}")
    command = [str(SPORTS2D_EXE), "--config", str(config_path)]

    with run_log.open("w", encoding="utf-8") as log_file:
        log_file.write(f"Command: {' '.join(command)}\n")
        log_file.write(f"Original video: {job.video_path}\n")
        log_file.write(f"Analysis video: {analysis_video}\n")
        log_file.write(f"Original dimensions: {orientation.raw_width}x{orientation.raw_height}\n")
        log_file.write(f"Rotation metadata: {orientation.rotation_degrees} degrees\n")
        log_file.write(f"Orientation normalized: {orientation.normalized}\n\n")
        process = subprocess.Popen(
            command,
            cwd=str(run_root),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert process.stdout is not None
        for line in process.stdout:
            message = line.rstrip()
            log_file.write(message + "\n")
            log_file.flush()
            _emit_log(log, message)
            if stop_event.is_set() and process.poll() is None:
                _emit_log(log, "Stop requested; terminating current Sports2D process...")
                process.terminate()
        return_code = process.wait()

    produced = result_dir / f"{analysis_video.stem}_Sports2D"
    if produced.exists():
        _copytree_contents(produced, final_output)
    else:
        _copytree_contents(result_dir, final_output)
    _write_display_name(final_output, job, safe_group, analysis_video.stem, orientation)

    success = return_code == 0 and not stop_event.is_set()
    copy_pose2sim_geometry_if_needed(final_output, log=log)
    fix_mot_headers_in_dir(final_output)
    write_compatibility_report(final_output)
    generate_reports(final_output, original_video=job.video_path, log=log)

    if success:
        _emit_log(log, f"Finished: {final_output}")
    else:
        _emit_log(log, f"Run did not finish successfully; kept output: {final_output}")
    return RunResult(video_path=job.video_path, output_dir=final_output, success=success)


def build_config(video_name: str, video_dir: Path, result_dir: Path, settings: RunSettings) -> dict:
    from Sports2D.Sports2D import DEFAULT_CONFIG

    config = copy.deepcopy(DEFAULT_CONFIG)
    config["base"].update(
        {
            "video_input": video_name,
            "video_dir": str(video_dir),
            "result_dir": str(result_dir),
            "time_range": settings.time_range(),
            "nb_persons_to_detect": _coerce_person_count(settings.nb_persons_to_detect),
            "person_ordering_method": settings.person_ordering_method,
            "first_person_height": settings.first_person_height,
            "visible_side": settings.visible_side_values(),
            "show_realtime_results": settings.show_realtime_results,
            "save_vid": settings.save_vid,
            "save_img": settings.save_img,
            "save_pose": True,
            "calculate_angles": True,
            "save_angles": True,
        }
    )
    config["pose"].update(
        {
            "pose_model": settings.pose_model,
            "mode": settings.mode,
            "device": settings.device,
            "backend": settings.backend,
            "det_frequency": settings.det_frequency,
        }
    )
    config["px_to_meters_conversion"].update({"to_meters": True, "make_c3d": True})
    config["post-processing"].update({"show_graphs": False, "save_graphs": True})
    config["kinematics"].update(
        {
            "do_ik": settings.do_ik,
            "use_augmentation": settings.use_augmentation,
            "participant_mass": settings.participant_mass_values(),
            "default_height": settings.first_person_height,
            "use_simple_model": settings.use_simple_model,
            "feet_on_floor": settings.feet_on_floor,
            "remove_individual_scaling_setup": True,
            "remove_individual_ik_setup": True,
        }
    )
    config["logging"]["use_custom_logging"] = False
    return config


def validate_environment() -> list[str]:
    issues: list[str] = []
    if not PYTHON_EXE.exists():
        issues.append(f"Python not found: {PYTHON_EXE}")
    if not SPORTS2D_EXE.exists():
        issues.append(f"sports2d.exe not found: {SPORTS2D_EXE}")
    if not INPUTS_DIR.exists():
        issues.append(f"Inputs directory not found: {INPUTS_DIR}")
    return issues


def _coerce_person_count(value: str) -> str | int:
    value = value.strip()
    if not value or value.lower() == "all":
        return "all"
    return int(value)


def _safe_name(value: str, fallback: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._-")
    cleaned = re.sub(r"_+", "_", cleaned)
    return cleaned[:60] if cleaned else fallback


def prepare_analysis_video(src: Path, safe_video: Path) -> tuple[Path, OrientationInfo]:
    info = normalize_video_orientation(src, safe_video)
    analysis_video = safe_video.with_suffix(".mp4") if info.normalized else safe_video
    return analysis_video, info


def _write_display_name(
    output_dir: Path,
    job: VideoJob,
    safe_group: str,
    safe_video_stem: str,
    orientation: OrientationInfo,
) -> None:
    content = "\n".join(
        [
            f"Original input group: {job.input_group}",
            f"Original video: {job.video_path}",
            f"ASCII output group: {safe_group}",
            f"ASCII video stem: {safe_video_stem}",
            f"Original dimensions: {orientation.raw_width}x{orientation.raw_height}",
            f"Rotation metadata: {orientation.rotation_degrees} degrees",
            f"Orientation normalized before analysis: {orientation.normalized}",
        ]
    )
    (output_dir / "display_name.txt").write_text(content + "\n", encoding="utf-8")


def _available_output_dir(preferred: Path) -> Path:
    if not preferred.exists():
        return preferred
    suffix = time.strftime("%Y%m%d_%H%M%S")
    candidate = preferred.with_name(f"{preferred.name}_{suffix}")
    index = 1
    while candidate.exists():
        candidate = preferred.with_name(f"{preferred.name}_{suffix}_{index}")
        index += 1
    return candidate


def _copytree_contents(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = dst / item.name
        if item.is_dir():
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(item, target)
        else:
            shutil.copy2(item, target)


def copy_pose2sim_geometry_if_needed(output_dir: Path, log: LogFn = print) -> None:
    if not any(output_dir.glob("*.osim")):
        return
    try:
        import Pose2Sim

        geometry_src = Path(Pose2Sim.__file__).resolve().parent / "OpenSim_Setup" / "Geometry"
    except Exception as exc:
        _emit_log(log, f"Could not locate Pose2Sim geometry: {exc}")
        return
    if not geometry_src.exists():
        _emit_log(log, f"Pose2Sim geometry directory not found: {geometry_src}")
        return
    geometry_dst = output_dir / "Geometry"
    if geometry_dst.exists():
        return
    try:
        shutil.copytree(geometry_src, geometry_dst)
        _emit_log(log, f"Copied OpenSim geometry to: {geometry_dst}")
    except Exception as exc:
        _emit_log(log, f"Could not copy OpenSim geometry: {exc}")


def _emit_log(log: LogFn, message: str) -> None:
    try:
        log(message)
    except UnicodeEncodeError:
        log(message.encode("ascii", errors="replace").decode("ascii"))
