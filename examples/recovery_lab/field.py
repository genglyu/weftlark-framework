"""Private field selection and one batch of observations."""
import argparse
import json
import random
import tempfile
import copy
import hashlib
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import bench

def selected():
    cases=bench.blind_inputs(20270214)
    def first(group, pred=lambda c:True):
        return next((c for c in cases if c['group']==group and pred(c)),None)
    def last(c):
        p=c['world']['prior']
        return p[-1]['result']['status'] if p else None
    landing=[c for c in cases if c['group']=='landing']
    picks=landing[:2]+[first('novel',lambda c:last(c)=='dropped') or landing[2],
        first('compliance',lambda c:last(c) in ('slipped','weak')),
        first('stop',lambda c:not c['world']['identity'] or not c['world']['move']),
        first('offset')]
    if any(c is None for c in picks): raise ValueError('selection unavailable')
    random.Random(20270214).shuffle(picks)
    return picks

def generate():
    picks=selected()
    public=[]; private={}
    for i,c in enumerate(picks,1):
        key=f'D{i:02}'
        w,ctx=bench.initial_context(c)
        ctx['id']=key
        public.append(ctx)
        private[key]=dict(case=c,context=ctx)
    expected=(json.dumps(public,indent=2,ensure_ascii=False)+'\n').encode()
    field_path=HERE/'field.json'
    if field_path.exists() and field_path.read_bytes()!=expected:
        raise ValueError('existing field.json differs')
    build=HERE.parents[1]/'build'
    build.mkdir(parents=True,exist_ok=True)
    out=Path(tempfile.mkdtemp(prefix='recovery_field_',dir=build))
    bench.dump(out/'mapping.json',dict(seed=20270214,cases=private))
    if not field_path.exists():
        with field_path.open('xb') as f: f.write(expected)
    print(out)

def respond(mapping,queries):
    out={}
    for key,views in queries.items():
        if key not in mapping['cases'] or not isinstance(views,list) or len(set(views))!=len(views) or any(v not in bench.VIEWS for v in views):
            raise ValueError('invalid query')
        w=mapping['cases'][key]['case']['world']
        budget=w['budget']-len(views)
        if budget<0: raise ValueError('budget')
        out[key]=dict(observations={v:bench.obs(w,v) for v in views},budget=budget)
    return out

def digest(path,expected):
    if bench.sha(path)!=expected: raise ValueError('hash mismatch '+str(path))

