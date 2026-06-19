from __future__ import annotations

import sys
import traceback
from threading import Event

from PySide6.QtCore import QThread, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .pipeline import VideoJob, discover_videos, run_job, validate_environment
from .settings import INPUTS_DIR, OUTPUTS_DIR, RunSettings


class Worker(QThread):
    log_message = Signal(str)
    finished_all = Signal(bool)

    def __init__(self, jobs: list[VideoJob], settings: RunSettings) -> None:
        super().__init__()
        self.jobs = jobs
        self.settings = settings
        self.stop_event = Event()

    def stop(self) -> None:
        self.stop_event.set()

    def run(self) -> None:
        ok = True
        for index, job in enumerate(self.jobs, start=1):
            if self.stop_event.is_set():
                ok = False
                break
            self.log_message.emit(f"Queue {index}/{len(self.jobs)}")
            try:
                result = run_job(job, self.settings, log=self.log_message.emit, stop_event=self.stop_event)
                ok = ok and result.success
            except Exception:
                ok = False
                self.log_message.emit(traceback.format_exc())
        self.finished_all.emit(ok)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Sports2D Batch Tool")
        self.resize(1100, 760)
        self.jobs: list[VideoJob] = []
        self.worker: Worker | None = None

        root = QWidget()
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)

        left = QVBoxLayout()
        right = QVBoxLayout()
        layout.addLayout(left, 2)
        layout.addLayout(right, 1)

        self.video_list = QListWidget()
        self.video_list.setSelectionMode(QListWidget.MultiSelection)
        left.addWidget(QLabel(f"Input directory: {INPUTS_DIR}"))
        left.addWidget(self.video_list, 4)

        row = QHBoxLayout()
        self.refresh_button = QPushButton("Refresh")
        self.run_selected_button = QPushButton("Run selected")
        self.run_all_button = QPushButton("Run all")
        self.stop_button = QPushButton("Stop")
        self.open_outputs_button = QPushButton("Open outputs")
        self.stop_button.setEnabled(False)
        for button in [
            self.refresh_button,
            self.run_selected_button,
            self.run_all_button,
            self.stop_button,
            self.open_outputs_button,
        ]:
            row.addWidget(button)
        left.addLayout(row)

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        left.addWidget(self.log_box, 3)

        right.addWidget(self._build_settings_box())
        right.addStretch(1)

        self.refresh_button.clicked.connect(self.refresh_videos)
        self.run_selected_button.clicked.connect(self.run_selected)
        self.run_all_button.clicked.connect(self.run_all)
        self.stop_button.clicked.connect(self.stop_worker)
        self.open_outputs_button.clicked.connect(self.open_outputs)

        self.refresh_videos()
        self._show_environment_issues()

    def _build_settings_box(self) -> QGroupBox:
        box = QGroupBox("Analysis settings")
        form = QFormLayout(box)

        self.height_input = QDoubleSpinBox()
        self.height_input.setRange(0.5, 2.5)
        self.height_input.setDecimals(3)
        self.height_input.setSingleStep(0.01)
        self.height_input.setValue(1.70)
        form.addRow("Height (m)", self.height_input)

        self.mass_input = QDoubleSpinBox()
        self.mass_input.setRange(10, 250)
        self.mass_input.setDecimals(1)
        self.mass_input.setSingleStep(1)
        self.mass_input.setValue(70.0)
        form.addRow("Mass (kg)", self.mass_input)

        self.visible_side_input = QComboBox()
        self.visible_side_input.addItems(["auto", "right", "left", "front", "back", "none"])
        form.addRow("Visible side", self.visible_side_input)

        self.time_start_input = QLineEdit()
        self.time_start_input.setPlaceholderText("blank = start")
        form.addRow("Start time (s)", self.time_start_input)

        self.time_end_input = QLineEdit()
        self.time_end_input.setPlaceholderText("blank = end")
        form.addRow("End time (s)", self.time_end_input)

        self.person_count_input = QLineEdit("all")
        form.addRow("Persons", self.person_count_input)

        self.do_ik_input = QCheckBox()
        self.do_ik_input.setChecked(True)
        form.addRow("Inverse kinematics", self.do_ik_input)

        self.augmentation_input = QCheckBox()
        self.augmentation_input.setChecked(True)
        form.addRow("Marker augmentation", self.augmentation_input)

        self.save_img_input = QCheckBox()
        self.save_img_input.setChecked(False)
        form.addRow("Save frame images", self.save_img_input)

        self.save_vid_input = QCheckBox()
        self.save_vid_input.setChecked(True)
        form.addRow("Save processed video", self.save_vid_input)

        self.simple_model_input = QCheckBox()
        self.simple_model_input.setChecked(False)
        form.addRow("Use simple model", self.simple_model_input)

        self.feet_on_floor_input = QCheckBox()
        self.feet_on_floor_input.setChecked(False)
        form.addRow("Feet on floor", self.feet_on_floor_input)

        self.mode_input = QComboBox()
        self.mode_input.addItems(["balanced", "light", "performance"])
        form.addRow("Detection mode", self.mode_input)

        self.backend_input = QComboBox()
        self.backend_input.addItems(["auto", "cpu", "cuda"])
        form.addRow("Compute backend", self.backend_input)

        self.device_input = QComboBox()
        self.device_input.addItems(["auto", "onnxruntime", "opencv", "openvino"])
        form.addRow("Inference engine", self.device_input)

        self.det_frequency_input = QSpinBox()
        self.det_frequency_input.setRange(1, 100)
        self.det_frequency_input.setValue(10)
        form.addRow("Detection interval", self.det_frequency_input)

        return box

    def refresh_videos(self) -> None:
        self.video_list.clear()
        self.jobs = discover_videos()
        for job in self.jobs:
            item = QListWidgetItem(str(job.video_path.relative_to(INPUTS_DIR)))
            item.setData(Qt.UserRole, job)
            self.video_list.addItem(item)
        self.log(f"Found {len(self.jobs)} video(s).")

    def run_selected(self) -> None:
        jobs = [item.data(Qt.UserRole) for item in self.video_list.selectedItems()]
        self._start_jobs(jobs)

    def run_all(self) -> None:
        self._start_jobs(self.jobs)

    def stop_worker(self) -> None:
        if self.worker:
            self.worker.stop()
            self.log("Stop requested...")

    def open_outputs(self) -> None:
        OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(OUTPUTS_DIR)))

    def _start_jobs(self, jobs: list[VideoJob]) -> None:
        if not jobs:
            QMessageBox.information(self, "No video", "Select at least one video first.")
            return
        try:
            settings = self._collect_settings()
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid settings", str(exc))
            return

        self._set_running(True)
        self.worker = Worker(jobs, settings)
        self.worker.log_message.connect(self.log)
        self.worker.finished_all.connect(self._jobs_finished)
        self.worker.start()

    def _collect_settings(self) -> RunSettings:
        start = _optional_float(self.time_start_input.text())
        end = _optional_float(self.time_end_input.text())
        if (start is None) ^ (end is None):
            raise ValueError("Start time and end time must both be filled, or both left blank.")
        if start is not None and end is not None and end <= start:
            raise ValueError("End time must be greater than start time.")
        persons = self.person_count_input.text().strip() or "all"
        if persons.lower() != "all":
            int(persons)
        return RunSettings(
            first_person_height=self.height_input.value(),
            participant_mass=self.mass_input.value(),
            visible_side=self.visible_side_input.currentText(),
            time_start=start,
            time_end=end,
            nb_persons_to_detect=persons,
            do_ik=self.do_ik_input.isChecked(),
            use_augmentation=self.augmentation_input.isChecked(),
            save_img=self.save_img_input.isChecked(),
            save_vid=self.save_vid_input.isChecked(),
            mode=self.mode_input.currentText(),
            backend=self.backend_input.currentText(),
            device=self.device_input.currentText(),
            det_frequency=self.det_frequency_input.value(),
            use_simple_model=self.simple_model_input.isChecked(),
            feet_on_floor=self.feet_on_floor_input.isChecked(),
        )

    def _jobs_finished(self, ok: bool) -> None:
        self._set_running(False)
        self.log("All jobs finished." if ok else "Queue ended with a failed or stopped job.")

    def _set_running(self, running: bool) -> None:
        self.refresh_button.setEnabled(not running)
        self.run_selected_button.setEnabled(not running)
        self.run_all_button.setEnabled(not running)
        self.stop_button.setEnabled(running)

    def _show_environment_issues(self) -> None:
        issues = validate_environment()
        if issues:
            self.log("Environment issues:")
            for issue in issues:
                self.log(f"  - {issue}")

    def log(self, message: str) -> None:
        self.log_box.append(message)
        self.log_box.verticalScrollBar().setValue(self.log_box.verticalScrollBar().maximum())


def _optional_float(text: str) -> float | None:
    value = text.strip()
    return None if not value else float(value)


def main() -> int:
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
