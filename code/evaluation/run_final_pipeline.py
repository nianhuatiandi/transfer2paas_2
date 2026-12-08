"""Two Flash video observations, grouped 10s Flash review, unchanged whole-audio/AV workflow."""

import argparse
import getpass
import os
from pathlib import Path
import sys

import run_whole_audio_batch
import visual_response_recovery
from runtime import billing, visual_reviewer, visual_profile
from runtime.io_utils import file_hash


def configure_reviewer(enabled, flash_grouped=False):
    visual_reviewer.configure(enabled)
    visual_profile.configure(flash_grouped)
    entry = run_whole_audio_batch.run_batch.entry
    original = entry.implementation_hashes

    def hashes(*args, **kwargs):
        paths = [Path(__file__).resolve(), Path(visual_reviewer.__file__).resolve(),
                 Path(billing.__file__).resolve(), visual_reviewer.CONFIG]
        return {**original(*args, **kwargs), **{str(p.relative_to(entry.ROOT)): file_hash(p) for p in paths}}

    entry.implementation_hashes = hashes
    entry.cost_report = billing.cost_report
    run_whole_audio_batch.run_batch.REVIEW_PROFILE = {
        'visual_dispute_model': 'gpt-6.1-sol' if enabled else 'qwen3.8-omni-flash',
        'visual_dispute_input': 'timestamped 10 FPS full frames plus original detail frames' if enabled else 'native video',
        'av_event_review_model': 'qwen3.8-omni-flash', 'av_event_review_receives_original_audio': True}
    if flash_grouped:
        run_whole_audio_batch.run_batch.REVIEW_PROFILE.update(
            visual_observation_model='qwen3.8-flash',visual_matching_model='qwen3.8-flash',
            visual_dispute_model='qwen3.8-flash',visual_dispute_input=visual_profile.provider()['review_input'],
            visual_review_fps=visual_profile.provider()['review_fps'],
            visual_review_mode='grouped_10s',visual_review_max_seconds=10,visual_review_overlap_seconds=3,
            visual_review_enabled=True,visual_billing_mode='token_plan',
            fusion_model='qwen3.8-omni-flash')


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('--visual-review-provider', choices=('flash-grouped', 'openai', 'qwen'), default='flash-grouped')
    options, remainder = parser.parse_known_args()
    sys.argv = [sys.argv[0], *remainder]
    # These are the switches used for hd70_whole_av_10_20261206.
    for flag in ('--review-av-english', '--visual-vote-review'):
        if flag not in sys.argv:
            sys.argv.append(flag)
    run_whole_audio_batch.configure_audio()
    visual_response_recovery.configure()
    enabled = options.visual_review_provider == 'openai'
    flash_grouped=options.visual_review_provider=='flash-grouped'
    configure_reviewer(enabled,flash_grouped)
    if flash_grouped and not any(flag in sys.argv for flag in ('--prepare-only','--report-only','--check-only','--help','-h')):
        os.environ['QWEN_FLASH_API_KEY']=os.getenv('QWEN_FLASH_API_KEY') or getpass.getpass('Flash Token Plan credential (hidden): ')
    if enabled and not any(flag in sys.argv for flag in ('--prepare-only', '--report-only', '--check-only', '--help', '-h')):
        os.environ['OPENAI_API_KEY'] = os.getenv('OPENAI_API_KEY') or getpass.getpass('OpenAI credential (hidden): ')
    run_whole_audio_batch.run_batch.main()


if __name__ == '__main__':
    main()
