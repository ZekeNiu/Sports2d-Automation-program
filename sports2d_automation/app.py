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

from .pipeline import VideoJob, discover_videos, official_demo_job, official_demo_settings, run_job, validate_environment
from .settings import INPUTS_DIR, OUTPUTS_DIR, SPORTS2D_DEMO_VIDEO, RunSettings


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
            self.log_message.emit(f"队列 {index}/{len(self.jobs)}")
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
        self.setWindowTitle("Sports2D 批处理工具")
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
        left.addWidget(QLabel(f"输入目录：{INPUTS_DIR}"))
        left.addWidget(self.video_list, 4)

        row = QHBoxLayout()
        self.refresh_button = QPushButton("刷新视频")
        self.run_selected_button = QPushButton("运行选中")
        self.run_all_button = QPushButton("运行全部")
        self.run_demo_button = QPushButton("运行官方 Demo 测试")
        self.stop_button = QPushButton("停止")
        self.open_outputs_button = QPushButton("打开输出目录")
        self.stop_button.setEnabled(False)
        for button in [
            self.refresh_button,
            self.run_selected_button,
            self.run_all_button,
            self.run_demo_button,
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
        self.run_demo_button.clicked.connect(self.run_official_demo)
        self.stop_button.clicked.connect(self.stop_worker)
        self.open_outputs_button.clicked.connect(self.open_outputs)

        self.refresh_videos()
        self._show_environment_issues()

    def _build_settings_box(self) -> QGroupBox:
        box = QGroupBox("分析参数")
        form = QFormLayout(box)

        self.height_input = QDoubleSpinBox()
        self.height_input.setRange(0.5, 2.5)
        self.height_input.setDecimals(3)
        self.height_input.setSingleStep(0.01)
        self.height_input.setValue(1.70)
        form.addRow("身高 (m)", self.height_input)

        self.mass_input = QDoubleSpinBox()
        self.mass_input.setRange(10, 250)
        self.mass_input.setDecimals(1)
        self.mass_input.setSingleStep(1)
        self.mass_input.setValue(70.0)
        form.addRow("体重 (kg)", self.mass_input)

        self.visible_side_input = QLineEdit("auto")
        self.visible_side_input.setPlaceholderText("auto，或 left,front 这类多人列表")
        form.addRow("可见侧", self.visible_side_input)
        visible_side_hint = QLabel("官方 IK 示例会给不同人设置不同可见侧；深蹲、举重等动作若 OpenSim 扭曲，可尝试 front/back/left/right。")
        visible_side_hint.setWordWrap(True)
        form.addRow("", visible_side_hint)

        self.time_start_input = QLineEdit()
        self.time_start_input.setPlaceholderText("留空=从头开始")
        form.addRow("开始时间 (s)", self.time_start_input)

        self.time_end_input = QLineEdit()
        self.time_end_input.setPlaceholderText("留空=直到结尾")
        form.addRow("结束时间 (s)", self.time_end_input)

        self.person_count_input = QLineEdit("all")
        form.addRow("分析人数", self.person_count_input)

        self.do_ik_input = QCheckBox()
        self.do_ik_input.setChecked(True)
        form.addRow("逆运动学 IK", self.do_ik_input)

        self.augmentation_input = QCheckBox()
        self.augmentation_input.setChecked(True)
        form.addRow("标记增强", self.augmentation_input)

        self.save_img_input = QCheckBox()
        self.save_img_input.setChecked(False)
        form.addRow("保存逐帧图片", self.save_img_input)

        self.save_vid_input = QCheckBox()
        self.save_vid_input.setChecked(True)
        form.addRow("保存处理后视频", self.save_vid_input)

        self.simple_model_input = QCheckBox()
        self.simple_model_input.setChecked(False)
        form.addRow("使用简单模型", self.simple_model_input)

        self.feet_on_floor_input = QCheckBox()
        self.feet_on_floor_input.setChecked(False)
        form.addRow("脚贴地修正", self.feet_on_floor_input)

        self.mode_input = QComboBox()
        self.mode_input.addItems(["balanced", "light", "performance"])
        form.addRow("检测模式", self.mode_input)

        self.backend_input = QComboBox()
        self.backend_input.addItems(["auto", "cpu", "cuda"])
        form.addRow("计算后端", self.backend_input)

        self.device_input = QComboBox()
        self.device_input.addItems(["auto", "onnxruntime", "opencv", "openvino"])
        form.addRow("推理引擎", self.device_input)

        self.det_frequency_input = QSpinBox()
        self.det_frequency_input.setRange(1, 100)
        self.det_frequency_input.setValue(10)
        form.addRow("检测间隔", self.det_frequency_input)

        return box

    def refresh_videos(self) -> None:
        self.video_list.clear()
        self.jobs = discover_videos()
        for job in self.jobs:
            item = QListWidgetItem(str(job.video_path.relative_to(INPUTS_DIR)))
            item.setData(Qt.UserRole, job)
            self.video_list.addItem(item)
        self.log(f"发现 {len(self.jobs)} 个视频。")

    def run_selected(self) -> None:
        jobs = [item.data(Qt.UserRole) for item in self.video_list.selectedItems()]
        self._start_jobs(jobs)

    def run_all(self) -> None:
        self._start_jobs(self.jobs)

    def run_official_demo(self) -> None:
        if not SPORTS2D_DEMO_VIDEO.exists():
            QMessageBox.warning(self, "找不到 Demo", f"未找到官方 Demo 视频：{SPORTS2D_DEMO_VIDEO}")
            return
        self._start_jobs([official_demo_job()], settings_override=official_demo_settings())

    def stop_worker(self) -> None:
        if self.worker:
            self.worker.stop()
            self.log("正在请求停止...")

    def open_outputs(self) -> None:
        OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(OUTPUTS_DIR)))

    def _start_jobs(self, jobs: list[VideoJob], settings_override: RunSettings | None = None) -> None:
        if not jobs:
            QMessageBox.information(self, "没有视频", "请先选择至少一个视频。")
            return
        if settings_override is None:
            try:
                settings = self._collect_settings()
            except ValueError as exc:
                QMessageBox.warning(self, "参数错误", str(exc))
                return
        else:
            settings = settings_override
            self.log("使用官方 Demo 基准配置：time_range=1.2-2.7, visible_side=left,front, IK+标记增强开启。")

        self._set_running(True)
        self.worker = Worker(jobs, settings)
        self.worker.log_message.connect(self.log)
        self.worker.finished_all.connect(self._jobs_finished)
        self.worker.start()

    def _collect_settings(self) -> RunSettings:
        start = _optional_float(self.time_start_input.text())
        end = _optional_float(self.time_end_input.text())
        if (start is None) ^ (end is None):
            raise ValueError("开始时间和结束时间需要同时填写，或同时留空。")
        if start is not None and end is not None and end <= start:
            raise ValueError("结束时间必须大于开始时间。")
        persons = self.person_count_input.text().strip() or "all"
        if persons.lower() != "all":
            int(persons)
        visible_side = self.visible_side_input.text().strip() or "auto"
        allowed_sides = {"auto", "right", "left", "front", "back", "none"}
        side_values = [part.strip() for part in visible_side.replace(";", ",").split(",") if part.strip()]
        bad_sides = [value for value in side_values if value not in allowed_sides]
        if bad_sides:
            raise ValueError(f"可见侧只能使用 auto/right/left/front/back/none，错误值：{', '.join(bad_sides)}")
        return RunSettings(
            first_person_height=self.height_input.value(),
            participant_mass=self.mass_input.value(),
            visible_side=visible_side,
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
        self.log("全部任务完成。" if ok else "队列结束，但存在失败或被停止的任务。")

    def _set_running(self, running: bool) -> None:
        self.refresh_button.setEnabled(not running)
        self.run_selected_button.setEnabled(not running)
        self.run_all_button.setEnabled(not running)
        self.run_demo_button.setEnabled(not running)
        self.stop_button.setEnabled(running)

    def _show_environment_issues(self) -> None:
        issues = validate_environment()
        if issues:
            self.log("环境检查发现问题：")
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
