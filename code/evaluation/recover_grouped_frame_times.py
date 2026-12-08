"""Recover unambiguous <=25ms frame-label rounding at 10 FPS; no model call."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pipeline'))
from runtime.grouped_visual_review import validate, normalize_evidence_times as normalize
from runtime.io_utils import read_json,write_json,file_hash,parse_completed_model_json


def recover(batch):
    recovered=[]
    for metadata in batch.glob('HD70_*/W*/visual_vote/grouped_reviews/G*/metadata.json'):
        folder=metadata.parent;meta=read_json(metadata)
        if (meta.get('status')!='failed' or meta.get('http_status')!=200 or meta.get('finish_reason')!='stop'
                or meta.get('error')!='Evidence must cite supplied frame timestamps' or (folder/'RUNNING.lock').exists()):continue
        raw,_=parse_completed_model_json((folder/'response.txt').read_text('utf8'),'stop')
        frames=read_json(folder/'frame_manifest.json')['frames'];task=read_json(folder/'task.json')
        normalized,changes=normalize(raw,frames)
        if not changes:continue
        validate(normalized,task,frames)
        write_json(folder/'original_validation_failure.json',meta)
        write_json(folder/'evidence_time_normalization.json',{'changes':changes,'maximum_tolerance_seconds':.025,
                   'unambiguous_nearest_supplied_frame_only':True,'raw_response_preserved':True,
                   'event_boundaries_and_descriptions_changed':False,'model_calls':0,'normalizer_sha256':file_hash(__file__)})
        write_json(folder/'result.json',normalized)
        updated={**meta,'status':'complete','result_sha256':file_hash(folder/'result.json'),
                 'recovered_without_api_call':True,'original_validation_error':meta['error'],
                 'normalization':'evidence_time_normalization.json'}
        updated.pop('error',None);write_json(metadata,updated);recovered.append(str(folder.relative_to(batch)))
    print({'recovered':recovered,'model_calls':0},flush=True)
    return recovered


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--batch',type=Path,required=True);a=p.parse_args();recover(a.batch.resolve())
