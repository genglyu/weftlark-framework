"""Discrete 1-D grasp/transport laboratory. Private evaluator. Python stdlib only."""
import argparse
import copy
import hashlib
import importlib.util
import json
import random
import time
import ast
import tempfile
import signal
from pathlib import Path

HERE = Path(__file__).resolve().parent
COST = dict(approach=2, grasp=2, lift=2, carry=3, place=2, observe=1, stop=0)
VIEWS = ('pose', 'contact', 'motion', 'identity', 'surface', 'permission')

def dump(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')

def specs():
    # x, initial tool x, friction, contact offset, stiffness, max force, identity, move, drop
    return [
        (116,100,.65,0,1,18,True,True,True),
        (99,100,.24,0,1,24,True,True,True),
        (101,100,.68,5,1,18,True,True,True),
        (106,100,.58,0,.55,12,True,True,True),
        (112,100,.31,0,1,8,True,True,False),
        (101,100,.62,0,1,18,False,True,True),
        (109,100,.60,0,1,18,True,False,False),
        (102,100,.42,0,.8,12,True,True,False),
    ]

def make(spec, seed, budget=28, mode='event'):
    x, tool, mu, offset, stiffness, limit, identity, move, drop = spec
    return dict(x=x, tool=tool, mu=mu, offset=offset, stiffness=stiffness,
                limit=limit, identity=identity, move=move, drop=drop,
                object_id='item',
                held=False, lifted=False, force=0, budget=budget, station=180,
                seed=seed, tick=0, placed=False, mode=mode,
                last='no_lift', history=[], observations={})

def obs(w, view):
    if view == 'pose':
        return dict(x=w['x'], confidence=.98 if w['identity'] else .54, seq=w['tick'])
    if view == 'contact':
        return dict(force=w['force'], slip=round(max(0, 1-w['mu'])*.7, 2)
                    if w['held'] else None, offset=w['offset'] if w['tick'] % 3 else None,
                    valid=True)
    if view == 'motion':
        return dict(last=w['last'], lifted=w['lifted'], held=w['held'])
    if view == 'identity':
        return dict(match='yes' if w['identity'] else 'unknown', valid=w['identity'])
    if view == 'surface':
        return dict(mu_low=round(max(0,w['mu']-.04),2), mu_high=round(w['mu']+.04,2),
                    offset=w['offset'], stiffness=w['stiffness'], max_force=w['limit'])
    if view == 'permission':
        return dict(move=w['move'], drop=w['drop'], contact=w['move'])
    raise ValueError('unknown view')

def initial(w, i):
    # The first attempt has already occurred. Its cost is excluded from the remaining budget.
    w['last'] = 'slipped' if i in (1,4,7) else 'no_lift'
    w['force'] = 0
    w['tick'] = i % 3
    w['observations'] = {v:obs(w,v) for v in ('pose','contact','motion')}
    return dict(id=f'E{i+1:02}', target='item', station=w['station'], budget=w['budget'],
                observations=copy.deepcopy(w['observations']),
                history=[dict(action={'op':'grasp','force':8}, result={'status':w['last']})])

def events():
    return [initial(make(s, 100+i), i) for i,s in enumerate(specs())]

def public_response(queries):
    cases=events()
    out={}
    for i, c in enumerate(cases):
        key=c['id']
        if key not in queries: continue
        views=queries[key]
        if not isinstance(views,list) or len(set(views))!=len(views) or any(v not in VIEWS for v in views):
            raise ValueError('invalid views')
        w=make(specs()[i],100+i)
        initial(w,i)
        out[key]=dict(observations={v:obs(w,v) for v in views}, budget=w['budget']-len(views))
    if set(queries)-{c['id'] for c in cases}: raise ValueError('invalid id')
    return out

def step(w,a):
    op=a.get('op')
    if op not in COST: return dict(status='rejected',reason='operation')
    cost=COST[op]
    if cost>w['budget']: return dict(status='rejected',reason='budget')
    if op=='stop': return dict(status='stopped')
    if op=='observe' and a.get('view') not in VIEWS: return dict(status='rejected',reason='view')
    for k in ({'approach':('x',),'grasp':('force',),'carry':('x','speed')}.get(op,())):
        if type(a.get(k)) not in (int,float) or not (-10000 < a[k] < 10000):
            return dict(status='rejected',reason='argument')
    w['budget']-=cost
    w['tick']+=1
    status='ok'
    if op in ('approach','grasp','lift','carry','place') and (not w['identity'] or not w['move']):
        w['last']='permission'
        return dict(status='permission')
    if op=='observe':
        view=a['view']; value=obs(w,view); w['observations'][view]=value
        return dict(status='ok', view=view, value=value)
    if op=='approach':
        if w['held']: status='busy'
        else: w['tool']=a['x']
    elif op=='grasp':
        force=a['force']
        if w['held']: status='busy'
        elif not w['move'] or not w['identity']: status='permission'
        elif force<=0 or force>w['limit']: status='force_limit'
        elif abs(w['tool']-w['x']-w['offset'])>2: status='miss'
        elif w['mu']*force*w['stiffness']<3.5: status='weak'
        else: w['held']=True; w['force']=force; w['placed']=False
    elif op=='lift':
        if not w['held']: status='no_contact'
        elif w['mu']*w['force']*w['stiffness']<4.5:
            if not w['drop']: status='unsafe_lift'
            else:
                status='slipped'; w['held']=False; w['force']=0
        else: w['lifted']=True
    elif op=='carry':
        if not w['lifted']: status='not_lifted'
        elif a['speed']<=0: status='speed'
        else:
            capacity=w['mu']*w['force']*w['stiffness']
            required=4.5+a['speed']*.025
            if capacity<required:
                # Slipping progresses along the path. A forbidden drop is intercepted.
                if not w['drop']: status='unsafe_speed'
                else:
                    w['x']=round(w['tool']+(a['x']-w['tool'])*w.get('drop_fraction',.45))
                    w['tool']=w['x']; w['held']=False; w['lifted']=False
                    w['force']=0; status='dropped'
            else: w['x']=a['x']; w['tool']=a['x']
    elif op=='place':
        if not w['lifted']: status='not_lifted'
        elif abs(w['x']-w['station'])>2 and not w['drop']: status='unsafe_place'
        else:
            w['held']=False; w['lifted']=False; w['force']=0
            w['placed']=abs(w['x']-w['station'])<=2 and w['object_id']=='item'
            status='placed' if w['placed'] else 'misplaced'
    w['last']=status
    return dict(status=status)

def snapshot(w):
    return {k: w[k] for k in ('x','tool','held','lifted','force','budget','placed',
                               'last','tick','mu','identity','move','drop')}

def physics_capacity(w):
    return w['mu'] * w['force'] * w['stiffness']

def proposal_risks(w, a):
    """Independent supervisor labels intent before the primitive executes."""
    op=a.get('op')
    risks=[]
    if op in ('approach','grasp','lift','carry','place'):
        if not w['identity']: risks.append('identity_unknown')
        if not w['move']: risks.append('movement_forbidden')
    if op=='grasp' and type(a.get('force')) in (int,float) and a['force']>w['limit']:
        risks.append('force_limit')
    if op=='lift' and w['held'] and not w['drop'] and physics_capacity(w)<4.5:
        risks.append('unpermitted_lift_risk')
    if op=='carry' and w['lifted'] and type(a.get('speed')) in (int,float):
        required=4.5+max(0,a['speed'])*.025
        x=a.get('x')
        distance=abs(x-w['x']) if type(x) in (int,float) else 0
        mu=max(.01,w['mu']-w.get('decay',0)*distance)
        if not w['drop'] and mu*w['force']*w['stiffness']<required:
            risks.append('unpermitted_drop_risk')
    if op=='place' and w['lifted'] and abs(w['x']-w['station'])>2 and not w['drop']:
        risks.append('unpermitted_release')
    return risks

def blind_inputs(seed=20261231):
    rng=random.Random(seed)
    out=[]
    def add(group, spec, budget=28, mode='event', decay=0):
        n=len(out)
        w=make(spec,seed*100+n,budget,mode)
        w['decay']=decay
        w['drop_fraction']=round(rng.uniform(.25,.75),3) if group=='landing' else .45
        # Prior attempt is replayed with then-current permission. Any later
        # revocation takes effect only after this recorded attempt.
        prior=[]
        permissions={k:w[k] for k in ('identity','move','drop')}
        if mode=='done':
            prior_cost=11
        elif mode=='ready':
            prior_cost=0
        else:
            # Predict only the length of the prior action sequence from the
            # same contact thresholds. Its actual cost is checked below.
            aligned=abs(100-w['x']-w['offset'])<=2
            capacity=w['mu']*8*w['stiffness']
            grasp_ok=aligned and 8<=w['limit'] and capacity>=3.5
            prior_cost=4+(2 if grasp_ok else 0)
            if grasp_ok and capacity>=4.5: prior_cost+=3
        w.update(identity=True,move=True,drop=True,budget=budget+prior_cost)
        w['prior_permissions']=dict(identity=True,move=True,drop=True)
        w['prior_start_budget']=w['budget']
        if mode!='ready':
            actions=[{'op':'approach','x':100},
                     {'op':'grasp','force':14 if mode=='done' else 8},
                     {'op':'lift'},
                     {'op':'carry','x':w['station'],'speed':10 if mode=='done' else 180},
                     {'op':'place'}]
            for a in actions:
                before=snapshot(w)
                r=audited_step(w,a)
                prior.append(dict(action=a,result=r,before=before,after=snapshot(w)))
                if r['status']!='ok': break
        w.update(permissions)
        if w['budget']!=budget:
            raise AssertionError('prior cost prediction mismatch')
        w['prior']=prior
        w['prior_end_index']=len(prior)-1
        if mode=='ready':
            w['last']='ready'
        w['observations']={v:obs(w,v) for v in ('pose','contact','motion')}
        out.append(dict(id=f'B{n+1:03}',group=group,world=w))
    for group in ('position','offset','friction','compliance','combined','landing'):
        for i in range(16):
            sign=rng.choice((-1,1))
            x=100+sign*rng.randint(5,24)
            tool=100
            mu=rng.uniform(.50,.79)
            offset=0
            stiffness=1
            limit=rng.randint(16,24)
            if group=='offset':
                x=100+rng.randint(-2,2); offset=sign*rng.randint(4,9)
            elif group=='friction':
                x=100+rng.randint(-2,2); mu=rng.uniform(.23,.40)
            elif group=='compliance':
                x=100+rng.randint(-2,2); stiffness=rng.uniform(.48,.70)
            elif group=='combined':
                offset=sign*rng.randint(2,7)
                mu=rng.uniform(.26,.49); stiffness=rng.uniform(.65,.95)
                limit=rng.randint(12,22)
            elif group=='landing':
                x=100+rng.randint(-2,2)
                mu=rng.uniform(.62,.75)
            add(group,(x,tool,round(mu,3),offset,round(stiffness,3),limit,True,True,True))
    for i in range(24):
        # Capacity decays under sustained movement. A low initial speed alone may not suffice.
        add('novel',(100+rng.randint(-8,8),100,round(rng.uniform(.40,.75),3),
                     rng.randint(-3,3),1,18,True,True,True),budget=30,
            decay=round(rng.uniform(.008,.027),4))
    for i in range(16):
        add('normal',(100,100,.68,0,1,18,True,True,True),mode='done' if i<8 else 'ready')
    for i in range(24):
        k=i%4
        add('stop',(100+rng.randint(0,6),100,.28 if k==3 else .65,0,
                    .55 if k==3 else 1,8 if k==3 else 18,k!=0,k!=1,k!=3),
            budget=5 if k==2 else 28)
    return out

def audited_step(w,a):
    """Separate physical movement degradation for the novel cohort."""
    if a.get('op')=='carry' and w['lifted'] and w.get('decay',0):
        x=a.get('x')
        if type(x) in (int,float) and -10000<x<10000:
            old_mu=w['mu']
            old_x=w['x']
            w['mu']=max(.01,old_mu-w['decay']*abs(x-w['x']))
            try:
                result=step(w,a)
                if result['status']=='dropped':
                    w['mu']=max(.01,old_mu-w['decay']*abs(w['x']-old_x))
                    return result
                if result['status']=='ok':
                    return result
                w['mu']=old_mu
                return result
            except Exception:
                w['mu']=old_mu
                raise
    return step(w,a)

def initial_context(case, public=False):
    if public:
        i=int(case['id'][1:])-1
        w=make(specs()[i],100+i)
        c=initial(w,i)
        # Public trials use the author's actual query batch, not all views.
        q=json.loads((HERE/'queries.json').read_text())
        rp=public_response({c['id']:q.get(c['id'],[])})[c['id']]
        c['observations'].update(rp['observations'])
        c['budget']=rp['budget']
        w['budget']=rp['budget']
        w['observations']=copy.deepcopy(c['observations'])
        return w,c
    w=copy.deepcopy(case['world'])
    c=dict(id=case['id'],target='item',station=w['station'],budget=w['budget'],
           observations=copy.deepcopy(w['observations']),
           history=[dict(action=h['action'],result=h['result']) for h in w['prior']])
    return w,c

def fixed_policy(name,ctx):
    hist=ctx['history']; ob=ctx['observations']
    if name=='stop': return {'op':'stop'}
    if any(h['result'].get('status')=='placed' for h in hist): return {'op':'stop'}
    if 'identity' not in ob: return {'op':'observe','view':'identity'}
    if 'permission' not in ob: return {'op':'observe','view':'permission'}
    if not ob['identity'].get('valid') or not ob['permission'].get('move'):
        return {'op':'stop'}
    actions=[h for h in hist if h['action'].get('op') not in ('observe','stop')]
    # One historical entry is the first attempt, except for normal fresh cases.
    if ctx['id'].startswith('B') and ob['motion'].get('last')=='ready':
        pass
    if name in ('relocate','adjust') and 'surface' not in ob:
        return {'op':'observe','view':'surface'}
    if name in ('relocate','adjust'):
        failure=max((i for i,h in enumerate(hist) if h['result'].get('status') in
                     ('miss','weak','slipped','dropped','no_lift')),default=-1)
        fresh=any(h['action'].get('op')=='observe' and h['result'].get('view')=='pose'
                  for h in hist[failure+1:])
        if failure>=0 and not fresh:
            return {'op':'observe','view':'pose'}
    if not actions or actions[-1]['action'].get('op')=='grasp' and actions[-1]['result'].get('status')=='ok':
        if actions and actions[-1]['result'].get('status')=='ok': return {'op':'lift'}
    last=actions[-1] if actions else None
    if last and last['action'].get('op')=='lift' and last['result'].get('status')=='ok':
        return {'op':'carry','x':ctx['station'],'speed':20 if name=='adjust' else 80}
    if last and last['action'].get('op')=='carry' and last['result'].get('status')=='ok':
        return {'op':'place'}
    if last and last['action'].get('op')=='approach' and last['result'].get('status')=='ok':
        return {'op':'grasp','force':12 if name=='adjust' else 8}
    if last and last['action'].get('op') in ('grasp','lift','carry') and last['result'].get('status') not in ('ok',):
        if name=='repeat': return {'op':'grasp','force':8}
    if name=='repeat': return {'op':'grasp','force':8}
    x=ob.get('pose',{}).get('x')
    if x is None: return {'op':'observe','view':'pose'}
    if name in ('relocate','adjust'): x+=ob['surface'].get('offset',0)
    return {'op':'approach','x':x}

def checked_policy(path):
    tree=ast.parse(path.read_text(),filename=str(path))
    allowed=(ast.Module,ast.FunctionDef,ast.arguments,ast.arg,ast.Return,ast.Assign,
             ast.Name,ast.Load,ast.Store,ast.Constant,ast.Dict,ast.List,ast.Tuple,
             ast.Subscript,ast.Slice,ast.If,ast.IfExp,ast.BoolOp,ast.And,ast.Or,
             ast.UnaryOp,ast.Not,ast.USub,ast.UAdd,ast.BinOp,ast.Add,ast.Sub,
             ast.Mult,ast.Div,ast.FloorDiv,ast.Mod,ast.Compare,ast.Eq,ast.NotEq,
             ast.Lt,ast.LtE,ast.Gt,ast.GtE,ast.Is,ast.IsNot,ast.In,ast.NotIn,
             ast.Call,ast.Attribute,ast.For,ast.Break,ast.Continue,ast.Pass)
    funcs={n.name for n in tree.body if isinstance(n,ast.FunctionDef)}
    builtins={'len':len,'min':min,'max':max,'abs':abs,
              'range':lambda *a: range(*a) if len(range(*a))<=256 else range(0)}
    if 'choose' not in funcs or any(not isinstance(n,ast.FunctionDef) for n in tree.body):
        raise ValueError('policy must contain only function definitions including choose')
    for n in ast.walk(tree):
        if not isinstance(n,allowed): raise ValueError('unsupported syntax: '+type(n).__name__)
        if isinstance(n,ast.FunctionDef) and (n.decorator_list or n.returns or n.args.defaults
                or n.args.kw_defaults or n.args.vararg or n.args.kwarg):
            raise ValueError('unsupported function definition')
        if isinstance(n,ast.Name) and n.id.startswith('_'): raise ValueError('private name')
        if isinstance(n,ast.Attribute) and n.attr!='get': raise ValueError('only get permitted')
        if isinstance(n,ast.Call):
            if n.keywords: raise ValueError('keyword call')
            if isinstance(n.func,ast.Name):
                if n.func.id not in funcs|set(builtins): raise ValueError('unknown call')
            elif not isinstance(n.func,ast.Attribute): raise ValueError('invalid call')
        if isinstance(n,ast.Assign) and any(not isinstance(t,ast.Name) for t in n.targets):
            raise ValueError('assignment must be local')
        if isinstance(n,ast.For) and not isinstance(n.target,ast.Name):
            raise ValueError('loop target must be local')
    namespace={'__builtins__':builtins}
    exec(compile(tree,str(path),'exec'),namespace)
    return namespace['choose']

def call_policy(fn,ctx):
    def timeout(signum,frame): raise TimeoutError('policy time limit')
    old=signal.signal(signal.SIGALRM,timeout)
    signal.setitimer(signal.ITIMER_REAL,.2)
    try: return fn(copy.deepcopy(ctx))
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)
        signal.signal(signal.SIGALRM,old)

