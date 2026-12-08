"""Separate visual credentials/settings from the original audio and AV provider."""
import copy
from pathlib import Path
from .io_utils import read_json

CONFIG = Path(__file__).resolve().parents[2] / 'config/visual_flash.json'
_provider = None


def configure(enabled=True):
    global _provider
    _provider = read_json(CONFIG) if enabled else None


def provider():
    return copy.deepcopy(_provider)
