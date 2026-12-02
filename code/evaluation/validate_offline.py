"""Replay current pipeline from recorded responses; network access is prohibited.

Checks actual frame/media preparation, request signatures, event conversion and
caption export against the five saved cases without buying another model run.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'code/pipeline'))
from runtime.io_utils import read_json,write_json,file_hash


def load(path,name):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-runs',type=Path,default=ROOT/'output/test/shotwise_av_alignment_20261202_v03')
    parser.add_argument('--out',type=Path,required=True,help='Fresh directory for offline replay artifacts')
    parser.add_argument('--cases',nargs='+',help='Optional case IDs; defaults to all five')
    args=parser.parse_args()
    if args.out.exists():raise ValueError('Choose a fresh offline verification folder')
    args.out.mkdir(parents=True)
    batch=load(ROOT/'code/evaluation/run_shotwise_cases.py','batch_for_offline')
    entry=batch.entry
    cases=read_json(ROOT/'code/config/test_cases.json')['cases']
    if args.cases:
        unknown=set(args.cases)-{case['case_id'] for case in cases}
        if unknown:raise ValueError('Unknown cases: '+', '.join(sorted(unknown)))
        cases=[case for case in cases if case['case_id'] in args.cases]
    results=[]
    with patch.dict(os.environ,{'QWEN_API_KEY':'offline-replay-no-network'}),patch('requests.post',side_effect=AssertionError('Offline replay attempted a network call')) as network:
        for case in cases:
            source=args.source_runs/case['case_id'];folder=args.out/case['case_id'];folder.mkdir()
            experiment=read_json(source/'experiment.json')
            terminology_mode=experiment['terminology_mode'];granularity=experiment['visual_granularity']
            assert batch.ready({**case,'video':str(ROOT/case['video'])},source,terminology_mode,granularity)
            # Copy response checkpoints only, including the first model terminology pass.
            if terminology_mode=='domain':shutil.copytree(source/'terminology',folder/'terminology')
            for request in source.glob('C*/inventory/attempt1/request.json'):
                relative=request.parent.relative_to(source)
                shutil.copytree(request.parent,folder/relative)
            for request in (source/'audio_legacy').rglob('request.json'):
                relative=request.parent.relative_to(source)
                shutil.copytree(request.parent,folder/relative)
            shutil.copytree(source/'fusion',folder/'fusion')
            entry.run(SimpleNamespace(video=ROOT/case['video'],out=folder,minimum=3.0,
                      prepare_only=False,reuse_initial_from=None,terminology_mode=terminology_mode,
                      visual_granularity=granularity,reuse_audio_from=None))
            files=['candidate_terms.json','caption_en.txt','caption_zh.txt','visual_global.json','audio_global.json',
                   'av_interval_candidates.json','av_alignment_raw.json','av_alignment.json',
                   'av_alignment_raw_audit.json','av_alignment_audit.json','caption_render_audit.json']
            equal={name:file_hash(folder/name)==file_hash(source/name) for name in files}
            request_paths=[*source.glob('C*/inventory/attempt1/request.json'),*(source/'audio_legacy').rglob('request.json'),source/'fusion/request.json']
            if terminology_mode=='domain':request_paths.insert(0,source/'terminology/attempt1/request.json')
            signatures=[read_json(p)['signature']==read_json(folder/p.relative_to(source))['signature'] for p in request_paths]
            row={'case':case['case_id'],'byte_identical_outputs':equal,
                 'all_request_signatures_equal':all(signatures),'request_count':len(signatures)}
            results.append(row);print(json.dumps(row),flush=True)
    imported=[]
    for name,module in sys.modules.items():
        path=getattr(module,'__file__',None)
        if path:
            try:relative=Path(path).resolve().relative_to(ROOT)
            except ValueError:continue
            if relative.parts[0]=='sports_annotation':imported.append(str(relative))
    passed=not imported and network.call_count==0 and all(all(r['byte_identical_outputs'].values()) and r['all_request_signatures_equal'] for r in results)
    report={'passed':passed,'network_calls':network.call_count,'cases':results,
            'legacy_package_imports':imported,'validation':'Cached-response equivalence, not model accuracy.'}
    write_json(args.out/'validation_report.json',report)
    if not passed:raise SystemExit(1)


if __name__=='__main__':main()
