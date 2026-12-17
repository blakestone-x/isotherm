"""Independent forward simulator. All figures are synthetic."""
from harmonic import check,project,Q,Conflict
from pathlib import Path
import numpy as np
def generate(a=.8,N=2401,phases=512,mode='nominal',seed=100):
    rng=np.random.default_rng(seed)
    x=np.linspace(-2.4,2.4,N)
    angles=2*np.pi*np.arange(phases)/phases
    drive=a*(1+.05*x if mode=='varying' else np.ones_like(x))
    v=x[:,None]+drive[:,None]*np.cos(angles)
    if mode=='flat':I=v
    else:I=.18*np.logaddexp(0,(v+.41)/.18)-.65*.24*np.logaddexp(0,(v-.67)/.24)
    H=I@(2*np.cos(angles[:,None]*np.arange(1,5))/phases)
    out=H*np.array([1.23,.86,1.07,.75])+np.array([.03,-.012,.004,.015])
    out+=rng.uniform(-1.9e-6,1.9e-6,size=out.shape)
    return np.column_stack([x,out])

def save(path,data):
    np.savetxt(path,data,delimiter=',',comments='',fmt='%.12f',header='x,H1,H2,H3,H4')
if __name__=='__main__':
    from tempfile import TemporaryDirectory
    assert project([(1,1,4),(-1,-1,-2),(0,1,1)])==(Q(1),Q(4))
    for name in ['nominal','varying','flat']:
        f=name+'.csv'
        u=generate(mode=name)
        assert np.max(abs(u-generate(mode=name,phases=1024)))<1e-11
        save(f,u)
        ans=check(f,'0.000002','4')
        print(name,ans)
        if name=='nominal':
            assert Q(ans['peak'][0])<=Q('.8')<=Q(ans['peak'][1])
            assert Q(ans['gain_H2_over_H3'][0])<=Q(86,107)<=Q(ans['gain_H2_over_H3'][1])
            assert Q(ans['gain_H2_over_H1'][0])<=Q(86,123)<=Q(ans['gain_H2_over_H1'][1])
            for e in ['0.00002','0.0002','0.002']:
                print('error assumed',e,check(f,e,'4'))
        else:assert ans['status']==('insufficient_information' if name=='flat' else 'inconsistent_with_assumptions')
    with TemporaryDirectory() as td:
        path=Path(td)/'test.csv'
        for j in range(12):
            peak=Q(50+5*j,100)
            save(path,generate(a=float(peak),seed=j+101))
            ans=check(path,'0.000002','4')
            assert Q(ans['peak'][0])<=peak<=Q(ans['peak'][1])
            assert Q(ans['gain_H2_over_H3'][0])<=Q(86,107)<=Q(ans['gain_H2_over_H3'][1])
            assert Q(ans['gain_H2_over_H1'][0])<=Q(86,123)<=Q(ans['gain_H2_over_H1'][1])
    print('All 12 extra amplitude cases passed.')
