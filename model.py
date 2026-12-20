from pathlib import Path

import numpy as np

ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789="
PAD = len(ALPHABET)
BANKS, SLOTS, HALF, LAG = 3, 9, 17, 5
with np.load(Path(__file__).with_name("rig.npz"), allow_pickle=False) as data:
    switches, wiring, centers, fits, warmup = (
        data[k].astype(np.int32) for k in ("switches", "wiring", "centers", "fits", "warmup")
    )


def windows(sheet):
    ids = np.array([PAD, PAD, *(ALPHABET.index(c) for c in sheet), PAD, PAD])
    return np.lib.stride_tricks.sliding_window_view(ids, 3)


def infer(triples, release):
    routes, watts = [], []
    for b in range(BANKS):
        state = switches[b, np.arange(3), triples].prod(axis=1, dtype=np.int32)
        x = state @ wiring[b]
        c = centers[release, b]
        expert = (20 * (x @ c.T) - (c * c).sum(1)).argmax(1)
        w = fits[release, b, expert]
        y = ((x * w[:, :-1]).sum(1) + w[:, -1] + 500) // 1000
        routes.append(expert)
        watts.append(y.clip(0, 255))
    return np.array(routes), np.array(watts)


WARM_ROUTES = [infer(warmup, v)[0] for v in range(2)]


def counters(route, rng):
    n = route.shape[1]
    result = []
    for line in route:
        slots = rng.permutation(SLOTS)
        shift = rng.integers(LAG)
        pair = np.column_stack((slots[line], rng.integers(SLOTS, size=n)))
        warm, live = np.split(np.sort(pair, axis=1), [len(warmup)])
        result.append(np.vstack([np.roll(a, shift, axis=0) for a in (warm, live)]))
    return np.array(result)


def rehearsal(sheet, seed):
    rng = np.random.default_rng(seed)
    power, panels = [], []
    for release, part in zip(rng.permutation(2), np.split(windows(sheet), 2), strict=True):
        trace, watts = infer(part, release)
        warm = WARM_ROUTES[release].copy()
        stale = rng.choice(len(warmup), len(warmup) // 6, replace=False)
        warm[:, stale] = rng.integers(SLOTS, size=(BANKS, len(stale)))
        panel = counters(np.hstack((warm, trace)), rng)
        power.extend(watts.T.tolist())
        panels.append(panel)
    return power, panels
