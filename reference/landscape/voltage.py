"""Power from the island voltages. Independent of port_bounds.py's spectral method.
Units and input file per port_bounds.py. rho is a uniform upper bound on
sum_{i,j in {H,A}} T_ij(E), not the reflection of a single contact.
All four ports have one mode each. V>0, mu_H=0, T_H=2, T_C=1, mu_C=V.
"""
import json
import math
import sys
from port_bounds import REF,interval

def power(case,rho=0.0):
    if not 0 <= rho <= 2:
        raise ValueError('Expected a group leakage bound between zero and two')
    v=case['V']
    if not (v>0 and math.isfinite(v)):
        raise ValueError('Expected a positive finite V')
    ma,mb=[interval(case[i]['mu']) for i in ('A','B')]
    lo=ma[0]-mb[1]-v
    hi=ma[1]-mb[0]-v
    if rho:
        ta,tb=[interval(case[i]['T']) for i in ('A','B')]
        if min(*ta,*tb)<=0:
            raise ValueError('Expected strictly positive temperatures')
        t=min(1.,*ta,*tb),max(2.,*ta,*tb)
        mu=min(0.,*ma,*mb),max(v,*ma,*mb)
        area=mu[1]-mu[0]+2*math.log(2)*(t[1]-t[0])
        lo-=rho*area
        hi+=rho*area
    return [v*lo,v*hi]

if __name__ == '__main__':
    with open(sys.argv[1] if len(sys.argv)>1 else 'example.json', encoding='utf-8') as data:
        case=json.load(data)
    for rho in (0,.001,.002,.003):
        ps=power(case,rho)
        print('rho %.3f  guaranteed model interval [%.7f, %.7f]  gain [%.4f%%, %.4f%%]'%
             (rho,*ps,*(100*(x/REF-1) for x in ps)))
