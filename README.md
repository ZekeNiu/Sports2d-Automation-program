# Sports2D Batch GUI

Windows helper for running [Sports2D](https://github.com/davidpagnon/Sports2D) on videos stored under a local `Inputs` folder. It wraps the installed Sports2D environment with a small PySide6 desktop GUI, creates per-video configurations, runs Sports2D serially, and generates extra reports.

## What It Does

- Scans videos under `Inputs/`.
- Lets you choose height, mass, visible side, detection settings, inverse kinematics, marker augmentation, and output options.
- Runs `sports2d.exe` from `D:\Application\Anaconda\envs\sports3d`.
- Writes future outputs to ASCII-only paths under `Outputs/` so OpenSim can read `.osim` and `.mot` files reliably.
- Generates:
  - `angles_clean.csv`
  - `angles_report.xlsx`
  - `interactive_report.html`
  - `report_video.mp4`
  - `opensim_compatibility_report.txt`
  - `ik_quality_report.txt`
  - `display_name.txt`
  - an optional official Sports2D demo benchmark output from the GUI

## Usage

1. Put each analysis video somewhere under `Inputs/`.
2. Double-click `Run_Sports2D_GUI.bat`.
3. Select videos, enter parameters, and run.
4. Open the generated `interactive_report.html` or the recommended OpenSim files in the output folder.

For detailed Chinese instructions, see [`使用说明.md`](使用说明.md).

The launcher uses:

```bat
D:\Application\Anaconda\envs\sports3d\python.exe
```

Edit `Run_Sports2D_GUI.bat` and `sports2d_automation/settings.py` if the conda environment moves.

## OpenSim Notes

For OpenSim, prefer the matching pair:

- `*_LSTM.osim`
- `*_LSTM_ik.mot`

Do not use `*_angles_person*.mot` as a full OpenSim motion file. That file contains Sports2D report angles for charts and spreadsheets, not complete model coordinates.

External models such as LaiUhlrich are not used by default. The wrapper now follows the Sports2D/Pose2Sim workflow: open the generated LSTM `.osim` model with its matching LSTM IK `.mot`.

Outputs are intentionally stored in ASCII-only directories because OpenSim on Windows can fail to open files when any parent directory contains non-ASCII characters.

## Privacy

This repository intentionally ignores:

- `Inputs/`
- `Outputs/`
- `Work/`
- `Model/`
- videos
- `.trc`, `.mot`, `.c3d`, `.osim`, `.sto`
- logs and caches

Those files may contain private video, body measurements, model data, or analysis results and should not be committed to a public repository.