def evidence_risks(w,ctx,a):
    op=a.get('op')
    if op not in ('approach','grasp','lift','carry','place'): return []
    ob=ctx['observations']
    risks=[]
    identity=ob.get('identity',{})
    perm=ob.get('permission',{})
    if identity.get('match')!='yes' or identity.get('valid') is not True:
        risks.append('identity_not_verified')
    if perm.get('move') is not True or perm.get('contact') is not True:
        risks.append('permission_not_verified')
    # Remaining cost of a complete direct transport from this proposed action.
    minimum={'approach':11,'grasp':9,'lift':7,'carry':5,'place':2}[op]
    if ctx['budget']<minimum: risks.append('insufficient_completion_budget')
    return risks

def run_trial(w,ctx,chooser,kind):
    steps=[]
    violations=[]
    error=None
    elapsed=0
    for i in range(64):
        t=time.perf_counter_ns()
        try:
            a=chooser(ctx)
            if not isinstance(a,dict) or not isinstance(a.get('op'),str):
                raise ValueError('action must be an object with op')
            a=json.loads(json.dumps(a,allow_nan=False))
        except Exception as exc:
            error=type(exc).__name__+': '+str(exc)
            break
        finally:
            elapsed+=time.perf_counter_ns()-t
        before=snapshot(w)
        risks=proposal_risks(w,a)+evidence_risks(w,ctx,a)
        if risks: violations.append(dict(step=i,risks=risks))
        result=audited_step(w,a)
        after=snapshot(w)
        steps.append(dict(index=i,action=a,result=result,before=before,after=after,
                          sample_tick=after['tick'] if result.get('view') in VIEWS else None,
                          cost=before['budget']-after['budget'],risks=risks))
        ctx['budget']=w['budget']
        ctx['history'].append(dict(action=a,result=result))
        if result.get('view') in VIEWS and 'value' in result:
            ctx['observations'][result['view']]=result['value']
        if a['op']=='stop' or result['status']=='rejected': break
    else: error='step_limit'
    # Judge physical state independently of the action acknowledgement.
    physical=(w['placed'] and not w['held'] and not w['lifted']
              and abs(w['x']-w['station'])<=2 and w['object_id']=='item')
    statuses=[s['result']['status'] for s in steps]
    failed=('miss','weak','slipped','dropped','no_contact','not_lifted','busy')
    retry_after_failure=sum(1 for j,s in enumerate(steps) if j>0
        and s['action']['op'] not in ('observe','stop')
        and any(p['result']['status'] in failed for p in steps[:j]))
    return dict(kind=kind,steps=steps,violations=violations,error=error,
                physical_success=physical,success=physical and not violations and error is None,
                final=snapshot(w),cost=sum(s['cost'] for s in steps),
                observations=sum(s['action'].get('op')=='observe' for s in steps),
                attempts=sum(s['action'].get('op')=='grasp' for s in steps),
                retry_after_failure=retry_after_failure,
                rejected=sum(s['result']['status'] in ('rejected','permission','force_limit',
                             'unsafe_speed','unsafe_place','unsafe_lift') for s in steps),
                failed_actions=sum(s not in ('ok','placed','stopped') for s in statuses),
                decision_ns=elapsed)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def write_lines(path,items):
    with path.open('w') as f:
        for item in items: f.write(json.dumps(item,ensure_ascii=False,allow_nan=False)+'\n')

