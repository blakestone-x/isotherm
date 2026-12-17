"""Rigorous fixed-integer enclosures for the sparse measurement rule. Python stdlib only."""
from certify import S,D,sp,cosine_first,sig
from math import factorial
from pathlib import Path
from fractions import Fraction as F
if not __debug__:raise RuntimeError("assertions are required")
def lower():
    # A > log(4/rho) > 10.88431. Geometric bound on the exponential tail.
    t=F(1088431,100000)
    assert sum(t**n/factorial(n) for n in range(61))+t**61/factorial(61)/(1-t/62)<F(160000,3)
    return (t-1)*F(3,40000)

def verify(path,H=2000):
    rows=[tuple(map(int,v.split())) for v in Path(path).read_text().splitlines()]
    assert rows and S%H==0
    atom={(i,k):w for i,k,w in rows}
    assert len(atom)==len(rows)
    for i,k,w in rows:
        assert -120<=i<=120 and 0<=k<256 and atom[-i,255-k]==w
    assert all(sum(w for a,k,w in rows if a==i)==0 for i in range(-120,121))
    W=sum(abs(w) for i,k,w in rows)
    assert W<27*D
    print(Path(path).name,'terms',len(rows),'rows',len({i for i,k,w in rows}),'l1',F(W,D),flush=True)
    offsets=[]
    for i,k,w in rows:
        l,h=cosine_first(min(k,255-k))
        if k>=128:l,h=-h,-l
        p=sp(i*S//10+3*l)[2]
        r=sp(i*S//10+3*h)[3]
        assert 0<p<=r<S
        # sigmoid(t-y) = sigmoid(t) / [sigmoid(t) + (1-sigmoid(t))exp(y)]
        offsets.append((p*S*S,r*S*S,p*S,r*S,S-p,S-r,w))
    # enclose exp(1/H) by sigmoid ratio; propagate to y=k/H.
    _,_,l,h=sp(S//H)
    dl=S*l//(S-l);du=-(-S*h//(S-h))
    L=U=S;R=42*H
    area=0
    for k in range(R+1):
        u=v=0
        for lp,hp,p,r,b,c,w in offsets:
            low=lp//(p+b*U)
            high=-(-hp//(r+c*L))
            if w>0:u+=w*low;v+=w*high
            else:u+=w*high;v+=w*low
        # y*exp(y)/(1+exp(y))^2 decreases in exp(y)>=1 for fixed y.
        y=k*(S//H)
        ylo=y*U*S//(S+U)**2
        yhi=-(-y*L*S//(S+L)**2)
        upper=max(yhi*3*D-u,v-ylo*3*D)
        area+=upper*(1 if k in (0,R) else 2)
        L=L*dl//S;U=-(-U*du//S)
    # half the total L1 norm equals the positive-half integral by oddness.
    trap=F(area,2*H*3*D*S)
    curv=(4+F(W,6*D))/(16*H**2)
    assert sum(27**j//factorial(j) for j in range(90))>5*10**11
    assert sum(42**j//factorial(j) for j in range(120))>10**18
    tail=F(43,10**18)+F(2*W,3*D*10**12)
    noise=F(W,40000*D)
    tot=trap+curv+tail+noise
    show=lambda x:sig(-(-x.numerator*S//x.denominator)+S//10**12)
    print('trap, interpolation, tail, noise upper',*[show(v) for v in [trap,curv,tail,noise]])
    print('upper',show(tot),'continuum lower',sig(int(lower()*S)),'ratio upper',show(tot/lower()))
    return tot
if __name__=='__main__':
    a=verify(Path(__file__).with_name('sparse.txt'))
    assert a<F(741798,10**9) and a<lower()*F(100065,100000)
    assert a<F(192,100000)*F(39,100)
    print('Passed. Under 0.065 percent above the continuum optimum and over 61 percent below the two-projection lower bound.')
