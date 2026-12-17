"""Offline four-harmonic consistency check. Calibrated polarity only.
Rational arithmetic on printed decimal input. No instrument access.
Use: python harmonic.py nominal.csv --error 0.000002 --curvature 4
"""
from fractions import Fraction as Q
from math import isqrt
from itertools import combinations
from argparse import ArgumentParser
import csv,json

class Conflict(ValueError):pass

def project(rows):
    """Project inequalities A*x+B*y<=C onto x, including x,y>=0."""
    lower,upper=[],[]
    lo,hi=Q(0),None
    def bound(a,c):
        nonlocal lo,hi
        if a>0:
            hi=c/a if hi is None else min(hi,c/a)
        elif a<0:lo=max(lo,c/a)
        elif c<0:raise Conflict('inconsistent constraints')
    for a,b,c in rows+[(Q(0),Q(-1),Q(0))]:
        if b>0:upper.append((a,b,c))
        elif b<0:lower.append((a,b,c))
        else:bound(a,c)
    for a,b,c in upper:
        for d,e,f in lower:
            bound(b*d-e*a,b*f-e*c)
    if hi is not None and (lo>hi or hi<=0):raise Conflict('empty positive projection')
    return lo,hi

def enclose(rows,eps,curv,windows=10):
    if eps<0 or curv<0:raise ValueError('need nonnegative error and curvature cap')
    if not 4<=windows<=16 or len(rows)<2*windows+1:raise ValueError('4 to 16 windows, at least two steps each')
    if any(len(r)!=5 for r in rows):raise ValueError('need exactly x,H1,H2,H3,H4')
    if any(a[0]>=b[0] for a,b in zip(rows,rows[1:])):raise ValueError('strictly increasing x required')
    ix=[i*(len(rows)-1)//windows for i in range(windows+1)]
    cert=[]
    for n in (2,3):
        eq=[]
        for l,r in zip(ix,ix[1:]):
            span=rows[r][0]-rows[l][0]
            dx=[rows[i+1][0]-rows[i][0] for i in range(l,r)]
            area=sum(d*(rows[i][n]+rows[i+1][n])/2 for i,d in enumerate(dx,l))
            avgerr=eps+curv*sum(d**3 for d in dx)/(12*span)
            eq.append(((rows[r][n-1]-rows[l][n-1])/span,(rows[l][n+1]-rows[r][n+1])/span,2*n*area/span,2*eps/span,2*n*avgerr))
        cons=[]
        for (x,y,z,e,f),(a,b,c,g,h) in combinations(eq,2):
            for sign in (-1,1):
                cons.append((sign*(x-a)-e-g,sign*(y-b)-e-g,sign*(z-c)+f+h))
        cert.append((project(cons),project([(b,a,c) for a,b,c in cons])))
    b,c=cert[0][1],cert[1][0]
    if any(a==0 or d is None for a,d in (b,c)):return {'status':'insufficient_information'}
    out={'status':'bounded_under_model','peak':rootbounds(b[0]*c[0],b[1]*c[1]),
            'gain_H2_over_H3':rootbounds(b[0]/c[1],b[1]/c[0]),
            'windows':windows,'interpretation':'Conditional necessary interval in scan units. No certification of model validity.'}
    l,u=cert[0][0]
    if u is not None:out['gain_H2_over_H1']=rootbounds(l*l/(b[1]*c[1]),u*u/(b[0]*c[0]))
    return out

def rootbounds(lo,hi):
    scale=10**9
    def f(z):return isqrt((z.numerator*scale*scale)//z.denominator)
    def show(q):return '%d.%09d'%divmod(q,scale)
    return [show(f(lo)),show(f(hi)+1)]

def decimal(s):
    if len(s)>48 or any(t not in '+-.0123456789' for t in s):
        raise ValueError('use plain decimals of at most 48 characters')
    return Q(s)

def load(path):
    with open(path,encoding='utf-8-sig',newline='') as f:
        r=csv.reader(f)
        if next(r,None)!=['x','H1','H2','H3','H4']:raise ValueError('bad header')
        data=[]
        for line in r:
            if len(data)>=100000:raise ValueError('too many rows for this research verifier')
            data.append([decimal(s) for s in line])
        return data

def check(path,eps,cap,windows=10):
    try:return enclose(load(path),decimal(eps),decimal(cap),windows)
    except Conflict as ex:return {'status':'inconsistent_with_assumptions','reason':str(ex)}

if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('csv')
    p.add_argument('--error',required=True,help='uniform sample error for every signed channel')
    p.add_argument('--curvature',required=True,help='a priori sup of |Y_n second derivative|, n=2 and 3')
    p.add_argument('--windows',type=int,default=10)
    opt=p.parse_args()
    print(json.dumps(check(opt.csv,opt.error,opt.curvature,opt.windows),indent=2))