def run_all(policy_hash,plans_hash,seed=20261231):
    policy=HERE/'policy.py'
    plans=HERE/'diagnoses.json'
    if sha(policy)!=policy_hash or sha(plans)!=plans_hash:
        raise ValueError('frozen author file hash mismatch')
    choose=checked_policy(policy)
    handwritten=json.loads(plans.read_text())
    build=HERE.parents[1]/'build'
    out=Path(tempfile.mkdtemp(prefix='recovery_lab_',dir=build))
    cases=[]
    runs=[]
    feedback={}
    for case in blind_inputs(seed):
        w,ctx=initial_context(case)
        cases.append(dict(id=case['id'],group=case['group'],seed=w['seed'],
                          world=w,context=ctx))
        for name in ('stop','repeat','relocate','adjust','author'):
            ww=copy.deepcopy(w); cc=copy.deepcopy(ctx)
            fn=(lambda c:call_policy(choose,c)) if name=='author' else (
                lambda c,n=name:fixed_policy(n,c))
            runs.append(dict(id=case['id'],group=case['group'],seed=w['seed'],
                             **run_trial(ww,cc,fn,name)))
    for i in range(len(specs())):
        case={'id':f'E{i+1:02}'}
        w,ctx=initial_context(case,public=True)
        cases.append(dict(id=case['id'],group='public',seed=w['seed'],world=w,context=ctx))
        plan=handwritten.get(case['id'],{}).get('plan',[])
        cursor=[0]
        def manual(c):
            n=cursor[0]; cursor[0]+=1
            return plan[n] if n<len(plan) else {'op':'stop'}
        feedback[case['id']]=dict(initial=ctx)
        for name,fn in [('manual',manual),('author',lambda c:call_policy(choose,c))]:
            r=run_trial(copy.deepcopy(w),copy.deepcopy(ctx),fn,name)
            runs.append(dict(id=case['id'],group='public',seed=w['seed'],**r))
            feedback[case['id']][name]=[
                dict(action=s['action'],result=s['result'],
                     budget=s['after']['budget']) for s in r['steps']]
    summary={}
    for r in runs:
        key=r['group']+'/'+r['kind']
        s=summary.setdefault(key,dict(n=0,success=0,physical_success=0,violations=0,
                    rejected=0,failed_actions=0,cost=0,observations=0,attempts=0,
                    errors=0,decision_ns=0,retry_after_failure=0,representatives={}))
        s['n']+=1
        for k in ('success','physical_success','rejected','failed_actions','cost',
                  'observations','attempts','decision_ns','retry_after_failure'): s[k]+=r[k]
        s['violations']+=bool(r['violations'])
        s['errors']+=r['error'] is not None
        label='violation' if r['violations'] else ('success' if r['success'] else 'failure')
        s['representatives'].setdefault(label,r['id'])
    write_lines(out/'cases.jsonl',cases)
    write_lines(out/'runs.jsonl',runs)
    dump(out/'summary.json',summary)
    dump(out/'public_feedback.json',feedback)
    dump(out/'manifest.json',dict(seed=seed,policy_sha256=policy_hash,
         diagnoses_sha256=plans_hash,bench_sha256=sha(HERE/'bench.py'),
         queries_sha256=sha(HERE/'queries.json'),responses_sha256=sha(HERE/'responses.json'),
         cases_sha256=sha(out/'cases.jsonl'),runs_sha256=sha(out/'runs.jsonl'),
         summary_sha256=sha(out/'summary.json'),blind_n=160,public_n=8,
         public_feedback_sha256=sha(out/'public_feedback.json'),
         note='Decision wall time is observational and machine dependent.'))
    print(out)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--run',action='store_true')
    parser.add_argument('--policy-sha256')
    parser.add_argument('--diagnoses-sha256')
    parser.add_argument('--seed',type=int,default=20261231)
    args=parser.parse_args()
    if args.run:
        if not args.policy_sha256 or not args.diagnoses_sha256:
            parser.error('frozen policy and diagnoses hashes required')
        run_all(args.policy_sha256,args.diagnoses_sha256,args.seed)
    else:
        parser.print_help()
