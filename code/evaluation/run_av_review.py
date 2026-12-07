"""Pilot an audio-event review and regenerate fusion from completed observations."""

import argparse
import getpass
import importlib.util
import json
import os
from pathlib import Path
import sys


CODE = Path(__file__).resolve().parents[1]
PIPELINE = CODE / 'pipeline'
sys.path.insert(0, str(PIPELINE))

from runtime import av_alignment
from runtime.api import describe_request
from runtime.execution import run_lock
from runtime.io_utils import object_hash, read_json, write_json
from runtime.media import reference


from av_event_review import (ASSOCIATION_STATUSES, OUTPUT_CONTRACT, audit_independent_audio,
                             review_events, reviewed_fusion_prompt)


def run(source, out, video_override):
    experiment = read_json(source / 'experiment.json')
    duration = experiment['duration']
    if not 0 < duration <= 30:
        raise ValueError('Supply a completed short clip or one dataset window (maximum 30 seconds)')
    video = (video_override or Path(experiment['video'])).resolve()
    media = [reference('video', video, fps=10)]
    if media[0]['sha256'] != experiment['source_sha256']:
        raise ValueError('Video bytes differ from the original observations')

    visual = read_json(source / 'visual_global.json')
    audio = read_json(source / 'audio_global.json')
    baseline_prompt = (source / 'fusion/prompt.txt').read_text(encoding='utf-8')
    baseline_request = read_json(source / 'fusion/request.json')
    baseline_audit = read_json(source / 'av_alignment_audit.json')
    before_contract, separator, contract = baseline_prompt.partition(OUTPUT_CONTRACT)
    if not separator or object_hash(baseline_prompt) != baseline_request['prompt_sha256']:
        raise ValueError('The original fusion prompt could not be verified')

    spec = importlib.util.spec_from_file_location('caption_entry', PIPELINE / '8_shotwise_caption.py')
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    provider = entry.CFG
    expected = describe_request(baseline_request['stage'], baseline_prompt, media, provider,
                                baseline_request['provenance'])
    if expected['signature'] != baseline_request['signature']:
        raise ValueError('Current model configuration or video differs from the original fusion request')

    provenance = {'source_sha256': media[0]['sha256'], 'baseline_signature': baseline_request['signature'],
                  'baseline_run': str(source)}
    out.mkdir(parents=True, exist_ok=True)
    with run_lock(out):
        key = os.getenv('QWEN_API_KEY') or getpass.getpass('Qwen credential (hidden): ')
        try:
            review = review_events(out, visual, audio, duration, experiment['shots'], media, provider, key)
            reviewed_prompt = reviewed_fusion_prompt(before_contract, contract, review)
            raw = entry.stage_text(out / 'fusion', 'reviewed_av_merge', reviewed_prompt, media, key,
                                   {**provenance, 'review_sha256': object_hash(review)},
                                   ['<av_alignment>', '</av_alignment>', '## Storyline', '## Action Details',
                                    '## Audio Events', '## Reconciliation Notes', '## Chinese Display'])
            relations, prose, errors = av_alignment.extract(raw)
            relations, _ = av_alignment.normalize_uncertain_phases(relations)
            english, marker, chinese = prose.partition('## Chinese Display')
            english, _ = av_alignment.render_references(english.strip(), relations)
            chinese, _ = av_alignment.render_references(chinese.strip(), relations)
            (out / 'caption_bilingual_raw.txt').write_text(raw, encoding='utf-8')
            (out / 'caption_en.txt').write_text(english, encoding='utf-8')
            (out / 'caption_zh.txt').write_text(chinese, encoding='utf-8')
            independent_errors = audit_independent_audio(relations, review, english, chinese)
            alignment = av_alignment.audit(relations, visual, audio, english, errors + independent_errors)
            formatting = entry.fusion_audit(english, visual, audio, duration)
            write_json(out / 'av_alignment.json', relations)
            write_json(out / 'av_alignment_audit.json', alignment)
            write_json(out / 'fusion_audit.json', formatting)
            counts = {status: sum(row['association_status'] == status for row in review['audio_reviews'])
                      for status in ASSOCIATION_STATUSES}
            summary = {'baseline': str(source), 'reviewed_audio_events': len(review['audio_reviews']),
                       'association_counts': counts, 'independent_audio_passed': not independent_errors,
                       'baseline_alignment_passed': baseline_audit['passed'],
                       'reviewed_alignment_passed': alignment['passed'],
                       'fusion_format_passed': formatting['passed'], 'chinese_display_present': bool(marker and chinese)}
            write_json(out / 'summary.json', summary)
            print(json.dumps(summary, ensure_ascii=False), flush=True)
        finally:
            entry.cost_report(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-run', type=Path, required=True, help='Original completed single-clip run')
    parser.add_argument('--out', type=Path, required=True, help='Separate output directory for the pilot')
    parser.add_argument('--video', type=Path, help='Path to the identical original video if it was moved')
    args = parser.parse_args()
    source, out = args.source_run.resolve(), args.out.resolve()
    if out == source or source in out.parents or out in source.parents:
        parser.error('--out must be separate from --source-run')
    run(source, out, args.video)


if __name__ == '__main__':
    main()
