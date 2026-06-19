from __future__ import annotations

import html
import json
import subprocess
from pathlib import Path
from typing import Callable

import pandas as pd

from .ik_diagnostics import read_ik_quality_summary, write_ik_quality_report

LogFn = Callable[[str], None]

CORE_MARKERS = [
    "Hip",
    "RHip",
    "RKnee",
    "RAnkle",
    "RBigToe",
    "RHeel",
    "LHip",
    "LKnee",
    "LAnkle",
    "LBigToe",
    "LHeel",
    "Neck",
    "Head",
    "Nose",
    "RShoulder",
    "RElbow",
    "RWrist",
    "LShoulder",
    "LElbow",
    "LWrist",
]

SKELETON_EDGES = [
    ["Hip", "RHip"],
    ["RHip", "RKnee"],
    ["RKnee", "RAnkle"],
    ["RAnkle", "RBigToe"],
    ["RAnkle", "RHeel"],
    ["Hip", "LHip"],
    ["LHip", "LKnee"],
    ["LKnee", "LAnkle"],
    ["LAnkle", "LBigToe"],
    ["LAnkle", "LHeel"],
    ["Hip", "Neck"],
    ["Neck", "Head"],
    ["Head", "Nose"],
    ["Neck", "RShoulder"],
    ["RShoulder", "RElbow"],
    ["RElbow", "RWrist"],
    ["Neck", "LShoulder"],
    ["LShoulder", "LElbow"],
    ["LElbow", "LWrist"],
]


def generate_reports(output_dir: Path, original_video: Path | None = None, log: LogFn = print) -> None:
    mot_files = [
        path
        for path in sorted(output_dir.glob("*_angles_person*.mot"))
        if "_laiuhlrich_partial" not in path.stem
    ]
    if not mot_files:
        log("No Sports2D angle MOT found; skipping chart and Excel reports.")
        return

    dataframes: dict[str, pd.DataFrame] = {}
    for mot_path in mot_files:
        try:
            df = read_mot(mot_path)
        except Exception as exc:
            log(f"Could not read {mot_path.name}: {exc}")
            continue
        person_name = _person_label(mot_path)
        dataframes[person_name] = df
        csv_name = "angles_clean.csv" if len(dataframes) == 1 else f"angles_clean_{person_name}.csv"
        df.to_csv(output_dir / csv_name, index=False, encoding="utf-8-sig")

    if not dataframes:
        return

    primary_name = sorted(dataframes)[0]
    primary_df = dataframes[primary_name]
    write_excel_report(output_dir / "angles_report.xlsx", dataframes)
    write_ik_quality_report(output_dir)
    report_video = transcode_report_video(output_dir, log=log)
    marker_payload = build_marker_payload(output_dir)
    ik_summary = read_ik_quality_summary(output_dir)
    write_interactive_html(
        output_dir / "interactive_report.html",
        primary_df,
        output_dir=output_dir,
        report_video=report_video,
        marker_payload=marker_payload,
        ik_summary=ik_summary,
        original_video=original_video,
    )
    log(f"Report written: {output_dir / 'interactive_report.html'}")


def read_mot(mot_path: Path) -> pd.DataFrame:
    lines = mot_path.read_text(encoding="utf-8", errors="replace").splitlines()
    try:
        end_idx = next(i for i, line in enumerate(lines) if line.strip().lower() == "endheader")
    except StopIteration as exc:
        raise ValueError("MOT missing endheader") from exc

    column_idx = end_idx + 1
    while column_idx < len(lines) and not lines[column_idx].strip():
        column_idx += 1
    if column_idx >= len(lines):
        raise ValueError("MOT missing column header")

    columns = lines[column_idx].strip().split("\t")
    return pd.read_csv(mot_path, sep="\t", skiprows=column_idx + 1, names=columns)


def write_excel_report(path: Path, dataframes: dict[str, pd.DataFrame]) -> None:
    try:
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            summary_rows = []
            for person, df in dataframes.items():
                angle_cols = [c for c in df.columns if c != "time"]
                stats = df[angle_cols].agg(["min", "max", "mean", "std"]).T.reset_index()
                stats.columns = ["angle", "min", "max", "mean", "std"]
                stats.insert(0, "person", person)
                stats["range"] = stats["max"] - stats["min"]
                summary_rows.append(stats)
                _safe_sheet(df).to_excel(writer, sheet_name=_sheet_name(f"{person}_angles"), index=False)
                stats.to_excel(writer, sheet_name=_sheet_name(f"{person}_stats"), index=False)

            if summary_rows:
                pd.concat(summary_rows, ignore_index=True).to_excel(writer, sheet_name="summary", index=False)
    except ImportError:
        fallback = path.with_suffix(".summary.csv")
        rows = []
        for person, df in dataframes.items():
            angle_cols = [c for c in df.columns if c != "time"]
            stats = df[angle_cols].agg(["min", "max", "mean", "std"]).T.reset_index()
            stats.columns = ["angle", "min", "max", "mean", "std"]
            stats.insert(0, "person", person)
            rows.append(stats)
        if rows:
            pd.concat(rows, ignore_index=True).to_csv(fallback, index=False, encoding="utf-8-sig")


