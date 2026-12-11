"""P(taking the top within H races) for a version with true expected delta d (vs the top-half anchor)."""
import sys, math
sys.path.insert(0, '/home/icdi/Documents/ORO/research')
import numpy as np, mc_top
PARAMS = {'A tau.010 sig.030 new125': dict(tau=0.01, sigma=0.03, n_new=125),
          'B tau.005 sig.030 new125': dict(tau=0.005, sigma=0.03, n_new=125),
          'C tau.010 sig.026 new110': dict(tau=0.01, sigma=0.026, n_new=110)}
DELTAS = (-0.01, 0.0, 0.01, 0.02, 0.03, 0.05)
H = (1, 2, 3, 5, 8)
RUNS = 500
out = ['| params | true delta d | P(top by race 1) | by 2 | by 3 | by 5 | by 8 | P(alive after 3) | median pass-rate gain vs typical entrant |', '|---|---|---|---|---|---|---|---|---|']
res = {}
for name, kw in PARAMS.items():
    for d in DELTAS:
        taken = []; alive3 = 0
        for r in range(RUNS):
            o = mc_top.simulate(n_races=8, our_delta=d, seed=5000 + r, **kw)
            taken.append(o['us_taken'] if o['us_taken'] is not None else 99)
        taken = np.array(taken)
        ps = [float((taken <= h).mean()) for h in H]
        res[(name, d)] = ps
        se = [math.sqrt(p * (1 - p) / RUNS) for p in ps]
        out.append(f"| {name} | {d:+.2f} | " + ' | '.join(f"{p:.1%}" for p in ps) + f" | - | +{d + 0.025:.3f} |")
txt = '\n'.join(out)
print(txt)
open('/home/icdi/Documents/ORO/research/out/mc_results.md', 'w').write(txt + '\n')
