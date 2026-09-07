"""JSON file storage for the demo: plan.json, lessons/day_NN.json and the plan_build/ artifacts."""

import json
import os
import shutil
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]  # demo/
DATA_DIR = BASE_DIR / "data"

# Pipeline artifacts, in pipeline order. delete_from(name) relies on this order.
ARTIFACT_NAMES = (
    "00_inputs",
    "01_queries",
    "02_sources",
    "03_curriculum",
    "04_schedule",
    "05_review",
    "06_repair",
)


def _read_json(path: Path) -> dict | None:
    """Return the parsed file, or None if it is missing or not valid JSON."""
    if not path.exists():
        return None
    try:
        with path.open(encoding="utf-8") as f:
            obj = json.load(f)
    except (json.JSONDecodeError, OSError):
        return None
    return obj if isinstance(obj, dict) else None


def _write_json(path: Path, obj: dict) -> None:
    """Serialise into a temporary file beside the target, then replace it in one step.

    Writing straight into the target truncates it first, so an interrupt mid-write leaves a
    half-written file. For plan.json that is not a corrupt file the user can inspect: usable_plan()
    correctly reads it as "no plan at all", the interface offers to start over, and the history is
    gone. os.replace is atomic on Windows as well as POSIX.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f"{path.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


class BuildStore:
    """The intermediate artifacts of one plan build, one JSON file each."""

    def __init__(self, build_dir: Path):
        self.build_dir = Path(build_dir)

    def path(self, name: str) -> Path:
        if name not in ARTIFACT_NAMES:
            raise ValueError(f"Unknown artifact '{name}'. Known: {', '.join(ARTIFACT_NAMES)}")
        return self.build_dir / f"{name}.json"

    def load(self, name: str) -> dict | None:
        return _read_json(self.path(name))

    def save(self, name: str, obj: dict) -> None:
        _write_json(self.path(name), obj)

    def delete_from(self, name: str) -> None:
        """Delete `name` and every artifact that comes after it in pipeline order."""
        self.path(name)  # raises ValueError for an unknown name
        for later in ARTIFACT_NAMES[ARTIFACT_NAMES.index(name):]:
            p = self.build_dir / f"{later}.json"
            if p.exists():
                p.unlink()

    def wipe(self) -> None:
        if self.build_dir.exists():
            shutil.rmtree(self.build_dir)

    def status(self) -> str | None:
        """'in_progress' | 'complete' from 00_inputs.json, or None when there is no build."""
        inputs = self.load("00_inputs")
        return inputs.get("status") if inputs else None

    def mark_complete(self) -> None:
        inputs = self.load("00_inputs") or {}
        inputs["status"] = "complete"
        self.save("00_inputs", inputs)


class JsonStorage:
    """plan.json and lessons/ under one data directory."""

    def __init__(self, data_dir: Path = DATA_DIR):
        self.data_dir = Path(data_dir)

    @property
    def plan_file(self) -> Path:
        return self.data_dir / "plan.json"

    @property
    def lessons_dir(self) -> Path:
        return self.data_dir / "lessons"

    @property
    def build_dir(self) -> Path:
        return self.data_dir / "plan_build"

    # --- plan ---
    def plan_exists(self) -> bool:
        return self.plan_file.exists()

    def load_plan(self) -> dict | None:
        return _read_json(self.plan_file)

    def save_plan(self, plan: dict) -> None:
        _write_json(self.plan_file, plan)

    def record_progress(self, day: int, entry: dict) -> dict | None:
        """Merge `entry` into plan['progress'][str(day)] and save. None when there is no plan.

        Additive: a plan written before this field existed simply gains it on first use, and the
        CLI, which never reads it, keeps working.
        """
        plan = self.load_plan()
        if plan is None:
            return None
        progress = plan.setdefault("progress", {})
        progress[str(day)] = {**progress.get(str(day), {}), **entry}
        self.save_plan(plan)
        return plan

    def delete_plan(self) -> None:
        if self.plan_file.exists():
            self.plan_file.unlink()

    # --- lessons ---
    def lesson_path(self, day: int) -> Path:
        return self.lessons_dir / f"day_{day:02d}.json"

    def load_lesson(self, day: int) -> dict | None:
        return _read_json(self.lesson_path(day))

    def save_lesson(self, day: int, lesson: dict) -> None:
        _write_json(self.lesson_path(day), lesson)

    def save_answers(self, day: int, answers: list) -> None:
        """Store the chosen option indices on the lesson they answer. No-op if it is not there."""
        lesson = self.load_lesson(day)
        if lesson is None:
            return
        lesson["answers"] = answers
        self.save_lesson(day, lesson)

    def append_exercises(self, day: int, items: list) -> dict | None:
        """Add exercises to the lesson's extra_exercises, creating the key. None if it is not there.

        Additive, like record_progress: a lesson written before this field existed simply gains it,
        and the CLI, which never reads it, keeps working.
        """
        lesson = self.load_lesson(day)
        if lesson is None:
            return None
        lesson["extra_exercises"] = list(lesson.get("extra_exercises") or []) + list(items)
        self.save_lesson(day, lesson)
        return lesson

    def clear_lessons(self) -> None:
        if self.lessons_dir.exists():
            shutil.rmtree(self.lessons_dir)

    # --- build artifacts ---
    def build_store(self) -> BuildStore:
        return BuildStore(self.build_dir)
