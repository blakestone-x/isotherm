"""Conservative power screen for a specified two-island router, using Python 3.
Input: JSON object per example.json. Read paper for conditioning assumptions.
External chemical potentials are 0 and V, temperatures 2 and 1 in units k_B=T_C=h=1.
The bins can cover a subset of the real axis. Missing regions are unconstrained [0,1].
Ranges should already include simultaneous calibration, resolution and drift errors.
This uses ordinary floating-point arithmetic, not directed rounding.
"""
import math
import json
import sys

REF = 0.316346711370206

def primitive(x, mu, temp):
    # Integral from x to +infinity of f(E;mu,temp) dE.
    z = (mu - x) / temp
    return max(mu - x, 0.0) + temp * math.log1p(math.exp(-abs(z)))

def difference_tail(x, m1, b1, m2, b2):
    if x == -math.inf:
        return m1 - m2
    if x == math.inf:
        return 0.0
    return primitive(x, m1, b1) - primitive(x, m2, b2)

def interval(pair):
    x, y = pair
    if not (math.isfinite(x) and math.isfinite(y) and x <= y):
        raise ValueError('Expected finite ordered endpoints')
    return x, y

def complete(bins):
    end = -math.inf
    for left, right, low, high in bins:
        interval((left, right))
        if not (end <= left < right and 0 <= low <= high <= 1):
            raise ValueError('Overlapping bins or invalid endpoints / probabilities')
        if left > end:
            yield (end, left, 0., 1.)
        yield (left, right, low, high)
        end = right
    yield (end, math.inf, 0., 1.)

def correction(bins, m, b, m0, b0, sign, upper):
    # Bound integral (1-t)*sign*(F_island-F_lead).
    # F increases with m, and increases with b above m, decreases below m.
    largest = (sign > 0) == upper
    m = interval(m)[int(largest)]
    b = interval(b)
    if b[0] <= 0:
        raise ValueError('Require strictly positive temperatures')
    terms = []
    for left, right, lo, hi in complete(bins):
        for below, l, r in [(True, left, min(right,m)), (False,max(left,m),right)]:
            if l >= r:
                continue
            temp = b[int(largest != below)]
            # Fermi functions can cross at most once on this subinterval.
            xs = [l, r]
            if temp != b0:
                cross = (m * b0 - m0 * temp) / (b0 - temp)
                if l < cross < r:
                    xs.insert(1, cross)
            for a, c in zip(xs[:-1], xs[1:]):
                u = sign * (difference_tail(a,m,temp,m0,b0)-difference_tail(c,m,temp,m0,b0))
                weight = 1.-lo if ((u > 0) == upper) else 1.-hi
                terms.append(weight * u)
    return math.fsum(terms)

def bounds(case):
    v = case['V']
    if not (v > 0 and math.isfinite(v)):
        raise ValueError('Require 0 < V < infinity')
    ph, pc = [], []
    for upper in (False, True):
        ph.append(v*(-v + correction(case['t'],case['B']['mu'],case['B']['T'],v,1.,-1,upper)))
        pc.append(v*(-v + correction(case['r'],case['A']['mu'],case['A']['T'],0.,2.,1,upper)))
    lower, upper = max(ph[0],pc[0]), min(ph[1],pc[1])
    if lower > upper:
        verdict = 'inconsistent ports or insufficient error allowance'
    elif lower > REF:
        verdict = 'conditional lower bound above elastic reference'
    elif upper < REF:
        verdict = 'conditional upper bound below elastic reference'
    else:
        verdict = 'unresolved'
    return {'power_from_H':ph, 'power_from_C':pc, 'compatible': lower <= upper,
            'power_intersection': [lower, upper] if lower <= upper else None,
            'gain_percent': [100*(p/REF-1) for p in (lower,upper)] if lower<=upper else None,
            'screen':verdict}

if __name__ == '__main__':
    with open(sys.argv[1] if len(sys.argv)>1 else 'example.json', encoding='utf-8') as data:
        print(json.dumps(bounds(json.load(data)), indent=2))
