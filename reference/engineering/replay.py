"""Recover idealized moments directly from thermally broadened electrical scans.
Inputs are normalized to e^2/h. Default runs synthetic checks. Optional CSV
(see Engineering.pdf) replays the 16/32 mK case. No lab data in this package.
"""
from argparse import ArgumentParser
from pathlib import Path
from math import pi,log,sqrt
import csv
import numpy as np
from scipy.constants import Boltzmann as k,elementary_charge as e,Planck as h
from scipy.optimize import root
from scipy.special import expit
from numpy.polynomial.legendre import leggauss
from feasibility import solve,grid,GAMMA,V,A,B,SIGMA,NPH,REF
T=.016
UNIT_EV=k*T/e*1e6
THETA=.5
R=40
P0=k*k*T*T/h
def phi(x,j):
    mu,t=j
    if t<=THETA:raise ValueError('Calibration must be colder than the fitted reservoir.')
    y=(x-mu)/t
    return np.where(x.real<0,-np.exp(y)/(1+np.exp(y)),1/(1+np.exp(y)))

def state(j):
    mu,t=j
    return np.array([mu,mu*mu/2+pi*pi*t*t/6])

def synthetic(u,a,b,width=GAMMA):
    """Two thermally broadened, synthetic calibration curves."""
    z,w=grid(16,72)
    g=np.zeros((len(u),2))
    funcs=np.array([expit((z-j)*UNIT_EV/width) for j in (a,b)])
    for i in range(0,len(u),128):
        dd=(z[:,None]-u[i:i+128][None,:])/THETA
        g[i:i+128,:]=((expit(dd)*expit(-dd))*w[:,None]/THETA).T@funcs.T
    return g

def replay(u,g,noise=0.,n=16,m=20):
    if not (u[0]<=-R+1e-9 and u[-1]>=R-1e-9 and np.all(np.diff(u)>0)
            and np.isfinite(g).all() and noise>=0 and g.min()>=-noise and g.max()<=1+noise):
        raise ValueError('Need increasing coverage of [-40,40] and normalized values in [0,1] up to stated error.')
    x,w=grid(n,R)
    p,q=leggauss(m)
    z=x[:,None]+1j*pi*THETA*(1+p[None,:])/2
    G=[np.interp(x,u,c) for c in g.T]
    H,C=(-2*V,2.),(-V,1.)
    ph,pc=phi(z,H),phi(z,C)
    def moment(d,j,check):
        f=np.column_stack((d.real@q/2,(d*z).real@q/2))
        measured=(G[j]*w)@f
        return (measured,w@abs(f)) if check else measured
    def F(y,details=False):
        am,at,bm,bt=y
        a=(am,at);b=(bm,bt)
        t=moment(phi(z,b)-pc,0,details)
        r=moment(ph-phi(z,a),1,details)
        if details:t,Nt=t;r,Nr=r
        leak=SIGMA*T**NPH/P0*(np.array([at,bt])**NPH-1)
        ra=state(a)-state(C)-t
        rb=state(b)-state(H)+r
        ra[1]+=leak[0];rb[1]+=leak[1]
        if not details:return np.r_[ra,rb]
        if not (1<=at<=2 and 1<=bt<=2 and max(abs(am),abs(bm))<=4):
            raise ValueError('Fitted states lie outside the stated tail bound.')
        hot=state(H)-state(b)+t
        P=V*hot[0];Q=hot[1]+2*P
        tail=8*np.exp(-(R-4)/2)*np.array([1.,R+pi*THETA+2])
        eps=noise+np.diff(u).max()**2/(24*sqrt(3)*THETA**2)
        return dict(P=P,Q=Q,gain=P/REF-1,T_A=at,T_B=bt,L1_t=Nt,L1_r=Nr,tail=tail,
            sampling=eps,err_t=Nt*eps+tail,err_r=Nr*eps+tail)
    sol=root(F,[-.5,1.15,-2.7,1.8],tol=1e-11)
    if max(abs(sol.fun))>1e-9:raise ValueError('Probe solve did not converge.')
    return F(sol.x,True)

def report(name=None,noise=.0005):
    if name:
        with Path(name).open(encoding='utf-8-sig',newline='') as f:
            rows=list(csv.DictReader(f))
        u=np.array([float(y['offset_uev']) for y in rows])/UNIT_EV
        g=np.array([[float(y['t_norm']),float(y['r_norm'])] for y in rows])
        print('User scan. 8 mK calibration, 16/32 mK reservoirs. Check model assumptions.')
        for n,m in [(16,20),(32,30)]:print(n,m,replay(u,g,noise,n,m))
        return
    print('Synthetic calculations. No measured scan.')
    for a,b in [(A,B),(.5,1.1),(1.1,.5)]:
        real=solve(grid(44,90),T=T,a=a,b=b,matrix=True)
        x=np.linspace(-R,R,1601)
        g=synthetic(x,a,b)
        print('Centers',a,b,'direct P=',real['p'],'Q=',real['heat']/P0)
        for n,m in ((16,20),(32,30)):
            val=replay(x,g,noise,n,m)
            print('Reconstructed',n,m,'P=',val['P'],'Q=',val['Q'],'gain=',val['gain'])
            assert abs(val['P']-real['p'])<1e-4 and abs(val['Q']-real['heat']/P0)<1e-4
        if a==A:
            print('Pointwise estimates at fitted states:',val)
            print('Unbroadened 10-90 width:',2*GAMMA*log(9),'micro-eV')
            width=np.diff(np.interp([.1,.9],g[:,0],x))[0]*UNIT_EV
            print('Broadened scan 10-90 width:',width,'micro-eV')
            naive=solve(grid(32,80),width=width/(2*log(9)))
            print('Gain if raw width were used as the underlying step width:',naive['gain'])
            assert naive['gain']<0<val['gain']
    print('All synthetic consistency checks passed.')
if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--scan',help='Optional calibration CSV')
    parser.add_argument('--noise',type=float,default=.0005,help='Absolute normalized sample uncertainty')
    args=parser.parse_args()
    report(args.scan,args.noise)