def transcode_report_video(output_dir: Path, log: LogFn = print) -> Path | None:
    source = _find_processed_video(output_dir)
    if not source:
        return None
    target = output_dir / "report_video.mp4"
    if target.exists() and target.stat().st_mtime >= source.stat().st_mtime:
        return target

    try:
        import imageio_ffmpeg

        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        ffmpeg = "ffmpeg"

    command = [
        ffmpeg,
        "-y",
        "-i",
        str(source),
        "-vf",
        "format=yuv420p",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-movflags",
        "+faststart",
        "-an",
        str(target),
    ]
    try:
        subprocess.run(command, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        return target
    except Exception as exc:
        log(f"Could not transcode report video to H.264: {exc}")
        return source


def build_marker_payload(output_dir: Path) -> dict:
    trc_path = _find_marker_trc(output_dir)
    if not trc_path:
        return {"available": False, "reason": "No TRC file found."}
    try:
        return read_trc_markers(trc_path)
    except Exception as exc:
        return {"available": False, "reason": f"Could not read {trc_path.name}: {exc}"}


def read_trc_markers(trc_path: Path) -> dict:
    lines = trc_path.read_text(encoding="utf-8", errors="replace").splitlines()
    if len(lines) < 6:
        raise ValueError("TRC is too short")
    marker_line = lines[3].split("\t")
    marker_names = [name.strip() for name in marker_line[2:] if name.strip()]
    selected = [marker for marker in CORE_MARKERS if marker in marker_names]
    if not selected:
        selected = marker_names[: min(22, len(marker_names))]

    raw = pd.read_csv(trc_path, sep="\t", skiprows=5, header=None)
    time_values = raw.iloc[:, 1].astype(float).round(6).tolist()
    marker_indices = {marker: marker_names.index(marker) for marker in selected}
    frames = []
    for _, row in raw.iterrows():
        markers = {}
        for marker, marker_index in marker_indices.items():
            base = 2 + marker_index * 3
            markers[marker] = [
                _safe_float(row.iloc[base]),
                _safe_float(row.iloc[base + 1]),
                _safe_float(row.iloc[base + 2]),
            ]
        frames.append(markers)

    edges = [edge for edge in SKELETON_EDGES if edge[0] in selected and edge[1] in selected]
    frames = _display_marker_frames(frames, selected)
    return {
        "available": True,
        "source": trc_path.name,
        "markers": selected,
        "edges": edges,
        "times": time_values,
        "frames": frames,
    }


def write_interactive_html(
    path: Path,
    df: pd.DataFrame,
    output_dir: Path,
    report_video: Path | None,
    marker_payload: dict,
    ik_summary: list[str],
    original_video: Path | None = None,
) -> None:
    angle_cols = [c for c in df.columns if c != "time"]
    rows = df[["time", *angle_cols]].round(6).to_dict(orient="records")
    traces = []
    for col in angle_cols:
        traces.append(
            {
                "x": df["time"].round(6).tolist(),
                "y": df[col].round(6).where(pd.notna(df[col]), None).tolist(),
                "mode": "lines",
                "type": "scatter",
                "name": col,
                "hovertemplate": f"{html.escape(col)}<br>time=%{{x:.3f}} s<br>angle=%{{y:.2f}} deg<extra></extra>",
            }
        )

    video_html = ""
    if report_video:
        video_html = f'<video id="video" controls preload="metadata" src="{html.escape(report_video.name)}"></video>'
    elif original_video:
        video_html = f'<p class="muted">No processed video found. Original video: {html.escape(str(original_video))}</p>'
    else:
        video_html = '<p class="muted">No processed video found.</p>'

    recommended = sorted(output_dir.glob("*_LSTM.osim")) + sorted(output_dir.glob("*_LSTM_ik.mot"))
    other_osim = sorted(p for p in output_dir.glob("*.osim") if p not in recommended)
    recommended_html = _links_html(recommended) or '<span class="muted">No LSTM IK .osim/.mot pair found.</span>'
    other_html = _links_html(other_osim) or '<span class="muted">None</span>'
    ik_summary_html = _summary_html(ik_summary)

    doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Sports2D Interactive Report</title>
  <script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
  <style>
    body {{ font-family: Arial, "Microsoft YaHei", sans-serif; margin: 20px; color: #17202a; }}
    h1 {{ font-size: 22px; margin: 0 0 12px; }}
    .layout {{ display: grid; grid-template-columns: minmax(420px, 1fr) 420px; gap: 18px; align-items: start; }}
    #plot {{ width: 100%; height: 560px; }}
    #markerPlot {{ width: 100%; height: 430px; }}
    video {{ width: 100%; max-height: 300px; background: #111; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 12px; }}
    th, td {{ border-bottom: 1px solid #ddd; padding: 4px 6px; text-align: right; }}
    th:first-child, td:first-child {{ text-align: left; }}
    .panel {{ border: 1px solid #d7dde5; border-radius: 6px; padding: 12px; margin-bottom: 12px; }}
    .muted {{ color: #667085; }}
    @media (max-width: 980px) {{ .layout {{ grid-template-columns: 1fr; }} #plot {{ height: 520px; }} }}
  </style>
</head>
<body>
  <h1>Sports2D Interactive Report</h1>
  <div class="layout">
    <div>
      <div class="panel"><div id="plot"></div></div>
      <div class="panel"><div id="markerPlot"></div></div>
    </div>
    <div>
      <div class="panel">{video_html}</div>
      <div class="panel">
        <strong>Recommended OpenSim files</strong>
        <div>{recommended_html}</div>
        <p class="muted">Use the Sports2D/Pose2Sim LSTM .osim with the matching LSTM IK .mot. Do not use the raw Sports2D angle MOT as a full OpenSim motion.</p>
        <strong>Other OpenSim models</strong>
        <div>{other_html}</div>
      </div>
      <div class="panel">
        <strong>IK quality notes</strong>
        {ik_summary_html}
      </div>
      <div class="panel">
        <strong id="timeLabel">time: --</strong>
        <table id="angleTable"><tbody></tbody></table>
      </div>
    </div>
  </div>
  <script>
    const traces = {json.dumps(traces, ensure_ascii=False)};
    const rows = {json.dumps(rows, ensure_ascii=False)};
    const angleCols = {json.dumps(angle_cols, ensure_ascii=False)};
    const markerData = {json.dumps(marker_payload, ensure_ascii=False)};
    const plotLayout = {{
      margin: {{l: 55, r: 20, t: 20, b: 45}},
      xaxis: {{title: "time (s)"}},
      yaxis: {{title: "angle (deg)"}},
      hovermode: "x unified",
      legend: {{orientation: "h"}}
    }};
    Plotly.newPlot("plot", traces, plotLayout, {{responsive: true, scrollZoom: true}});

    function nearestIndex(times, time) {{
      let best = 0, bestDiff = Infinity;
      for (let i = 0; i < times.length; i++) {{
        const diff = Math.abs(times[i] - time);
        if (diff < bestDiff) {{ best = i; bestDiff = diff; }}
      }}
      return best;
    }}

    function nearestRow(time) {{
      return rows[nearestIndex(rows.map(row => row.time), time)];
    }}

    function updateTable(row) {{
      if (!row) return;
      document.getElementById("timeLabel").textContent = "time: " + Number(row.time).toFixed(3) + " s";
      const body = document.querySelector("#angleTable tbody");
      body.innerHTML = angleCols.map(col => {{
        const value = row[col];
        const text = value === null || value === undefined || Number.isNaN(value) ? "" : Number(value).toFixed(2);
        return `<tr><td>${{col}}</td><td>${{text}}</td></tr>`;
      }}).join("");
    }}

    function markerTraces(frame) {{
      const sideColor = name => name.startsWith("R") ? "#2563eb" : name.startsWith("L") ? "#dc2626" : "#111827";
      const markerTrace = {{
        type: "scatter3d",
        mode: "markers",
        x: [], y: [], z: [], text: [],
        marker: {{size: 4, color: []}},
        textposition: "top center",
        showlegend: false
      }};
      const lineTrace = {{
        type: "scatter3d",
        mode: "lines",
        x: [], y: [], z: [],
        line: {{width: 7, color: "#374151"}},
        showlegend: false
      }};
      for (const name of markerData.markers || []) {{
        const point = frame[name];
        if (!point) continue;
        markerTrace.x.push(point[0]); markerTrace.y.push(point[1]); markerTrace.z.push(point[2]); markerTrace.text.push(name);
        markerTrace.marker.color.push(sideColor(name));
      }}
      for (const edge of markerData.edges || []) {{
        const a = frame[edge[0]], b = frame[edge[1]];
        if (!a || !b) continue;
        lineTrace.x.push(a[0], b[0], null);
        lineTrace.y.push(a[1], b[1], null);
        lineTrace.z.push(a[2], b[2], null);
      }}
      return [lineTrace, markerTrace];
    }}

    function updateMarkerPlot(time) {{
      if (!markerData.available) return;
      const idx = nearestIndex(markerData.times, time);
      Plotly.react("markerPlot", markerTraces(markerData.frames[idx]), {{
        margin: {{l: 0, r: 0, t: 22, b: 0}},
        title: "TRC marker preview: " + markerData.source,
        scene: {{
          aspectmode: "data",
          camera: {{projection: {{type: "orthographic"}}, eye: {{x: 1.6, y: -2.1, z: 1.2}}}},
          xaxis: {{title: "left-right (m)", zeroline: true, showgrid: true}},
          yaxis: {{title: "front-back (m)", zeroline: true, showgrid: true}},
          zaxis: {{title: "vertical (m)", zeroline: true, showgrid: true}}
        }},
        annotations: [{{text: "Marker preview only; not a full OpenSim model.", showarrow: false, xref: "paper", yref: "paper", x: 0, y: 1.08}}]
      }}, {{responsive: true}});
    }}

    if (markerData.available) {{
      updateMarkerPlot(rows[0].time);
    }} else {{
      document.getElementById("markerPlot").innerHTML = `<p class="muted">${{markerData.reason || "No marker data available."}}</p>`;
    }}

    function syncToTime(time, seekVideo) {{
      const row = nearestRow(time);
      updateTable(row);
      updateMarkerPlot(row.time);
      const video = document.getElementById("video");
      if (seekVideo && video) video.currentTime = row.time;
    }}

    const plot = document.getElementById("plot");
    plot.on("plotly_hover", event => syncToTime(Number(event.points[0].x), false));
    plot.on("plotly_click", event => syncToTime(Number(event.points[0].x), true));
    const video = document.getElementById("video");
    if (video) video.addEventListener("timeupdate", () => syncToTime(video.currentTime, false));
    updateTable(rows[0]);
  </script>
</body>
</html>
"""
    path.write_text(doc, encoding="utf-8")


def _find_processed_video(output_dir: Path) -> Path | None:
    videos = [p for p in sorted(output_dir.glob("*.mp4")) if p.name != "report_video.mp4"]
    return videos[0] if videos else None


def _find_marker_trc(output_dir: Path) -> Path | None:
    candidates = sorted(output_dir.glob("*_LSTM.trc"))
    if candidates:
        return candidates[0]
    candidates = sorted(output_dir.glob("*_m_person*.trc"))
    return candidates[0] if candidates else None


def _display_marker_frames(frames: list[dict], marker_names: list[str]) -> list[dict]:
    xs, ys, zs = [], [], []
    for frame in frames:
        for marker in marker_names:
            point = frame.get(marker)
            if not point or any(value is None for value in point):
                continue
            xs.append(point[0])
            ys.append(point[1])
            zs.append(point[2])
    if not xs or not ys or not zs:
        return frames

    center_x = (min(xs) + max(xs)) / 2
    center_z = (min(zs) + max(zs)) / 2
    floor_y = min(ys)
    converted = []
    for frame in frames:
        converted_frame = {}
        for marker, point in frame.items():
            if not point or any(value is None for value in point):
                converted_frame[marker] = point
                continue
            converted_frame[marker] = [
                point[0] - center_x,
                point[2] - center_z,
                point[1] - floor_y,
            ]
        converted.append(converted_frame)
    return converted


def _summary_html(items: list[str]) -> str:
    if not items:
        return '<p class="muted">No IK quality report was generated.</p>'
    return "<ul>" + "".join(f"<li>{html.escape(item)}</li>" for item in items) + "</ul>"


def _links_html(paths: list[Path]) -> str:
    return " | ".join(f'<a href="{html.escape(path.name)}">{html.escape(path.name)}</a>' for path in paths)


def _person_label(path: Path) -> str:
    stem = path.stem
    marker = "_person"
    if marker in stem:
        return "person" + stem.split(marker, 1)[1]
    return stem[:31]


def _sheet_name(name: str) -> str:
    bad = set("[]:*?/\\")
    clean = "".join("_" if c in bad else c for c in name)
    return clean[:31] or "sheet"


def _safe_sheet(df: pd.DataFrame) -> pd.DataFrame:
    max_rows = 1_000_000
    if len(df) <= max_rows:
        return df
    return df.iloc[:max_rows].copy()


def _safe_float(value) -> float | None:
    try:
        if pd.isna(value):
            return None
        return float(value)
    except Exception:
        return None
