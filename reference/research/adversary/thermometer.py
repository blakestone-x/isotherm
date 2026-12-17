"""Two-temperature shape-independent diagnostic. Energies in micro-eV and
omega in radians per micro-eV. Input sweeps can have different sample grids.
NumPy only. All interval endpoints are ordinary floating point estimates.
Read docs/RESEARCH.md before interpreting output. Never infer pass/fail
for a physical engine solely from this function.
"""
import argparse,json
import numpy as np
from math import acosh,pi,sqrt
K=1.380649e-23/1.602176634e-19*1e3 # microelectronvolts per mK

def measured(E,G,omega,eta,tail,curvature):
    """Bound Fourier amplitudes from a linearly interpolated scan.
    eta = absolute sample error; tail = missing derivative total variation;
    curvature = independent upper bound on |true G''|, in scan units per ueV^2.
    No stochastic averaging. All three budgets are external assumptions.
    """
    E,G=np.asarray(E,float),np.asarray(G,float)
    if not(omega>0 and min(eta,tail,curvature)>=0 and
           np.isfinite([omega,eta,tail,curvature]).all()):
        raise ValueError('Invalid frequency or error budget')
    if not(E.ndim==1 and G.shape==E.shape and len(E)>2 and np.isfinite(E).all()
           and np.isfinite(G).all() and np.all(np.diff(E)>0)):
        raise ValueError('Use increasing finite energies and finite conductance')
    n=omega*np.arange(1.,5.)
    dx=np.diff(E)
    mid=E[:-1]-E[0]+dx/2
    # Exact derivative transform of continuous piecewise linear interpolant
    Z=(np.exp(-1j*n[:,None]*mid)*np.sinc(n[:,None]*dx/(2*pi)))@np.diff(G)
    # Integrated interpolation error <= curvature * sum(dx^3) / 12
    delta=2*eta+n*((E[-1]-E[0])*eta+curvature*np.sum(dx**3)/12)+tail
    return np.abs(Z),delta

def uniform(E,G,omega,eta,tail,min_mK,tv):
    """Uniform-grid version with an explicit spectral alias bound.
    min_mK must be an independent positive lower bound on both scan temperatures.
    tv bounds total variation of each unbroadened scan, including gain.
    """
    E,G=np.asarray(E,float),np.asarray(G,float)
    if not(E.ndim==1 and G.shape==E.shape and len(E)>2 and np.isfinite(E).all()
           and np.isfinite(G).all() and np.all(np.diff(E)>0)):
        raise ValueError('Use increasing finite energies and finite conductance')
    if not(omega>0 and min(eta,tail)>=0 and min(min_mK,tv)>0 and
           np.isfinite([omega,eta,tail,min_mK,tv]).all()):
        raise ValueError('Use finite frequency and positive independent calibration bounds')
    n=len(E)-1
    h=(E[-1]-E[0])/n
    jitter=np.max(np.abs(E-np.linspace(E[0],E[-1],n+1)))
    if jitter>1.e-7*h:raise ValueError('Use a uniform grid or switch to the curvature bound')
    nu=omega*np.arange(1.,5.)
    if 4*omega*h>=pi:raise ValueError('Fourth harmonic too close to Nyquist')
    s=K*min_mK
    eta+=jitter*tv/(4*s)
    sinc=np.sinc(nu*h/(2*pi))
    Z=(np.exp(-1j*nu[:,None]*h*(np.arange(n)+.5))@np.diff(G))/sinc
    c=2*pi*pi*s/h
    a=c-pi*s*nu
    r=np.exp(-c)
    alias=4*tv*np.exp(-a)/(-np.expm1(-2*a))*(a/(1-r)+c*r/(1-r)**2)
    err=(alias+tail+eta*(2+2*(n-1)*np.sin(nu*h/2)))/sinc
    return abs(Z),err

def _recover(r,w):
    x,y,z=r[:3]
    D=y*y-x*z
    if not (x>y>z>0 and D>0):
        raise ValueError('Incompatible amplitudes or contrast too small')
    Y=x*(x-z)/(4*D)
    X=(y/x)**2*Y
    if not (1<=X<Y and np.isfinite([X,Y]).all()):
        raise ValueError('Outside model or insufficient resolution')
    return np.array([acosh(sqrt(X)),acosh(sqrt(Y))])/(pi*w*K), X, Y

def infer(cold,hot,w):
    """Each argument (magnitudes,absolute errors) includes four frequencies.
    The order of the two scans must be known or independently verified.
    """
    C,dC=map(lambda v:np.asarray(v,float),cold)
    H,dH=map(lambda v:np.asarray(v,float),hot)
    if not all(v.shape==(4,) and np.isfinite(v).all() for v in [C,H,dC,dH]) or not(np.isfinite(w) and w>0 and min(*dC,*dH)>=0):
        raise ValueError('Invalid amplitudes or frequency')
    if np.any(C<=dC) or np.any(H<=dH):
        return {'status':'UNRESOLVED','reason':'A harmonic reaches the error floor'}
    r=H/C
    lo=(H-dH)/(C+dC)
    hi=(H+dH)/(C-dC)
    if not (lo[0]>hi[1] and lo[1]>hi[2] and lo[1]**2>hi[0]*hi[2]):
        return {'status':'UNRESOLVED','reason':'The ratio box crosses a singular or reversed branch'}
    try:
        est,X,Y=_recover(r,w)
        lower,X0,Y0=_recover([lo[0],hi[1],lo[2]],w)
        upper,X1,Y1=_recover([hi[0],lo[1],hi[2]],w)
    except ValueError as ex:
        return {'status':'UNRESOLVED','reason':str(ex)}
    predicted=np.array([(2*X0-1)/(2*Y0-1),(2*X1-1)/(2*Y1-1)])
    observed=np.array([lo[3]/hi[1],hi[3]/lo[1]])
    incompatible=predicted[0]>observed[1] or predicted[1]<observed[0]
    return {'status':'MODEL_CONFLICT' if incompatible else 'CONDITIONAL_ONLY',
            'estimate_mK':est.tolist(),'low_mK':lower.tolist(),'high_mK':upper.tolist(),
            'predicted_4_over_2':predicted.tolist(),'observed_4_over_2':observed.tolist(),
            'relative_holdout_residual':float((r[3]/r[1])*(2*Y-1)/(2*X-1)-1)}

def read(path):
    a=np.genfromtxt(path,delimiter=',',names=True)
    if a.dtype.names!=('energy_uev','conductance'):
        raise ValueError('Expected CSV header energy_uev,conductance')
    return a['energy_uev'],a['conductance']

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('cold')
    p.add_argument('hot')
    p.add_argument('--omega',type=float,required=True)
    p.add_argument('--eta',type=float,required=True)
    p.add_argument('--tail',type=float,required=True)
    p.add_argument('--curvature',type=float)
    p.add_argument('--min-mK',type=float)
    p.add_argument('--tv',type=float)
    args=p.parse_args()
    if args.curvature is not None and args.min_mK is None and args.tv is None:
        a=[measured(*read(path),args.omega,args.eta,args.tail,args.curvature) for path in (args.cold,args.hot)]
    elif args.curvature is None and args.min_mK is not None and args.tv is not None:
        a=[uniform(*read(path),args.omega,args.eta,args.tail,args.min_mK,args.tv) for path in (args.cold,args.hot)]
    else:p.error('Give either --curvature, or both --min-mK and --tv')
    print(json.dumps(infer(*a,args.omega),indent=2,allow_nan=False))
