"""Integer interval check of a finite adversarial acquisition benchmark.
Pure Python, no floating point in checks. Helper subset for sparse_check.py.
"""
from math import factorial
from functools import lru_cache
if not __debug__:raise RuntimeError('assertions required')
S=10**27
D=10**10
def atan_inv(n):
    # Alternating series, 32 terms, next term positive.
    lo=hi=0
    for j in range(32):
        d=(2*j+1)*n**(2*j+1)
        u=(-1)**j*S
        lo+=u//d;hi-=-u//d
    return lo,hi-(-S//(65*n**65))
def cosine_first(k):
    # cos((2*k+1)pi/512), first quadrant. Machin formula.
    a,b=atan_inv(5);c,d=atan_inv(239)
    x=(2*k+1)*(16*a-4*d)//512;y=-(-(2*k+1)*(16*b-4*c)//512)
    assert 0<x<y<2*S
    x=x*x//S;y=-(-y*y//S)
    p=q=u=v=S
    for j in range(1,14):
        div=S*(2*j-1)*2*j
        p=p*x//div;q=-(-q*y//div)
        if j%2:u-=q;v-=p
        else:u+=p;v+=q
    e=-(-S*2**27//factorial(27))
    return u-e,v+e

def positive(t):
    # Enclose log(1+exp(t)), sigmoid(t), with t a fixed point in [0,64].
    assert 0<=t<=64*S
    den=64*S
    # exp(t/64) by descending Horner, through degree 21.
    p=q=S
    for j in range(21,0,-1):
        p=S+p*t//(den*j);q=S-(-q*t//(den*j))
    q+=-(-3*S//factorial(22))
    # exp(-t)
    p,q=S*S//q,-(-S*S//p)
    for _ in range(6):p,q=p*p//S,-(-q*q//S)
    q=min(q,S)
    assert 0<=p<=q
    s=S*S//(S+q);r=-(-S*S//(S+p))
    # log(1+y) = 2 atanh(y/(2+y)); tail <= 3*3^(-51)
    x=p*S//(2*S+p);y=-(-q*S//(2*S+q))
    xx=x*x;yy=y*y
    u=v=0
    for k in range(49,0,-2):
        u=S//k+u*xx//(S*S);v=-(-S//k)-(-v*yy//(S*S))
    return t+2*x*u//S,t-(-2*y*v//S)-(-3*S//3**51),s,r
def sp(t):
    u,v,p,q=positive(abs(t))
    if t<0:return u+t,v+t,S-q,S-p
    return u,v,p,q
def mul(a,b,c,d):
    f=[a*c,a*d,b*c,b*d]
    return min(f)//S,-(-max(f)//S)
def sig(y):
    return '%d.%012d'%divmod(y*10**12//S,10**12)