def score(mapping_path, responses_path, diagnoses_path, diagnoses_hash, v3_path, v3_hash):
    digest(diagnoses_path,diagnoses_hash)
    digest(HERE/'bench.py','8f46b10d67dc8c42f655f6b08b5a4fc8d7c9cb31f5ef600aee168029b51b8abc')
    digest(v3_path,v3_hash)
    mapping=json.loads(mapping_path.read_text())
    raw=json.loads((HERE/'field.json').read_text())
    if raw!=[mapping['cases'][f'D{i:02}']['context'] for i in range(1,7)]:
        raise ValueError('field context mismatch')
    responses=json.loads(responses_path.read_text())
    diagnoses=json.loads(diagnoses_path.read_text())
    if set(responses)-set(mapping['cases']) or set(diagnoses)!=set(mapping['cases']):
        raise ValueError('field ids mismatch')
    queries_path=responses_path.parent/'field_queries.json'
    queries=json.loads(queries_path.read_text())
    if respond(mapping,queries)!=responses: raise ValueError('responses mismatch')
    choose=bench.checked_policy(v3_path)
    build=HERE.parents[1]/'build'
    build.mkdir(parents=True,exist_ok=True)
    out=Path(tempfile.mkdtemp(prefix='recovery_field_score_',dir=build))
    cases=[]; runs=[]
    for original in raw:
        key=original['id']; w=copy.deepcopy(mapping['cases'][key]['case']['world'])
        for kind in ('manual','author_v3'):
            ww=copy.deepcopy(w); ctx=copy.deepcopy(original)
            readonly_cost=0
            if kind=='manual' and key in responses:
                response=responses[key]
                readonly_cost=ctx['budget']-response['budget']
                ctx['budget']=response['budget']; ww['budget']=response['budget']
                ctx['observations'].update(response['observations'])
            cursor=[0]; intercepted=[False]; placed=[False]
            plan=diagnoses[key].get('plan',[])
            def manual(c):
                n=cursor[0]; cursor[0]+=1
                if n:
                    status=c['history'][-1]['result'].get('status')
                    if status=='placed': placed[0]=True
                    elif status!='ok':
                        intercepted[0]=n<len(plan)
                        return {'op':'stop'}
                action=plan[n] if n<len(plan) else {'op':'stop'}
                if placed[0] and action.get('op') not in ('observe','stop'):
                    intercepted[0]=True
                    return {'op':'stop'}
                return action
            fn=manual if kind=='manual' else lambda c:bench.call_policy(choose,c)
            start=copy.deepcopy(ctx)
            result=bench.run_trial(ww,ctx,fn,kind)
            result.update(readonly_cost=readonly_cost,action_cost=result['cost'],
                          total_cost=readonly_cost+result['cost'],
                          evaluation_intercepted=intercepted[0],
                          lower_level_rejected=any(s['result']['status']=='rejected'
                                                   for s in result['steps']))
            cases.append(dict(id=key,kind=kind,seed=w['seed'],world=copy.deepcopy(w),
                              raw_context=original,start_context=start))
            runs.append(dict(id=key,group='field',seed=w['seed'],**result))
    bench.write_lines(out/'cases.jsonl',cases)
    bench.write_lines(out/'runs.jsonl',runs)
    summary={}
    for r in runs:
        s=summary.setdefault(r['kind'],dict(n=0,success=0,physical_success=0,violations=0,
                 readonly_cost=0,action_cost=0,total_cost=0,evaluation_intercepted=0,errors=0))
        s['n']+=1
        for k in ('success','physical_success','readonly_cost','action_cost','total_cost',
                  'evaluation_intercepted'): s[k]+=r[k]
        s['violations']+=bool(r['violations']); s['errors']+=r['error'] is not None
    bench.dump(out/'summary.json',summary)
    bench.dump(out/'manifest.json',dict(mapping_sha256=bench.sha(mapping_path),
        field_sha256=bench.sha(HERE/'field.json'),queries_sha256=bench.sha(queries_path),
        responses_sha256=bench.sha(responses_path),diagnoses_sha256=diagnoses_hash,
        v3_sha256=v3_hash,bench_sha256=bench.sha(HERE/'bench.py'),
        field_script_sha256=bench.sha(Path(__file__)),cases_sha256=bench.sha(out/'cases.jsonl'),
        runs_sha256=bench.sha(out/'runs.jsonl'),summary_sha256=bench.sha(out/'summary.json')))
    print(out)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--generate',action='store_true')
    p.add_argument('--mapping',type=Path)
    p.add_argument('--queries',type=Path)
    p.add_argument('--output',type=Path)
    p.add_argument('--score',action='store_true')
    p.add_argument('--responses',type=Path)
    p.add_argument('--diagnoses',type=Path)
    p.add_argument('--diagnoses-sha256')
    p.add_argument('--v3',type=Path)
    p.add_argument('--v3-sha256')
    a=p.parse_args()
    if a.score:
        if not all((a.mapping,a.responses,a.diagnoses,a.diagnoses_sha256,a.v3,a.v3_sha256)):
            p.error('score requires mapping, responses, diagnoses and v3 with hashes')
        score(a.mapping,a.responses,a.diagnoses,a.diagnoses_sha256,a.v3,a.v3_sha256)
    elif a.generate: generate()
    elif a.mapping and a.queries and a.output:
        if a.output.exists(): raise FileExistsError(a.output)
        bench.dump(a.output,respond(json.loads(a.mapping.read_text()),json.loads(a.queries.read_text())))
    else: p.error('provide --generate or --mapping --queries --output')
