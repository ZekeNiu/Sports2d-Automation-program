from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path


ANGLE_TO_LAIUHLRICH = {
    "right ankle": "ankle_angle_r",
    "left ankle": "ankle_angle_l",
    "right knee": "knee_angle_r",
    "left knee": "knee_angle_l",
    "right hip": "hip_flexion_r",
    "left hip": "hip_flexion_l",
    "right shoulder": "arm_flex_r",
    "left shoulder": "arm_flex_l",
    "right elbow": "elbow_flex_r",
    "left elbow": "elbow_flex_l",
}


def fix_mot_headers_in_dir(output_dir: Path) -> None:
    for mot_path in output_dir.glob("*.mot"):
        fix_mot_header(mot_path)


def fix_mot_header(mot_path: Path) -> bool:
    lines = mot_path.read_text(encoding="utf-8", errors="replace").splitlines()
    parsed = _parse_mot_lines(lines)
    if parsed is None:
        return False
    end_idx, columns, data_start = parsed
    n_rows = sum(1 for line in lines[data_start:] if line.strip())
    n_cols = len(columns)

    changed = False
    for idx, line in enumerate(lines[:end_idx]):
        if line.startswith("nRows=") and line != f"nRows={n_rows}":
            lines[idx] = f"nRows={n_rows}"
            changed = True
        elif line.startswith("nColumns=") and line != f"nColumns={n_cols}":
            lines[idx] = f"nColumns={n_cols}"
            changed = True
    if changed:
        mot_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return changed


def write_compatibility_report(output_dir: Path, model_path: Path) -> Path:
    report_path = output_dir / "opensim_compatibility_report.txt"
    model_coords = _read_model_coordinates(model_path)
    recommended = sorted(output_dir.glob("*_LSTM.osim")) + sorted(output_dir.glob("*_LSTM_ik.mot"))
    lines = [
        "OpenSim compatibility report",
        f"Model: {model_path}",
        "",
        "Recommended OpenSim workflow:",
        "  1. Use the matching *_LSTM.osim and *_LSTM_ik.mot files produced in this folder.",
        "  2. Keep the whole output folder on an ASCII-only path before opening files in OpenSim.",
        "  3. Do not use *_angles_person*.mot as a full OpenSim motion; it is a Sports2D report-angle file.",
        f"Recommended files found: {', '.join(p.name for p in recommended) if recommended else 'none'}",
        "",
    ]
    if not model_coords:
        lines += [
            "Could not read model coordinates. The opensim Python package may be unavailable, or the model path is invalid.",
            "",
        ]

    for mot_path in sorted(output_dir.glob("*.mot")):
        columns = read_mot_columns(mot_path)
        data_columns = [c for c in columns if c != "time"]
        matched = [c for c in data_columns if c in model_coords]
        missing_in_model = [c for c in data_columns if c not in model_coords]
        missing_in_file = [c for c in model_coords if c not in data_columns]
        lines += [
            f"MOT: {mot_path.name}",
            f"  intended use: {_mot_intended_use(mot_path)}",
            f"  columns: {len(columns)}",
            f"  matching model coordinates: {len(matched)}",
            f"  file columns not in model: {', '.join(missing_in_model) if missing_in_model else 'none'}",
            f"  model coordinates not in file: {', '.join(missing_in_file) if missing_in_file else 'none'}",
            "",
        ]
        if mot_path.name.endswith("_angles_person00.mot"):
            partial = output_dir / f"{mot_path.stem}_laiuhlrich_partial.mot"
            if write_laiuhlrich_partial_mot(mot_path, partial):
                fix_mot_header(partial)
                lines += [
                    f"Experimental partial file written: {partial.name}",
                    "  This file maps only similarly named Sports2D report angles to LaiUhlrich coordinates.",
                    "  It is for visualization/debugging, not a complete model motion.",
                    "",
                ]

    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def _mot_intended_use(mot_path: Path) -> str:
    name = mot_path.name.lower()
    if "_lstm_ik.mot" in name:
        return "OpenSim inverse-kinematics motion"
    if "_laiuhlrich_partial.mot" in name:
        return "experimental partial coordinate mapping; not a complete model motion"
    if "_angles_person" in name:
        return "Sports2D angle report; use for charts/Excel only"
    return "unknown"


def read_mot_columns(mot_path: Path) -> list[str]:
    lines = mot_path.read_text(encoding="utf-8", errors="replace").splitlines()
    parsed = _parse_mot_lines(lines)
    return parsed[1] if parsed else []


def write_laiuhlrich_partial_mot(source_mot: Path, target_mot: Path) -> bool:
    import pandas as pd

    lines = source_mot.read_text(encoding="utf-8", errors="replace").splitlines()
    parsed = _parse_mot_lines(lines)
    if parsed is None:
        return False
    _, columns, data_start = parsed
    df = pd.read_csv(source_mot, sep="\t", skiprows=data_start, names=columns)
    keep = ["time"]
    renamed = {"time": "time"}
    for source, target in ANGLE_TO_LAIUHLRICH.items():
        if source in df.columns:
            keep.append(source)
            renamed[source] = target
    if len(keep) == 1:
        return False
    out = df[keep].rename(columns=renamed)
    _write_mot_dataframe(out, target_mot)
    return True


def _write_mot_dataframe(df, path: Path) -> None:
    header = [
        "Coordinates",
        "version=1",
        f"nRows={len(df)}",
        f"nColumns={len(df.columns)}",
        "inDegrees=yes",
        "",
        "Units are S.I. units (second, meters, Newtons, ...)",
        "Partial coordinate file generated from Sports2D report angles.",
        "",
        "endheader",
        "\t".join(df.columns),
    ]
    with path.open("w", encoding="utf-8") as handle:
        for line in header:
            handle.write(line + "\n")
        df.to_csv(handle, sep="\t", index=False, header=False, lineterminator="\n")


def _parse_mot_lines(lines: list[str]) -> tuple[int, list[str], int] | None:
    try:
        end_idx = next(i for i, line in enumerate(lines) if line.strip().lower() == "endheader")
    except StopIteration:
        return None
    column_idx = end_idx + 1
    while column_idx < len(lines) and not lines[column_idx].strip():
        column_idx += 1
    if column_idx >= len(lines):
        return None
    columns = re.split(r"\t+", lines[column_idx].strip())
    return end_idx, columns, column_idx + 1


def _read_model_coordinates(model_path: Path) -> list[str]:
    if not model_path.exists():
        return []
    try:
        root = ET.parse(model_path).getroot()
        coordinates = []
        for elem in root.iter():
            if _strip_namespace(elem.tag) == "Coordinate" and "name" in elem.attrib:
                coordinates.append(elem.attrib["name"])
        return coordinates
    except Exception:
        return []


def _strip_namespace(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]
