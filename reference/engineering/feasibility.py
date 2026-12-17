"""Hypothetical chiral two-filter heat-engine screen. Python + numpy/scipy.
Synthetic transmissions, one borrowed phonon fit. SI conversions are explicit.
This is a sensitivity calculation, not a simulation of an existing chip.
"""
from math import log,sqrt
from itertools import product
import numpy as np
from scipy.constants import Boltzmann as k, Planck as h, elementary_charge as e
from scipy.special import expit
from scipy.optimize import root,brentq
from numpy.polynomial.legendre import leggauss

REF=.316346711370206
V=1.28
A=.75
B=.75
GAMMA=.30 # microelectronvolts
NPH=5.709
SIGMA=2.752e-8 # W/K**NPH. From doi:10.1038/s41467-019-13566-8 Fig 5.
def grid(N,L):
    y,w=leggauss(N)
    x=(np.arange(-L,L)[:,None]+(1+y)/2).ravel()
    return x,np.tile(w/2,2*L)

def transmissions(x,t,r):
    # Channels H,A,C,B. Rows are destinations. A and B are floating.
    # t controls (C,B)->(H,A), r the opposite direction.
    z=np.zeros((len(x),4,4))
    for i,j,p in [(0,2,t),(2,0,r)]:
        z[:,i,j]=np.sqrt(p)
        z[:,i+1,j+1]=-z[:,i,j]
        z[:,i+1,j]=np.sqrt(1-p)
        z[:,i,j+1]=z[:,i+1,j]
    assert np.max(abs(z@z.transpose(0,2,1)-np.eye(4)))<1e-12
    return z*z

def solve(G,T=.016,width=GAMMA,a=A,b=B,v=V,scale=1.,K=0.,floor=0.,matrix=False):
    x,w=G
    wX=w*x; unit=k*k*T*T/h; unitV=k*T/e
    def gate(u):return floor+(1-2*floor)*expit((x-u)*1e6*unitV/width)
    t,r=gate(a),gate(b)
    if matrix:S=transmissions(x,t,r)
    def occ(y):return np.where(x<0,-expit(y),expit(-y))
    H,C=occ(v+x/2),occ(v+x)
    def evaluate(z,full=False):
        aa,ga,bb,gb=z
        TA,TB=1/ga,1/gb
        fA,fB=occ(aa+ga*x),occ(bb+gb*x)
        if matrix:
            occs=np.column_stack((H,fA,C,fB))
            currents=(occs-np.einsum('nij,nj->ni',S,occs)).T
        else:
            currents=np.array([t*(H-C)+(1-t)*(H-fB),t*(fA-fB)+(1-t)*(fA-C),
                               r*(C-H)+(1-r)*(C-fA),r*(fB-fA)+(1-r)*(fB-H)])
        leaks=SIGMA*scale*T**NPH/unit*(np.array([TA,TB])**NPH-1)+K*(np.array([TA,TB])-1)
        I,X=currents@w,currents@wX
        if full:return I,X,leaks
        return np.array([I[1],X[1]+leaks[0],I[3],X[3]+leaks[1]])
    z=root(evaluate,[v,.85,v,.55],tol=1e-12)
    aa,ga,bb,gb=z.x
    assert max(abs(z.fun))<1e-10 and min(ga,gb)>0
    I,X,L=evaluate(z.x,True)
    assert max(abs(I.sum()),abs(X.sum()))<1e-11
    P=v*I[0]; Q=X[0]+2*P; QC=X[2]+v*I[2]
    assert abs(Q+QC-L.sum()-P)<1e-10
    assert -Q/2-QC+L.sum()>0 and P<Q/2 and Q>0
    return dict(gain=P/REF-1,p=P,watts=P*unit,margin=(P-REF)*unit,
                ref=REF*unit,heat=Q*unit,eff=P/Q,volts=v*unitV,amps=I[0]*unit/unitV,
                TA=T/ga,TB=T/gb,leak_a=L[0]*unit,leak_b=L[1]*unit,
                muA=(2*v-aa/ga)*1e6*unitV,muB=(2*v-bb/gb)*1e6*unitV,
                residual=max(abs(z.fun)),P0=unit)

def report():
    g=grid(24,70)
    fine=grid(44,90)
    def compare(**kw):
        a=solve(g,**kw);b=solve(fine,matrix=True,**kw)
        assert abs(a['gain']-b['gain'])<1e-9
        assert abs(a['eff']-b['eff'])<1e-9
        return b
    nominal=compare()
    print('Nominal SI except probe mu in micro-eV:',nominal)
    print('Ratio VoverI in ohm',nominal['volts']/nominal['amps'])
    print('T mK; G %.3f micro-eV; no phonons, fit, net aW, excess aW, efficiency, per-island cold leak aW' % GAMMA)
    for T in [.006,.008,.010,.012,.014,.016,.018,.020,.024]:
        ideal,b=compare(T=T,scale=0),compare(T=T)
        print(f"{T*1000:.0f} {100*ideal['gain']:+.4f}% {100*b['gain']:+.4f}% {1e18*b['watts']:.5f} {1e18*b['margin']:+.5f} {100*b['eff']:.5f}% {1e18*b['leak_a']:.6f} {1e18*b['leak_b']:.6f}")
    print('Width micro-eV, t10-90 micro-eV, gain for T=16 mK:')
    for width in [.2,.3,.4,.5,.6,1.,2.]:
        print(width,2*log(9)*width,100*compare(width=width)['gain'])
    print('Separately perturb each parameter, roots of power minus benchmark:')
    for par,a,b in [('width',.30,1.),('K',0.,1.),('scale',1.,4.),('floor',0.,.03),('T',.004,.012),('T',.015,.024)]:
        roots=[brentq(lambda y:solve(gg,**{par:y})['gain'],a,b) for gg in [g,fine]]
        assert abs(roots[0]-roots[1])<1e-9
        print(par,roots[1])
    print('Outgoing asymmetric gate centers at 16mK')
    for a,b in [(.5,1.1),(.75,.75),(1.1,.5)]: print(a,b,100*compare(a=a,b=b)['gain'])
    print('Independent corners for two center errors in micro-eV:')
    for du in [.1,.2,.3,.4]:
        offset=du*1e-6*e/(k*.016)
        gains=[solve(g,a=A+i*offset,b=B+j*offset)['gain']*100 for i,j in product([-1,1],repeat=2)]
        print(du,min(gains),max(gains))
    T=.016
    print('Voltage unit uV, power unit aW, conductance unit fW/K',k*T/e*1e6,k*k*T*T/h*1e18,k*k*T/h*1e15)
    print('EC/kB (mK) for 3.1fF',e*e/(2*3.1e-15*k)*1000)
    print('Capacitance fF if EC/kB=0.1 TC', e*e/(2*.1*T*k)*1e15)
    print('Critical temperature error in mK for zero other error',1000*T*(sqrt(1+nominal['gain'])-1))
    print('Excess current (pA)',nominal['margin']/nominal['volts']*1e12)
    print('Illustrative measurement uncertainties stress test')
    low=(nominal['amps']-.1e-12)*(nominal['volts']-10e-9)
    high=REF*(k*(T+.0001))**2/h
    print('Upper baseline (aW), lower test (aW), remaining margin (aW)',high*1e18,low*1e18,(low-high)*1e18)
    assert low>high
    print('Shared reservoir, fixed phonon coefficient: N, gain per mode, total aW')
    for N in [1,4,16,64]:
        out=compare(scale=1/N)
        print(N,out['gain']*100,out['watts']*N*1e18)
    print('All numerical consistency checks passed.')

if __name__=='__main__':report()
