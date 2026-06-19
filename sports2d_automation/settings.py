from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[1]
INPUTS_DIR = ROOT_DIR / "Inputs"
OUTPUTS_DIR = ROOT_DIR / "Outputs"
MODEL_DIR = ROOT_DIR / "Model"
WORK_DIR = ROOT_DIR / "Work"

SPORTS_ENV = Path(r"D:\Application\Anaconda\envs\sports3d")
PYTHON_EXE = SPORTS_ENV / "python.exe"
SPORTS2D_EXE = SPORTS_ENV / "Scripts" / "sports2d.exe"
LAIUHLRICH_MODEL = MODEL_DIR / "LaiUhlrich2022_scaled.osim"
SPORTS2D_DEMO_VIDEO = SPORTS_ENV / "Lib" / "site-packages" / "Sports2D" / "Demo" / "demo.mp4"

VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".m4v", ".wmv"}


@dataclass(frozen=True)
class RunSettings:
    first_person_height: float = 1.70
    participant_mass: float = 70.0
    participant_masses: tuple[float, ...] | None = None
    visible_side: str = "auto"
    time_start: float | None = None
    time_end: float | None = None
    nb_persons_to_detect: str = "all"
    person_ordering_method: str = "on_click"
    do_ik: bool = True
    use_augmentation: bool = True
    save_img: bool = False
    save_vid: bool = True
    show_realtime_results: bool = False
    pose_model: str = "body_with_feet"
    mode: str = "balanced"
    device: str = "auto"
    backend: str = "auto"
    det_frequency: int = 10
    use_simple_model: bool = False
    feet_on_floor: bool = False

    def time_range(self) -> list[float]:
        if self.time_start is None or self.time_end is None:
            return []
        if self.time_end <= self.time_start:
            return []
        return [self.time_start, self.time_end]

    def visible_side_values(self) -> list[str]:
        values = [part.strip() for part in self.visible_side.replace(";", ",").split(",")]
        values = [value for value in values if value]
        return values or ["auto"]

    def participant_mass_values(self) -> list[float]:
        if self.participant_masses:
            return list(self.participant_masses)
        return [self.participant_mass]
