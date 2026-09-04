"""JSON file storage for the demo: plan.json, lessons/day_NN.json and the plan_build/ artifacts."""

import json
import shutil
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
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)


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

    def clear_lessons(self) -> None:
        if self.lessons_dir.exists():
            shutil.rmtree(self.lessons_dir)

    # --- build artifacts ---
    def build_store(self) -> BuildStore:
        return BuildStore(self.build_dir)
