"""Finite sine data rule. See README.md. Offline, fixed model only."""
from pathlib import Path
import argparse,csv,hashlib
from fractions import Fraction as Q
D=10**10
WEIGHTS=Path(__file__).with_name('sparse.txt')
def weights():
    b=WEIGHTS.read_bytes()
    if hashlib.sha256(b).hexdigest()!='9f286044bf034d0b9e50a91cb8f89e678782d97e9439d14260484b210fb05a69':raise ValueError('coefficient file changed')
    return {(i,k):Q(w,D) for i,k,w in [map(int,r.split()) for r in b.splitlines()]}
def estimate(data):
    w=weights()
    if set(data)!=set(w):raise ValueError('incorrect sample schedule')
    for i,k in w:
        for j,l in w:
            if i==j and k<l and not -Q(2,40000)<=data[i,k]-data[j,l]<=2+Q(2,40000):
                raise ValueError('inconsistent with positive bounded slope')
    return sum(w[a]*data[a] for a in data)
def read(f):
    reader=csv.reader(f)
    if next(reader,None)!=['row','phase','I_over_a']:raise ValueError('expected row,phase,I_over_a')
    data={}
    for i,k,y in reader:
        key=int(i),int(k)
        if len(y)>48 or any(t not in '+-.0123456789' for t in y):raise ValueError('plain decimals only')
        if key in data:raise ValueError('duplicate point')
        data[key]=Q(y)
        if len(data)>64:raise ValueError('too many rows')
    return data
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('csv')
    p.add_argument('--acknowledge-model',action='store_true')
    a=p.parse_args()
    if not a.acknowledge_model:p.error('read the model in README, then use --acknowledge-model')
    with open(a.csv,encoding='utf-8-sig') as f:m=estimate(read(f))
    r=Q(742,1000000)
    print('Conditional M1, exact center',m,'approx %.10f'%float(m),'radius 0.000742')
    print('Sign',('unresolved' if abs(m)<=r else ('positive' if m>0 else 'negative')))
