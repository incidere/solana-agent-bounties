"""run_bench.py — end-to-end benchmark + N×N swap matrix + FAR/FRR. One command.

    python3 run_bench.py
"""
from __future__ import annotations

import kinematics_auth as ka
import synth_traces as st


def main():
    bench = st.build_benchmark(seed=1, profiles=4)
    pids = sorted(bench)

    # Calibrate a fixed threshold on enrolled-normal ONLY (no leakage), then freeze.
    all_normal = [s for pid in pids for s in bench[pid]["enrolled_normal"]]
    thr = ka.calibrate(all_normal)
    print(f"calibrated threshold (fixed pre-test): {thr:.4f}")

    # Enroll each profile from its enrolled_normal sessions.
    profiles = {pid: ka.enroll(bench[pid]["enrolled_normal"]) for pid in pids}

    # --- FAR / FRR on own-profile (genuine) and stranger (impostor) ---
    tp = fn = fp = tn = 0
    for pid in pids:
        mu, sd = profiles[pid]
        for s in bench[pid]["enrolled_normal"] + bench[pid]["enrolled_fatigued"]:
            ok, _ = ka.verify(s, mu, sd, thr)
            tp += ok
            fn += (not ok)
        for s in bench[pid]["stranger"]:
            ok, _ = ka.verify(s, mu, sd, thr)
            fp += ok
            tn += (not ok)
    far = fp / max(1, fp + tn)
    frr = fn / max(1, fn + tp)
    print(f"genuine accept {tp}, genuine reject {fn}; impostor accept {fp}, impostor reject {tn}")
    print(f"FAR (impostor falsely accepted) = {far*100:.2f}%")
    print(f"FRR (genuine falsely rejected)  = {frr*100:.2f}%")

    # --- N×N cross-profile swap matrix: A's sessions must NOT unlock B (A!=B) ---
    # cell[a][b] = accept rate of profile a's sessions against profile b's model
    print("\nN x N cross-profile accept matrix (rows=session profile, cols=model profile):")
    header = "      " + " ".join(f"  P{b}" for b in pids)
    print(header)
    leaks = 0
    for a in pids:
        row = []
        for b in pids:
            mu, sd = profiles[b]
            sess = bench[a]["enrolled_normal"]
            acc = sum(1 for s in sess if ka.verify(s, mu, sd, thr)[0])
            rate = acc / len(sess)
            row.append(rate)
            if a != b and acc > 0:
                leaks += 1
        print(f"  P{a}: " + " ".join(f"{r:4.2f}" for r in row))
    print(f"cross-profile leaks (off-diagonal cells with >=1 accept): {leaks}")

    # --- habit mimic: harder impostor ---
    mimic_fp = mimic_n = 0
    for pid in pids:
        mu, sd = profiles[pid]
        for s in bench[pid]["habit_mimic"]:
            ok, _ = ka.verify(s, mu, sd, thr)
            mimic_fp += ok
            mimic_n += 1
    print(f"habit-mimic accept rate: {mimic_fp}/{mimic_n} = {mimic_fp/max(1,mimic_n)*100:.2f}%")

    print("\nstyles covered:", sorted({bench[p]['style'] for p in pids}))


if __name__ == "__main__":
    main()
