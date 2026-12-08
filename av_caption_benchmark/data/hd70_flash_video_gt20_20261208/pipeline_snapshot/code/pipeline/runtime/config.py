"""Only current model settings, paths and prompt resources."""
from pathlib import Path
from .io_utils import read_json

ROOT=Path(__file__).resolve().parents[3]
CODE=ROOT/'code'
PROMPTS=CODE/'prompt'
CFG=read_json(CODE/'config/provider.json')
ACTIVE_PROMPTS=[PROMPTS/'baselines/qwen38_official_caption.txt',
                PROMPTS/'terminology/discover.txt',
                PROMPTS/'shotwise_caption/segment_context.txt',
                PROMPTS/'shotwise_caption/official_merge_adapter.txt',
                PROMPTS/'sequence/shot_inventory.txt',PROMPTS/'sequence/atomic_inventory.txt',
                PROMPTS/'shotwise_caption/atomic_merge_adapter.txt',PROMPTS/'sequence/audio.txt']
ACTIVE_PROMPTS += [PROMPTS/'sequence'/(name+'.txt') for name in
                  ('audio_reconcile','audio_layers','speech_turns','speech_bursts',
                   'transient_probe','transient_reconcile')]
ACTIVE_PROMPTS += [PROMPTS/'shotwise_caption/av_alignment.txt']
