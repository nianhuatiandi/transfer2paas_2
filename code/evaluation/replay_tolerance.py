"""Exercise tolerance on saved failures without API calls or source mutations."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'code/pipeline'))
from runtime.io_utils import read_json,write_json,parse_completed_model_json
from runtime import annotations,robustness
spec=importlib.util.spec_from_file_location('entry_replay',ROOT/'code/pipeline/8_shotwise_caption.py')
entry=importlib.util.module_from_spec(spec);spec.loader.exec_module(entry)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--source-run',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    cases=read_json(args.source_run/'cases.json')['cases'];rows=[]
    for case in cases:
        folder=args.source_run/case['case_id'];state=read_json(folder/'batch_case_status.json')
        if state['status']!='failed':continue
        error=state['error'];result={'case_id':case['case_id'],'old_error':error}
        if 'speech_turn' in error:
            turn=re.search(r'speech_turn\d+',error).group()
            metas=list((folder/'audio_legacy'/turn/'listen').glob('attempt*/metadata.json'))
            meta=max(metas,key=lambda p:int(p.parent.name[7:]));prompt=meta.with_name('prompt.txt').read_text('utf8')
            target=json.JSONDecoder().raw_decode(prompt.split('Listening hypothesis: ',1)[1])[0]
            value,_=parse_completed_model_json(meta.with_name('response.txt').read_text('utf8'),'stop')
            selected,audit=robustness.select_target_turns(value['events'],target)
            result.update(outcome='accepted_minor_repair' if selected else 'retained_prior_needs_review',
                          source_response=str(meta.with_name('response.txt')),audit=audit,
                          retained=selected or [robustness.retained_speech(target,audit['reason'])])
        elif 'data_inspection_failed' in error:
            result.update(outcome='provider_rejection_no_bypass',
                          behavior='Optional refinement may retain earlier valid observations with a warning; final fusion can still be rejected.')
        elif 'sequence_group' in error or 'in English' in error:
            exp=read_json(folder/'experiment.json');fixed=[]
            for group in exp['processing_clips']:
                path=folder/group['id']/'inventory/attempt1/response.txt'
                if not path.exists():continue
                value,_=parse_completed_model_json(path.read_text('utf8'),'stop')
                normalized,audit=entry.normalize_stage_format(value,'inventory',group['end']-group['start'])
                annotations.visual_check(normalized,group['end']-group['start'],normalized['people'])
                fixed.append({'clip':group['id'],'format_repairs':audit})
            result.update(outcome='visual_validation_passes',clips=fixed)
        else:
            result.update(outcome='optional_crop_can_fall_back',
                          behavior='Do not invent missing timestamps; retain full-recording observations and mark crop coverage unresolved.')
        rows.append(result)
    report={'policy':robustness.POLICY,'api_calls':0,'source_responses_modified':False,'cases':rows}
    write_json(args.out/'offline_tolerance_replay.json',report)
    print(json.dumps({**{k:v for k,v in report.items() if k!='cases'},'outcomes':[
        {'case_id':r['case_id'],'outcome':r['outcome']} for r in rows]},ensure_ascii=False))


if __name__=='__main__':main()
