"""Pebble's simulation and installation tools."""

from pathlib import Path

SKILL = Path(__file__).resolve().parents[2]
VERSION = (SKILL / "VERSION").read_text(encoding="utf-8").strip()
MIN_PYTHON = (3, 10)
