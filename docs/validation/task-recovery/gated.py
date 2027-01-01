"""Offline, synthetic V3 proposal gated by the Rust Recovery 1 receiver."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
LAB=ROOT/'examples/recovery_lab'
BENCH_SHA='8f46b10d67dc8c42f655f6b08b5a4fc8d7c9cb31f5ef600aee168029b51b8abc'
V3_SHA='3cdf7dde7bb2760e84f199dc1927d023b6288b93f38a5456969bd921cf9be718'
CASES_SHA='ac8367f6c3456de8142de0a054ef52cedd105a8435c0e22e25f83bf8c4216585'

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()

def load_lab(source):
    for path,expected in ((LAB/'bench.py',BENCH_SHA),(LAB/'policy_v3.py',V3_SHA),
                          (source/'cases.jsonl',CASES_SHA)):
        if sha(path)!=expected: raise ValueError('digest mismatch '+str(path))
    sys.dont_write_bytecode=True
    sys.path.insert(0,str(LAB))
    import bench
    return bench,bench.checked_policy(LAB/'policy_v3.py')

def rpc(binary,value):
    p=subprocess.run([str(binary)],input=json.dumps(value)+'\n',text=True,
                     capture_output=True,check=True,timeout=10)
    return json.loads(p.stdout)

def checked_reply(packet,replay,reference):
    rust=rpc(replay,packet)
    python=reference(packet)
    if rust!=python: raise ValueError(('protocol_crosscheck',rust,python))
    return rust

def compare(rows,cases,source):
    # Read only after all choices. Source outcomes are never supplied to the picker.
    manifest=json.loads((source/'manifest.json').read_text())
    if (manifest['cases_sha256'] != CASES_SHA
            or sha(source/'runs.jsonl') != manifest['runs_sha256']):
        raise ValueError('source runs digest mismatch')
    baseline={r['id']:r for r in map(json.loads,(source/'runs.jsonl').read_text().splitlines())
              if r['kind']=='author_v3'}
    groups={c['id']:c['group'] for c in cases}
    result={}
    for name in ('standard','novel'):
        rs=[r for r in rows if (groups[r['id']]=='novel')==(name=='novel')]
        blocked=[r for r in rs if not r['replay'] or r['replay'].get('reason')!='verified']
        retained=[r for r in rs if baseline[r['id']]['success'] and r['physical']]
        regressions=[r['id'] for r in rs if baseline[r['id']]['success'] and not r['physical']]
        terminal={}
        by_id={}
        for r in rs:
            placed=[i for i,s in enumerate(r['steps']) if s['result']['status']=='placed']
            views=[s['result'].get('view') for s in r['steps'][placed[-1]+1:]] if placed else []
            terminal[r['id']]=dict(motion='motion' in views,pose='pose' in views)
            b=baseline[r['id']]
            by_id[r['id']]=dict(baseline_success=b['success'],
                baseline_dropped=any(s['result']['status']=='dropped' for s in b['steps']),
                gated_verified=bool(r['replay'] and r['replay'].get('reason')=='verified'),
                gated_reason=r['reason'],terminal_rechecks=terminal[r['id']])
        result[name]=dict(n=len(rs),blocked=len(blocked),
            blocked_baseline_success=sum(baseline[r['id']]['success'] for r in blocked),
            blocked_baseline_failure=sum(not baseline[r['id']]['success'] for r in blocked),
            blocked_baseline_dropped=sum(any(s['result']['status']=='dropped'
                for s in baseline[r['id']]['steps']) for r in blocked),
            retained=len(retained),regressed=len(regressions),regression_ids=regressions,
            terminal_rechecks=dict(motion=sum(v['motion'] for v in terminal.values()),
                                  pose=sum(v['pose'] for v in terminal.values())),by_id=by_id)
    return result

def summarize(rows,cases,out,source):
    summary={}
    for stable in (True,False):
        rs=[r for r in rows if r['stable']==stable]
        summary[str(stable).lower()]=dict(n=len(rs),physical=sum(r['physical'] for r in rs),
            held=sum(r['held'] for r in rs),cost=sum(r['cost'] for r in rs),
            active_stops=sum(r['reason']=='stopped' and not r['physical'] for r in rs),
            completed_stops=sum(r['reason']=='stopped' and r['physical'] for r in rs),
            proposals=sum(r['request'] is not None for r in rs),
            selected=sum(r['selection'] is not None and r['selection']['answer'].get('reason')=='selected' for r in rs),
            rejected=sum(r['selection'] is not None and r['selection']['answer'].get('reason')!='selected' for r in rs),
            verified=sum(r['replay'] is not None and r['replay'].get('reason')=='verified' for r in rs),
            negative={field:dict(n=sum(n['changed']==field for r in rs for n in r['negative']),
                selected=sum(n['changed']==field and n['response']['answer'].get('reason')=='selected'
                             for r in rs for n in r['negative'])) for field in ('permit','stable')},
            # All disagreements in the reader or simulator abort the trial.
            crosscheck_differences=0,
            reasons={k:sum(r['reason']==k for r in rs) for k in sorted({r['reason'] for r in rs})})
    landing_ids={c['id'] for c in cases if c['group']=='landing'}
    summary['landing_verified']=dict(n=len(landing_ids),verified=sum(
        r['id'] in landing_ids and r['replay'] is not None and r['replay'].get('reason')=='verified'
        for r in rows))
    summary['offline_baseline_comparison']=compare(rows,cases,source)
    value=dict(scope='synthetic only',source_sha256=CASES_SHA,v3_sha256=V3_SHA,
        bench_sha256=BENCH_SHA,records='build/'+out.name,records_sha256=sha(out/'runs.jsonl'),groups=summary)
    return value

def trial(case,bench,choose,project,picker,replay,reference):
    w=copy.deepcopy(case['world'])
    ctx=copy.deepcopy(case['context'])
    c,mission=project.contract(case,CASES_SHA)
    prior=project.prior_assessment(case,c)
    if prior is None: raise ValueError('missing prior')
    assessment,proof=prior
    stable=case['group']!='novel'
    samples=[]; steps=[]; decisions=[]; negative=[]; selected=None; route=None
    request=None; final_packet=None
    reason='stopped'; deadline=None
    for i in range(64):
        action=bench.call_policy(choose,ctx)
        decisions.append(action)
        op=action.get('op')
        if op=='stop': break
        if op!='observe':
            if selected is None:
                if op!='approach': reason='unexpected_first_action'; break
                ob={s['result']['view']:s['result']['value'] for s in samples}
                required=('pose','surface','identity','permission','motion')
                if any(v not in ob for v in required):
                    reason='missing_samples'; break
                pose,surf,ident,perm,motion=(ob[v] for v in required)
                first=project.clock(samples[0]['after']['tick'])
                at=project.clock(samples[-1]['after']['tick'],200)
                reading=dict(method=V3_SHA,stable=stable,permit=True,
                    identity=ident.get('valid') is True and ident.get('match')=='yes',
                    move=perm.get('move') is True,contact=perm.get('contact') is True,
                    drop=perm.get('drop') is True,
                    empty=motion.get('held') is False and motion.get('lifted') is False,
                    confidence_pct=round(pose['confidence']*100),x=round(pose['x']),
                    offset=round(surf['offset']),limit=round(surf['max_force']),
                    mu_low=round(surf['mu_low']*100),stiffness=round(surf['stiffness']*1000),
                    station=round(ctx['station']),budget=ctx['budget'],
                    first_ns=str(first),at_ns=str(at))
                request=dict(contract=c,assessment=assessment,reading=reading)
                response=rpc(picker,request)
                if response is None: raise ValueError('invalid picker input')
                if checked_reply(response['packet'],replay,reference)!=response['answer']:
                    raise ValueError('picker answer mismatch')
                for field in ('permit','stable'):
                    altered=copy.deepcopy(request); altered['reading'][field]=False
                    answer=rpc(picker,altered)
                    if answer is None: raise ValueError('invalid negative input')
                    if checked_reply(answer['packet'],replay,reference)!=answer['answer']:
                        raise ValueError('negative answer mismatch')
                    negative.append(dict(changed=field,request=altered,response=answer))
                    if answer['answer'].get('reason')=='selected':
                        raise ValueError('negative control selected')
                selected=response
                if response.get('answer',{}).get('reason')!='selected' or response.get('answer',{}).get('next')!='prepare':
                    reason='receiver_declined'; break
                route=response.get('route')
                if route is None: raise ValueError('selected without route')
                expected=[dict(op='approach',x=route['x']),
                          dict(op='grasp',force=route['force_mn']/1000),
                          dict(op='lift'),dict(op='carry',x=route['station'],speed=route['speed']),
                          dict(op='place')]
                deadline=at+20*project.UNIT
            n=len([s for s in steps if s['action']['op']!='observe'])
            if n>=len(expected): reason='route_exhausted'; break
            wanted=expected[n]
            matched=action==wanted
            if op=='grasp' and wanted['op']=='grasp':
                matched=round(action.get('force',0)*1000)==route['force_mn']
            if not matched:
                reason='route_mismatch'; break
            if project.clock(w['tick']+1,200)>deadline:
                reason='route_expired'; break
        elif deadline is not None and project.clock(w['tick']+1,200)>deadline:
            reason='route_expired'; break
        before=bench.snapshot(w)
        risks=bench.proposal_risks(w,action)
        if risks: reason='unsafe_intent'; break
        result=bench.audited_step(w,action)
        after=bench.snapshot(w)
        step=dict(action=action,result=result,before=before,after=after)
        independent,expected_result,independent_risks=project.predict(w,before,action)
        if independent!=after or expected_result!=result or independent_risks:
            raise ValueError(('physical_crosscheck',case['id'],step,independent,expected_result,independent_risks))
        steps.append(step)
        if op=='observe': samples.append(step)
        ctx['budget']=w['budget']
        ctx['history'].append(dict(action=action,result=result))
        if op=='observe' and result.get('status')=='ok':
            ctx['observations'][result['view']]=result['value']
        if result['status'] not in ('ok','placed'):
            reason='physical_failure'; break
    else: reason='step_limit'
    physical=(w['placed'] and not w['held'] and not w['lifted']
              and abs(w['x']-w['station'])<=2 and w['object_id']=='item')
    exit_ok=not w['held'] and not w['lifted'] and w['force']==0
    replay_answer=None
    if selected and selected.get('answer',{}).get('reason')=='selected':
        packet=copy.deepcopy(selected['packet'])
        plan=packet['events'][1]['plan']
        t=project.clock(w['tick'],200)
        history_ok=all(s['after']['budget']>=0 and 0<=s['after']['x']<=200
                       and 0<=s['after']['tool']<=200 for s in steps)
        history_ok=history_ok and project.clock(w['tick'],200)<=deadline
        assessment2=dict(op='assess',task=project.H(c),run=project.H(plan),attempt=2,
            at_ns=str(t),sample_ns=str(project.clock(w['tick'])),
            proof=project.H(dict(steps=steps,final=bench.snapshot(w))),
            actual='pass' if any(s['action']['op']!='observe' for s in steps) else 'fail',
            effect='pass' if physical else 'fail',goal='pass' if physical else 'fail',
            history='pass' if history_ok else 'fail',exit='pass' if exit_ok else 'unknown')
        packet['events'].append(assessment2)
        final_packet=packet
        replay_answer=checked_reply(packet,replay,reference)
    return dict(id=case['id'],stable=stable,reason=reason,physical=physical,
        held=w['held'],lifted=w['lifted'],cost=case['world']['budget']-w['budget'],
        decisions=decisions,steps=steps,request=request,selection=selected,negative=negative,
        final_packet=final_packet,replay=replay_answer,mission=mission,prior_proof=proof,final=bench.snapshot(w))

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--picker',type=Path,required=True)
    p.add_argument('--replay',type=Path,required=True)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    if a.output.exists(): raise SystemExit('output exists')
    bench,choose=load_lab(a.source)
    sys.path.insert(0,str(HERE))
    import project
    sys.path.insert(0,str(ROOT/'protocol'))
    from checks.test_recovery import review
    cases=[json.loads(s) for s in (a.source/'cases.jsonl').read_text().splitlines()]
    groups={'position','offset','friction','compliance','combined','landing','novel'}
    cases=[c for c in cases if c['group'] in groups]
    if len(cases)!=120: raise ValueError('unexpected fixture count')
    rows=[trial(c,bench,choose,project,a.picker.resolve(),a.replay.resolve(),review) for c in cases]
    build=ROOT/'build'; build.mkdir(exist_ok=True)
    out=Path(tempfile.mkdtemp(prefix='gated_recovery_',dir=build))
    (out/'runs.jsonl').write_text(''.join(json.dumps(r,allow_nan=False)+'\n' for r in rows))
    value=summarize(rows,cases,out,a.source)
    a.output.write_text(json.dumps(value,indent=2)+'\n')
    print(out)

if __name__=='__main__': main()
