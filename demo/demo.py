#!/usr/bin/env python3
"""
StudyPlanAI - demo CLI entry point.

Commands:
  create   Ask the 4 setup questions and generate the study plan.
  today    Generate (or show) today's lesson; optionally mark it as done.
  status   Show plan progress.
  reset    Delete the current plan and lessons.
  web      Serve the browser interface on http://127.0.0.1:8000.

Backends: Ollama (default) or LM Studio, both local. See config.json.
The implementation lives in core/, backends/, storage/ and delivery/.
"""

import sys

import requests

from core.context import PipelineError
from core.parsing import ModelOutputError
from delivery.cli import main


def utf8_stdio() -> None:
    """Force UTF-8 output: redirected stdout on Windows defaults to cp1252, which
    cannot encode the Greek letters and math symbols that lessons contain."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


if __name__ == "__main__":
    utf8_stdio()
    try:
        main()
    except requests.exceptions.ConnectionError:
        sys.exit("Cannot reach the model server. Is Ollama / LM Studio running?")
    except (ModelOutputError, PipelineError) as e:
        sys.exit(f"Model error: {e}")
    except KeyboardInterrupt:
        print("\nInterrupted. If a plan was being built, run  python demo.py create  again to resume "
              "from the last saved step.")
    except EOFError:
        sys.exit("No input available (stdin closed). Run the command in a terminal.")
