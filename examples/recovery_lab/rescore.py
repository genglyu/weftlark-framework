"""Paired rescore of immutable laboratory and frozen policies."""
import argparse
import copy
import json
import tempfile
import hashlib
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
LOCKS={
    'bench.py':'8f46b10d67dc8c42f655f6b08b5a4fc8d7c9cb31f5ef600aee168029b51b8abc',
    'cases.json':'b4d1b6a49dc539275d414745c3a72009f81488d28104deedcb172f93e00f0678',
    'queries.json':'9fb3664bca6564ef7ed8c64f795cf6fbb03cbf8c966d4e6469aae16ec474b65e',
    'responses.json':'c3fe773abfade922b99ab63add81f88244cba5d4d1f8fb52503bbb7ad0dbfa58',
    'policy.py':'f1a94b995be6118d4b661651db9f786b60a580eacff6a224564393121e48fc6d',
    'diagnoses.json':'99f6d1613aed7acf64be1db63407f43c0954bfcc4e78ca6576517d740a89daa5',
    'brief.md':'466df2dda07ead3b44611a671ad8a47c651affb5ba9b706e8d8c5edff4178e85',
    'api.md':'279f70f2fb6890c3194dd54e5afd58f8249a5d8faa716bd5507ee21a532a6cc6',
    'PLAN.md':'ff3f838c203635da2fad2c440d1f44c79d4a69df1e639138745a9afedc902876',
}
for filename,expected in LOCKS.items():
    if hashlib.sha256((HERE/filename).read_bytes()).hexdigest()!=expected:
        raise ValueError('locked file mismatch '+filename)
sys.path.insert(0,str(HERE))
import bench

def guarded(initial_length):
    def choose(c):
        h=c['history']; extra=h[initial_length:]; ob=c['observations']; b=c['budget']
        stop={'op':'stop'}
        if any(x['result'].get('status')=='placed' for x in h): return stop
        if any(x['result'].get('status') not in ('ok','placed') for x in extra): return stop
        for view in ('identity','permission'):
            if view not in ob:
                return {'op':'observe','view':view} if b>=13 else stop
        if not ob['identity'].get('valid') or ob['identity'].get('match')!='yes': return stop
        p=ob['permission']
        if not (p.get('move') and p.get('contact') and p.get('drop')): return stop
        for view in ('pose','surface'):
            if view not in ob:
                return {'op':'observe','view':view} if b>=12 else stop
        s=ob['surface']; pose=ob['pose']
        if pose.get('confidence',0)<.8 or s.get('max_force',0)<=0: return stop
        actions=[x for x in extra if x['action'].get('op')!='observe']
        if not actions:
            if b<11: return stop
            return {'op':'approach','x':pose['x']+s['offset']}
        op=actions[-1]['action']['op']
        if op=='approach' and b>=9: return {'op':'grasp','force':s['max_force']}
        if op=='grasp' and b>=7: return {'op':'lift'}
        if op=='lift' and b>=5: return {'op':'carry','x':c['station'],'speed':10}
        if op=='carry' and b>=2: return {'op':'place'}
        return stop
    return choose

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--v2-sha256',required=True)
    p.add_argument('--v3-sha256')
    p.add_argument('--seeds',type=int,nargs='+',default=[20261231,20270119])
    a=p.parse_args()
    files={'author':('policy.py','f1a94b995be6118d4b661651db9f786b60a580eacff6a224564393121e48fc6d'),
           'author_v2':('policy_v2.py',a.v2_sha256)}
    if a.v3_sha256: files['author_v3']=('policy_v3.py',a.v3_sha256)
    policies={}
    for name,(file,digest) in files.items():
        path=HERE/file
        if bench.sha(path)!=digest: raise ValueError('hash mismatch '+file)
        policies[name]=bench.checked_policy(path)
    build=HERE.parents[1]/'build'
    build.mkdir(parents=True,exist_ok=True)
    out=Path(tempfile.mkdtemp(prefix='recovery_rescore_',dir=build))
    all_manifests=[]
    for seed in a.seeds:
        dest=out/str(seed); dest.mkdir()
        cases=[]; runs=[]
        for case in bench.blind_inputs(seed):
            w,c=bench.initial_context(case)
            cases.append(dict(id=case['id'],group=case['group'],seed=w['seed'],world=w,context=c))
            names=('stop','repeat','relocate','adjust','guarded',*policies)
            for name in names:
                if name=='guarded': fn=guarded(len(c['history']))
                elif name in policies: fn=lambda ctx,f=policies[name]:bench.call_policy(f,ctx)
                else: fn=lambda ctx,n=name:bench.fixed_policy(n,ctx)
                r=bench.run_trial(copy.deepcopy(w),copy.deepcopy(c),fn,name)
                runs.append(dict(id=case['id'],group=case['group'],seed=w['seed'],**r))
        for i in range(len(bench.specs())):
            key=f'E{i+1:02}'
            w,c=bench.initial_context(dict(id=key),public=True)
            cases.append(dict(id=key,group='public',seed=w['seed'],world=w,context=c))
            for name in ('guarded',*policies):
                fn=guarded(len(c['history'])) if name=='guarded' else (
                    lambda ctx,f=policies[name]:bench.call_policy(f,ctx))
                runs.append(dict(id=key,group='public',seed=w['seed'],
                                 **bench.run_trial(copy.deepcopy(w),copy.deepcopy(c),fn,name)))
        summary={}
        for r in runs:
            key=r['group']+'/'+r['kind']
            s=summary.setdefault(key,dict(n=0,success=0,physical_success=0,violations=0,
                rejected=0,failed_actions=0,cost=0,observations=0,attempts=0,errors=0,
                decision_ns=0,retry_after_failure=0,representatives={}))
            s['n']+=1
            for k in ('success','physical_success','rejected','failed_actions','cost',
                      'observations','attempts','decision_ns','retry_after_failure'): s[k]+=r[k]
            s['violations']+=bool(r['violations']); s['errors']+=r['error'] is not None
            label='violation' if r['violations'] else ('success' if r['success'] else 'failure')
            s['representatives'].setdefault(label,r['id'])
        bench.write_lines(dest/'cases.jsonl',cases); bench.write_lines(dest/'runs.jsonl',runs)
        bench.dump(dest/'summary.json',summary)
        manifest=dict(seed=seed,blind_n=160,public_n=8,policies=files,
             bench_sha256=bench.sha(HERE/'bench.py'),rescore_sha256=bench.sha(Path(__file__)),
             cases_sha256=bench.sha(dest/'cases.jsonl'),runs_sha256=bench.sha(dest/'runs.jsonl'),
             summary_sha256=bench.sha(dest/'summary.json'))
        bench.dump(dest/'manifest.json',manifest)
        all_manifests.append(manifest)
    bench.dump(out/'manifest.json',all_manifests)
    print(out)

if __name__=='__main__': main()
