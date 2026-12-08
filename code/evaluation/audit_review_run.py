"""Verify the controlled review experiment against its original observations."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
from runtime.io_utils import file_hash, read_json, write_json


def audit(batch, source):
    checks, errors = [], []
    def check(name, ok, path):
        checks.append({'check': name, 'passed': bool(ok), 'path': str(path.relative_to(batch))})
        if not ok:
            errors.append(checks[-1])
    for plan_path in sorted(batch.glob('HD70_*/window_plan.json')):
        plan = read_json(plan_path)
        original = read_json(source / plan_path.relative_to(batch))
        check('same_source_video', plan['source_sha256'] == original['source_sha256'], plan_path)
        for window in plan['windows']:
            folder = plan_path.parent / window['id']
            old = source / folder.relative_to(batch)
            status = folder / 'status.json'
            if not status.is_file():
                continue
            check('window_complete', read_json(status).get('status') == 'complete', status)
            check('same_audio_events', file_hash(folder / 'audio_global.json') == file_hash(old / 'audio_global.json'), folder / 'audio_global.json')
            for path in folder.glob('C*/visual_votes/**/response.txt'):
                check('same_visual_observation_response', file_hash(path) == file_hash(source / path.relative_to(batch)), path)
            for path in folder.glob('audio_legacy/whole_source/**/response.txt'):
                check('same_whole_audio_response', file_hash(path) == file_hash(source / path.relative_to(batch)), path)
            adjudication = folder / 'visual_vote/adjudication.json'
            rows = read_json(adjudication)['resolutions']
            prior = read_json(old / 'visual_vote/adjudication.json')['resolutions']
            check('same_review_targets', [r['folder'] for r in rows] == [r['folder'] for r in prior], adjudication)
            visual = {row['id']: row for row in read_json(folder / 'visual_global.json')['events']}
            for row in rows:
                root = folder / 'visual_vote/disputes' / row['folder']
                old_root = old / 'visual_vote/disputes' / row['folder']
                task = json.loads((root / 'prompt.txt').read_text('utf8').split('SOURCE OBSERVATIONS:\n', 1)[1])
                old_task = json.loads((old_root / 'prompt.txt').read_text('utf8').split('SOURCE OBSERVATIONS:\n', 1)[1])
                check('same_question_nearby_actions_and_window', task == old_task, root / 'prompt.txt')
                expected = [max(0., round(task['disputed_point']['start'] - 3, 6)),
                            min(read_json(folder / 'experiment.json')['duration'], round(task['disputed_point']['end'] + 3, 6))]
                check('three_second_padding_clamped_to_window', expected == row['source_window_seconds'], root)
                manifest = read_json(root / 'frame_manifest.json')
                frames = manifest['frames'][:manifest['context_count']]
                duration = expected[1] - expected[0]
                sampled = (manifest['context_fps'] == 10 and frames and frames[0]['time'] < .101
                           and duration - frames[-1]['time'] < .15
                           and all(0 < b['time'] - a['time'] < .15 for a, b in zip(frames, frames[1:])))
                check('ten_fps_covers_whole_context', sampled, root / 'frame_manifest.json')
                request = read_json(root / 'request.json')
                check('image_only_high_detail_openai_request', request['inference']['model'] == 'gpt-6.1-sol'
                      and request['inference']['image_detail'] == 'high'
                      and all(a['kind'] == 'image' for a in request['attachments']), root / 'request.json')
                reply = folder / 'visual_vote/disputes' / row['response_path']
                check('accepted_response_path_exists', reply.is_file(), reply)
                if reply.is_file():
                    check('actual_model_is_gpt61sol', read_json(reply.with_name('metadata.json')).get('returned_model') == 'gpt-6.1-sol', reply)
                if row['keep_event']:
                    check('gpt_wording_replaces_draft', row['event_id'] in visual and row['final_observation'] in visual[row['event_id']]['detail'], root)
                else:
                    check('rejected_candidate_removed', row['event_id'] not in visual, root)
            for name in ('fusion_audit.json', 'av_alignment_audit.json'):
                check('final_' + name, read_json(folder / name)['passed'], folder / name)
    result = {'checked_windows': sum(c['check'] == 'window_complete' for c in checks),
              'checked_reviews': sum(c['check'] == 'actual_model_is_gpt61sol' for c in checks),
              'review_adapter_passed': all(c['passed'] for c in checks if not c['check'].startswith('final_')),
              'final_output_checks_passed': all(c['passed'] for c in checks if c['check'].startswith('final_')),
              'passed': not errors, 'failed_checks': errors, 'checks': checks,
              'scope': 'Input identity, model identity, sampling, replacement, and format/alignment; not human accuracy validation.'}
    write_json(batch / 'review_run_audit.json', result)
    print(json.dumps({k: result[k] for k in ('checked_windows', 'checked_reviews', 'passed', 'failed_checks')}, ensure_ascii=False))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--batch', type=Path, required=True)
    parser.add_argument('--source', type=Path, required=True)
    args = parser.parse_args()
    audit(args.batch.resolve(), args.source.resolve())
