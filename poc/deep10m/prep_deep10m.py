#!/usr/bin/env python3
"""Download and prepare DEEP-10M exactly as big-ann-benchmarks does (Deep1BDataset, nb_M=10).

- base: first 10M vectors of base.1B.fbin (partial HTTP range download, header rewritten to n=10M)
- queries: query.public.10K.fbin
- ground truth: GT_10M/deep-10M (k=100), rewritten to k=10 because Plasmod's benchmark tool
  (src/cmd/benchmark loadGroundtruth) ignores the stored k and reads ids contiguously.
- gt_500k_k10.ibin: exact top-10 over the first 500k base vectors (for the HTTP-mode run, which only works up to 500k).
- Verifies the official ground truth against brute force on a sample of queries.
"""
import os, struct, sys, time
from urllib.request import Request, urlopen
import numpy as np

BASE_URL = "https://storage.yandexcloud.net/yandex-research/ann-datasets/DEEP/base.1B.fbin"
QUERY_URL = "https://storage.yandexcloud.net/yandex-research/ann-datasets/DEEP/query.public.10K.fbin"
GT_URL = "https://dl.fbaipublicfiles.com/billion-scale-ann-benchmarks/GT_10M/deep-10M"
NB, D = 10_000_000, 96

out = sys.argv[1] if len(sys.argv) > 1 else "/work/data/deep"
os.makedirs(out, exist_ok=True)
base_fn = os.path.join(out, "base.10M.fbin")
q_fn = os.path.join(out, "query.public.10K.fbin")
gt_raw = os.path.join(out, "deep-10M.gt100")
gt10 = os.path.join(out, "gt_10M_k10.ibin")
gt500k = os.path.join(out, "gt_500k_k10.ibin")


def download(url, fn, max_size=None):
    have = os.path.getsize(fn) if os.path.exists(fn) else 0
    if max_size and have >= max_size:
        return
    hdr = {}
    end = (max_size - 1) if max_size else ""
    if have or max_size:
        hdr["Range"] = f"bytes={have}-{end}"
    print(f"download {url} -> {fn} (resume at {have:,} bytes)", flush=True)
    t0, done, last = time.time(), have, 0
    with urlopen(Request(url, headers=hdr), timeout=120) as r, open(fn, "ab") as f:
        while True:
            chunk = r.read(8 << 20)
            if not chunk:
                break
            if max_size and done + len(chunk) > max_size:
                chunk = chunk[: max_size - done]
            f.write(chunk)
            done += len(chunk)
            if time.time() - last > 15:
                rate = (done - have) / max(1e-9, time.time() - t0) / 1e6
                print(f"  {done/1e9:.2f} GB  {rate:.1f} MB/s", flush=True)
                last = time.time()
            if max_size and done >= max_size:
                break


size = 8 + NB * D * 4
download(BASE_URL, base_fn, max_size=size)
with open(base_fn, "r+b") as f:
    f.write(struct.pack("<II", NB, D))
assert os.path.getsize(base_fn) == size, "base download incomplete"
download(QUERY_URL, q_fn)
download(GT_URL, gt_raw)

nq, k = struct.unpack("<II", open(gt_raw, "rb").read(8))
ids = np.fromfile(gt_raw, dtype=np.uint32, offset=8, count=nq * k).reshape(nq, k)
with open(gt10, "wb") as f:
    f.write(struct.pack("<II", nq, 10))
    ids[:, :10].astype(np.uint32).tofile(f)
print(f"ground truth: nq={nq} k={k} -> {gt10} (k=10)", flush=True)

base = np.memmap(base_fn, dtype=np.float32, mode="r", offset=8, shape=(NB, D))
q = np.fromfile(q_fn, dtype=np.float32, offset=8).reshape(-1, D)


def exact_topk(qs, n_base, k=10, chunk=500_000):
    best_d = np.full((len(qs), k), np.inf, dtype=np.float32)
    best_i = np.zeros((len(qs), k), dtype=np.int64)
    qn = (qs ** 2).sum(1, keepdims=True)
    for s in range(0, n_base, chunk):
        b = np.asarray(base[s:s + chunk])
        d = qn - 2 * qs @ b.T + (b ** 2).sum(1)[None, :]
        part = np.argpartition(d, k, axis=1)[:, :k]
        cd = np.take_along_axis(d, part, 1)
        alld = np.concatenate([best_d, cd], 1)
        alli = np.concatenate([best_i, part + s], 1)
        o = np.argsort(alld, 1)[:, :k]
        best_d, best_i = np.take_along_axis(alld, o, 1), np.take_along_axis(alli, o, 1)
    return best_i


if not os.path.exists(gt500k):
    t0 = time.time()
    g = exact_topk(q[:1000], 500_000)
    with open(gt500k, "wb") as f:
        f.write(struct.pack("<II", 1000, 10))
        g.astype(np.uint32).tofile(f)
    print(f"exact 500k ground truth for 1000 queries in {time.time()-t0:.0f}s -> {gt500k}", flush=True)

t0 = time.time()
sample = exact_topk(q[:20], NB)
match = np.mean([len(set(sample[i]) & set(ids[i, :10])) / 10 for i in range(20)])
print(f"official GT check vs brute force on 20 queries: overlap@10 = {match:.3f} ({time.time()-t0:.0f}s)", flush=True)
norms = np.linalg.norm(np.asarray(base[:10000]), axis=1)
print(f"base norms (first 10k): min={norms.min():.4f} max={norms.max():.4f}", flush=True)
print("PREP OK", flush=True)
