"""Calibrate the Monte-Carlo field (tau, sigma, n_new) to the observed race statistics."""
import sys, itertools
sys.path.insert(0, '/home/icdi/Documents/ORO/research')
import numpy as np, mc_top
TARGET = {'top_change_rate': 0.53, 'champ_M': 0.026, 'k1_mean': -0.026, 'persist': 0.0, 'top10_elim': 0.107, 'sd_raw': 0.033, 'cut_delta': -0.0128}
def stats(tau, sigma, n_new, runs=30, races=30):
    acc = {k: [] for k in TARGET}
    for s in range(runs):
        o = mc_top.simulate(n_races=races, tau=tau, sigma=sigma, n_new=n_new, seed=s, track=True)
        acc['top_change_rate'].append(o['top_changes'] / races)
        acc['champ_M'] += [np.mean(o['champ_M'])] if o['champ_M'] else []
        for L in o['log']:
            for k in ('k1_mean', 'persist', 'top10_elim', 'sd_raw', 'cut_delta'):
                if not np.isnan(L[k]): acc[k].append(L[k])
    return {k: float(np.mean(v)) for k, v in acc.items()}
if __name__ == '__main__':
    rows = []
    for tau, sigma, n_new in itertools.product((0.0, 0.005, 0.01, 0.015, 0.02), (0.022, 0.026, 0.03), (110, 125)):
        st = stats(tau, sigma, n_new, runs=12)
        err = sum(((st[k] - TARGET[k]) / sc) ** 2 for k, sc in (('top_change_rate', 0.1), ('champ_M', 0.01), ('k1_mean', 0.01), ('persist', 0.1), ('top10_elim', 0.05), ('sd_raw', 0.01), ('cut_delta', 0.005)))
        rows.append((err, tau, sigma, n_new, st))
    rows.sort(key=lambda r: r[0])
    for err, tau, sigma, n_new, st in rows[:8]:
        print(f"err {err:6.2f} tau {tau} sigma {sigma} n_new {n_new} | " + ' '.join(f"{k}={v:.3f}" for k, v in st.items()))
    print('target', TARGET)
