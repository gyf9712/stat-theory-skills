#!/usr/bin/env python
"""Stable absolute-path entry point for the proofaudit package.

    uv run python "C:\\Users\\yguo12\\.claude\\skills\\stat-shared-references\\scripts\\proofaudit_cli.py" <subcommand> ...
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from proofaudit.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
