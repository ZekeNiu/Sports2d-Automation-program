from __future__ import annotations

import re
from pathlib import Path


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


def write_compatibility_report(output_dir: Path) -> Path:
    report_path = output_dir / "opensim_compatibility_report.txt"
    _remove_stale_laiuhlrich_partials(output_dir)
    recommended_pairs = _recommended_lstm_pairs(output_dir)
    lines = [
        "OpenSim compatibility report",
        "Model: Sports2D/Pose2Sim generated LSTM model",
        "",
        "Recommended OpenSim workflow:",
        "  1. Open the matching *_LSTM.osim file generated in this output folder.",
        "  2. Load the matching *_LSTM_ik.mot file generated for the same person.",
        "  3. Do not use *_angles_person*.mot as a full OpenSim motion; it is a Sports2D report-angle file.",
        "  4. LaiUhlrich or other external models are not used by default.",
        "",
        "Recommended pairs found:",
    ]
    if recommended_pairs:
        for osim_path, mot_path in recommended_pairs:
            lines.append(f"  - model: {osim_path.name}; motion: {mot_path.name if mot_path else 'missing'}")
    else:
        lines.append("  none")
    lines.append("")

    for mot_path in sorted(output_dir.glob("*.mot")):
        columns = read_mot_columns(mot_path)
        data_columns = [c for c in columns if c != "time"]
        lines += [
            f"MOT: {mot_path.name}",
            f"  intended use: {_mot_intended_use(mot_path)}",
            f"  columns: {len(columns)}",
            f"  data columns: {', '.join(data_columns) if data_columns else 'none'}",
            "",
        ]

    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def _mot_intended_use(mot_path: Path) -> str:
    name = mot_path.name.lower()
    if "_lstm_ik.mot" in name:
        return "OpenSim inverse-kinematics motion"
    if "_angles_person" in name:
        return "Sports2D angle report; use for charts/Excel only"
    return "unknown"


def read_mot_columns(mot_path: Path) -> list[str]:
    lines = mot_path.read_text(encoding="utf-8", errors="replace").splitlines()
    parsed = _parse_mot_lines(lines)
    return parsed[1] if parsed else []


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


def _recommended_lstm_pairs(output_dir: Path) -> list[tuple[Path, Path | None]]:
    pairs = []
    for osim_path in sorted(output_dir.glob("*_LSTM.osim")):
        mot_path = osim_path.with_name(f"{osim_path.stem}_ik.mot")
        pairs.append((osim_path, mot_path if mot_path.exists() else None))
    return pairs


def _remove_stale_laiuhlrich_partials(output_dir: Path) -> None:
    for path in output_dir.glob("*_laiuhlrich_partial.mot"):
        try:
            path.unlink()
        except OSError:
            pass
