"""config.json loading. config.json is user data (git-ignored); config.example.json is the template."""

import json
import shutil
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]  # demo/
CONFIG_FILE = BASE_DIR / "config.json"
CONFIG_EXAMPLE = BASE_DIR / "config.example.json"


def load_config(config_file: Path = CONFIG_FILE, example: Path = CONFIG_EXAMPLE) -> dict:
    if not config_file.exists():
        shutil.copy(example, config_file)
        print(f"[info] Created {config_file.name} from example. Edit it if needed.")
    with config_file.open(encoding="utf-8") as f:
        return json.load(f)
