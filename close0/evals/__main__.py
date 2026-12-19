import argparse

from .faults import run

p = argparse.ArgumentParser()
p.add_argument("data", nargs="?", default="data/lenskart")
p.add_argument("--blind", action="store_true")
p.add_argument("--seed", type=int)
p.add_argument("--month")
a = p.parse_args()
run(a.data, a.seed if a.seed is not None else (7907 if a.blind else 41), a.blind, a.month)
