"""Quantify peak contact under-sampling for all phases of a regular sensor clock."""
import argparse
import csv
import hashlib
from pathlib import Path
import numpy as np


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("out",type=Path)
    args=parser.parse_args()
    fields=("trace","sha256","samples","frequency_Hz","phase_10ms","reference_peak_N","sampled_peak_N","fraction_of_peak")
    with args.out.open("w",newline="") as output:
        writer=csv.DictWriter(output,fieldnames=fields);writer.writeheader()
        for source in sorted(args.source.glob("*/sensors.npz")):
            with np.load(source,allow_pickle=False) as rec:
                t=rec["tactile_t_s"]
                forces=rec["taxels_xyz_N"]
            assert np.allclose(np.diff(t),.01,rtol=0,atol=1e-6) and forces.shape==(len(t),2,77,3)
            # Sum each pad's normal load; average the two pads at the same instant.
            normal=forces[:,:,:,2].sum(axis=2).mean(axis=1)
            peak=float(np.max(normal))
            digest=hashlib.sha256(source.read_bytes()).hexdigest()
            for rate in (4,10,20,50,100):
                stride=100//rate
                for phase in range(stride):
                    sampled=float(normal[phase::stride].max())
                    writer.writerow(dict(trace=source.parent.name,sha256=digest,samples=len(t),
                        frequency_Hz=rate,phase_10ms=phase,reference_peak_N=peak,
                        sampled_peak_N=sampled,fraction_of_peak=sampled/peak if peak>0 else None))


if __name__=="__main__":
    main()
