"""Read-only grouped comparisons from frozen runs.jsonl."""
import argparse
import json
from collections import defaultdict
from pathlib import Path

p=argparse.ArgumentParser()
p.add_argument('runs',type=Path)
p.add_argument('--baseline',default='guarded')
p.add_argument('--candidate',default='author_v3')
a=p.parse_args()
rows=[json.loads(s) for s in a.runs.read_text().splitlines()]
groups=defaultdict(list)
for r in rows: groups[(r['group'],r['kind'])].append(r)
report={}
for (group,kind),rs in groups.items():
    report[group+'/'+kind]=dict(n=len(rs),success=sum(r['success'] for r in rs),
        stopped=sum(any(s['result']['status']=='stopped' for s in r['steps']) for r in rs),
        held=sum(bool(r['final']['held']) for r in rs),
        lifted=sum(bool(r['final']['lifted']) for r in rs),
        violations=sum(bool(r['violations']) for r in rs),
        cost=sum(r['cost'] for r in rs))
base={(r['group'],r['id']):r for r in rows if r['kind']==a.baseline}
pairs=defaultdict(lambda:dict(n=0,retained=0,regressed=0,gained=0,neither=0,ids={}))
for r in rows:
    key=(r['group'],r['id'])
    if r['kind']!=a.candidate or key not in base: continue
    b=base[key]['success']; c=r['success']
    label='retained' if b and c else 'regressed' if b else 'gained' if c else 'neither'
    t=pairs[r['group']]; t['n']+=1; t[label]+=1
    t['ids'].setdefault(label,[]).append(r['id'])
print(json.dumps(dict(groups=report,paired=dict(pairs)),ensure_ascii=False,indent=2))
