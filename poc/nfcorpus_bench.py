#!/usr/bin/env python3
"""
NFCorpus retrieval benchmark for Plasmod, modelled on Table 1 of
"Plasmod: An Agent-Native Database for Event-Derived Memory, State, and Evidence" (arXiv:2612.07772).

Steps
  1. Download BEIR NFCorpus (3,633 docs, 3,237 queries, qrels) unless already present in --data.
  2. Embed docs and queries (fastembed, default BAAI/bge-small-en-v1.5, 384-d, L2-normalised) and cache to .npy.
     The paper does not name its embedding model, so absolute numbers will differ.
  3. Exact top-10 by brute force (inner product on normalised vectors) = ground truth for Recall@10.
  4. For each index (HNSW, IVF_FLAT, IVF_PQ, IVF_SQ8):
       - POST /v1/ingest/vectors       -> build time (ms)
       - POST /v1/query/batch, 500/row -> batch time, batch QPS
       - POST /v1/query/batch, 1 row   -> serial QPS, latency mean/p50/p95/p99
       - Recall@10 vs exact; also BEIR nDCG@10 on the test split (bonus, not in the paper)
  Memory per index is not measured here (paper column "Memory (MB)"); read it from `docker stats`.

Requires a Plasmod build with the native retrieval library (C++ Knowhere; official Dockerfile / docker compose --build).
The pure-Go `plasmod:lite` image does not provide /v1/ingest/vectors ANN segments.

Usage (inside a python:3.12-slim container sharing the server's network):
  pip install numpy fastembed
  python nfcorpus_bench.py --url http://127.0.0.1:19530 --data /work/data --out /work/results_nfcorpus.json
"""
from __future__ import annotations

import argparse
import io
import json
import math
import os
import statistics
import sys
import time
import zipfile
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import numpy as np

BEIR_URL = "https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/nfcorpus.zip"


# ------------------------------------------------------------------ http
def post(url, body, timeout=600):
    data = json.dumps(body).encode()
    r = Request(url, data=data, method="POST", headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    try:
        with urlopen(r, timeout=timeout) as resp:
            raw = resp.read()
            dt = (time.perf_counter() - t0) * 1000
            return resp.status, json.loads(raw or b"null"), dt
    except HTTPError as e:
        return e.code, e.read().decode(errors="replace")[:500], (time.perf_counter() - t0) * 1000
    except (URLError, TimeoutError, OSError) as e:
        return 0, str(e), (time.perf_counter() - t0) * 1000


def pct(xs, p):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (k - lo), 4)


# ------------------------------------------------------------------ binary RPC (src/internal/transport/framing.go)
import struct


def post_bin(url, payload, timeout=600):
    r = Request(url, data=payload, method="POST", headers={"Content-Type": "application/octet-stream"})
    t0 = time.perf_counter()
    try:
        with urlopen(r, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, raw, (time.perf_counter() - t0) * 1000
    except HTTPError as e:
        return e.code, e.read()[:500], (time.perf_counter() - t0) * 1000
    except (URLError, TimeoutError, OSError) as e:
        return 0, str(e).encode(), (time.perf_counter() - t0) * 1000


def enc_ingest_v3(seg, vecs, ids, index_type, nlist=0, nprobe=0, m=0, nbits=0, sq_type=""):
    """PLIB v3: [magic][ver=3][seg_len u16][seg][n u32][dim u32][n*dim f32][ids: len u16 + bytes]
    [index_type_len u32][index_type][nlist i32][nprobe i32][m i32][nbits i32][sq_len u32][sq]"""
    n, dim = vecs.shape
    sb, it, sq = seg.encode(), index_type.encode(), sq_type.encode()
    parts = [b"PLIB", bytes([3]), struct.pack("<H", len(sb)), sb, struct.pack("<II", n, dim),
             np.ascontiguousarray(vecs, dtype="<f4").tobytes()]
    for x in ids:
        xb = x.encode()
        parts += [struct.pack("<H", len(xb)), xb]
    parts += [struct.pack("<I", len(it)), it, struct.pack("<iiii", nlist, nprobe, m, nbits),
              struct.pack("<I", len(sq)), sq]
    return b"".join(parts)


def enc_query_batch(seg, qs, topk):
    """PLQB v1: [magic][ver=1][seg_len u16][seg][topk u32][nq u32][dim u32][nq*dim f32]"""
    nq, dim = qs.shape
    sb = seg.encode()
    return b"".join([b"PLQB", bytes([1]), struct.pack("<H", len(sb)), sb, struct.pack("<III", topk, nq, dim),
                     np.ascontiguousarray(qs, dtype="<f4").tobytes()])


def dec_batch_resp(raw):
    """[nq u32][topk u32][nq*topk i64 row indices][nq*topk f32 distances]"""
    nq, k = struct.unpack_from("<II", raw, 0)
    ids = np.frombuffer(raw, dtype="<i8", count=nq * k, offset=8).reshape(nq, k)
    return ids


# ------------------------------------------------------------------ data
def load_nfcorpus(data_dir):
    root = os.path.join(data_dir, "nfcorpus")
    if not os.path.exists(os.path.join(root, "corpus.jsonl")):
        os.makedirs(data_dir, exist_ok=True)
        print(f"downloading {BEIR_URL}", flush=True)
        with urlopen(BEIR_URL, timeout=600) as resp:
            zipfile.ZipFile(io.BytesIO(resp.read())).extractall(data_dir)
    docs, queries, qrels = [], [], {}
    with open(os.path.join(root, "corpus.jsonl"), encoding="utf-8") as f:
        for line in f:
            d = json.loads(line)
            docs.append((d["_id"], (d.get("title", "") + " " + d.get("text", "")).strip()))
    with open(os.path.join(root, "queries.jsonl"), encoding="utf-8") as f:
        for line in f:
            q = json.loads(line)
            queries.append((q["_id"], q["text"]))
    test_path = os.path.join(root, "qrels", "test.tsv")
    with open(test_path, encoding="utf-8") as f:
        next(f)
        for line in f:
            qid, did, score = line.rstrip("\n").split("\t")
            qrels.setdefault(qid, {})[did] = int(score)
    return docs, queries, qrels


def embed(texts, model_name, cache, batch=64):
    if os.path.exists(cache):
        return np.load(cache)
    from fastembed import TextEmbedding
    model = TextEmbedding(model_name=model_name)
    t0 = time.time()
    vecs = np.array(list(model.embed(texts, batch_size=batch)), dtype=np.float32)
    vecs /= np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-12
    np.save(cache, vecs)
    print(f"  embedded {len(texts)} texts in {time.time() - t0:.1f}s -> {cache}", flush=True)
    return vecs


def ndcg10(ranked, rel):
    dcg = sum((2 ** rel.get(d, 0) - 1) / math.log2(i + 2) for i, d in enumerate(ranked[:10]))
    ideal = sorted(rel.values(), reverse=True)[:10]
    idcg = sum((2 ** r - 1) / math.log2(i + 2) for i, r in enumerate(ideal))
    return dcg / idcg if idcg > 0 else 0.0


# ------------------------------------------------------------------ bench
# Default: send no tuning parameters, so the server uses the repo's own defaults
# (cpp/retrieval/segment_index.cpp): HNSW M=16 efConstruction=256 efSearch=96;
# IVF nlist=128 nprobe=32; IVF_PQ m = largest divisor of dim <= 24; metric = IP.
INDEX_PARAMS = {"HNSW": {}, "IVF_FLAT": {}, "IVF_PQ": {}, "IVF_SQ8": {}}
CUSTOM_PARAMS = {
    "HNSW": {},
    "IVF_FLAT": {"ivf_nlist": 64, "ivf_nprobe": 16},
    "IVF_PQ": {"ivf_nlist": 64, "ivf_nprobe": 16, "ivf_m": 48, "ivf_nbits": 8},
    "IVF_SQ8": {"ivf_nlist": 64, "ivf_nprobe": 16, "ivf_sq_type": "INT8"},
}


def rows_ids(resp):
    out = {}
    for row in (resp or {}).get("rows") or []:
        out[row["row_index"]] = row.get("object_ids") or []
    return out


def bench_index(url, itype, doc_ids, dvec, qvec, gt, qids, qrels, batch_size, serial_n, top_k):
    seg = f"nfcorpus_{itype.lower()}_{int(time.time())}"
    body = {"segment_id": seg, "object_ids": doc_ids, "vectors": dvec.tolist(), "index_type": itype}
    body.update(INDEX_PARAMS[itype])
    st, resp, build_ms = post(url + "/v1/ingest/vectors", body)
    res = {"index": itype, "segment_id": seg, "params": INDEX_PARAMS[itype], "build_status": st}
    if st != 200:
        res["error"] = str(resp)[:400]
        print(f"  [{itype}] build FAILED {st}: {str(resp)[:200]}", flush=True)
        return res
    res["build_ms"] = round(build_ms, 2)
    res["build_response"] = {k: resp[k] for k in list(resp)[:8]} if isinstance(resp, dict) else resp

    # warm-up
    post(url + "/v1/query/batch", {"agent_mode": "single_agent", "warm_segment_id": seg, "top_k": top_k,
                                   "vectors": qvec[:8].tolist()})

    # batch
    got = {}
    t0 = time.perf_counter()
    errs = 0
    for s in range(0, len(qvec), batch_size):
        st, resp, _ = post(url + "/v1/query/batch", {"agent_mode": "single_agent", "warm_segment_id": seg,
                                                     "top_k": top_k, "vectors": qvec[s:s + batch_size].tolist()})
        if st != 200:
            errs += 1
            continue
        for r, ids in rows_ids(resp).items():
            got[s + r] = ids
    batch_ms = (time.perf_counter() - t0) * 1000
    res["batch_ms"] = round(batch_ms, 2)
    res["batch_qps"] = round(len(got) / (batch_ms / 1000), 2) if got else None
    res["batch_errors"] = errs

    # serial
    lat = []
    n = min(serial_n, len(qvec))
    t0 = time.perf_counter()
    for i in range(n):
        st, resp, dt = post(url + "/v1/query/batch", {"agent_mode": "single_agent", "warm_segment_id": seg,
                                                      "top_k": top_k, "vectors": [qvec[i].tolist()]})
        if st == 200:
            lat.append(dt)
    wall = time.perf_counter() - t0
    res["serial_qps"] = round(len(lat) / wall, 2) if lat else None
    res["latency_ms"] = {"mean": round(statistics.mean(lat), 4) if lat else None, "p50": pct(lat, 50),
                         "p95": pct(lat, 95), "p99": pct(lat, 99), "n": len(lat)}

    # recall@10 vs exact, nDCG@10 on test qrels
    rec = [len(set(got[i][:top_k]) & set(gt[i])) / top_k for i in got]
    res["recall_at_10"] = round(float(np.mean(rec)), 4) if rec else None
    nd = [ndcg10(got[i], qrels[qids[i]]) for i in got if qids[i] in qrels]
    res["ndcg_at_10_test"] = round(float(np.mean(nd)), 4) if nd else None
    res["queries_answered"] = len(got)
    print(f"  [{itype:8s}] build={res['build_ms']:.0f}ms batchQPS={res['batch_qps']} serialQPS={res['serial_qps']} "
          f"recall@10={res['recall_at_10']} p50={res['latency_ms']['p50']}ms nDCG@10={res['ndcg_at_10_test']}",
          flush=True)
    return res


BIN_PARAMS = {  # repo defaults expressed explicitly is unnecessary: 0 / "" = server defaults
    "HNSW": {}, "IVF_FLAT": {}, "IVF_PQ": {}, "IVF_SQ8": {"sq_type": "INT8"},
}


def bench_index_binary(url, itype, doc_ids, dvec, qvec, gt, qids, qrels, batch_size, serial_n, top_k, custom):
    rpc = url + "/v1/internal/rpc"
    seg = f"nfcbin_{itype.lower()}_{int(time.time())}"
    kw = dict(BIN_PARAMS[itype])
    if custom:
        cp = CUSTOM_PARAMS[itype]
        kw.update({"nlist": cp.get("ivf_nlist", 0), "nprobe": cp.get("ivf_nprobe", 0),
                   "m": cp.get("ivf_m", 0), "nbits": cp.get("ivf_nbits", 0)})
    st, raw, client_ms = post_bin(rpc + "/ingest_batch", enc_ingest_v3(seg, dvec, doc_ids, itype, **kw))
    res = {"index": itype, "transport": "binary-rpc", "segment_id": seg, "params": kw, "build_status": st}
    if st != 200:
        res["error"] = raw[:400].decode(errors="replace")
        print(f"  [{itype}] build FAILED {st}: {res['error'][:200]}", flush=True)
        return res
    info = json.loads(raw)
    res["build_ms"] = round(float(info.get("elapsed_ms", client_ms)), 2)      # server-side build time
    res["build_ms_client"] = round(client_ms, 2)
    res["build_response"] = info

    warm = enc_query_batch(seg, qvec[:8], top_k)
    post_bin(rpc + "/query_warm_batch", warm)

    # batch: nq=batch_size per request (paper: batch size 500)
    got = np.full((len(qvec), top_k), -1, dtype=np.int64)
    errs, t0 = 0, time.perf_counter()
    for s0 in range(0, len(qvec), batch_size):
        st, raw, _ = post_bin(rpc + "/query_warm_batch", enc_query_batch(seg, qvec[s0:s0 + batch_size], top_k))
        if st != 200:
            errs += 1
            continue
        ids = dec_batch_resp(raw)
        got[s0:s0 + len(ids)] = ids[:, :top_k]
    batch_ms = (time.perf_counter() - t0) * 1000
    res["batch_ms"] = round(batch_ms, 2)
    res["batch_qps"] = round(len(qvec) / (batch_ms / 1000), 2)
    res["batch_errors"] = errs

    # serial (server-side nq=1 loop, transport amortised): one request carrying all queries
    st, raw, serial_ms = post_bin(rpc + "/query_warm_serial_batch", enc_query_batch(seg, qvec, top_k))
    if st == 200:
        res["serial_ms"] = round(serial_ms, 2)
        res["serial_qps"] = round(len(qvec) / (serial_ms / 1000), 2)
        res["serial_mean_ms_per_query"] = round(serial_ms / len(qvec), 4)
        sids = dec_batch_resp(raw)
        res["serial_recall_at_10"] = round(float(np.mean(
            [len(set(doc_ids[j] for j in sids[i] if j >= 0) & set(gt[i])) / top_k for i in range(len(qvec))])), 4)
    else:
        res["serial_error"] = raw[:300].decode(errors="replace")

    # per-request single-query latency distribution (binary, nq=1 each; includes HTTP round trip)
    lat = []
    for i in range(min(serial_n, len(qvec))):
        st, raw, dt = post_bin(rpc + "/query_warm_batch", enc_query_batch(seg, qvec[i:i + 1], top_k))
        if st == 200:
            lat.append(dt)
    res["request_latency_ms"] = {"mean": round(statistics.mean(lat), 4) if lat else None, "p50": pct(lat, 50),
                                 "p95": pct(lat, 95), "p99": pct(lat, 99), "n": len(lat),
                                 "qps": round(len(lat) / (sum(lat) / 1000), 2) if lat else None}

    ranked = [[doc_ids[j] for j in got[i] if j >= 0] for i in range(len(qvec))]
    res["recall_at_10"] = round(float(np.mean([len(set(ranked[i]) & set(gt[i])) / top_k
                                               for i in range(len(qvec))])), 4)
    nd = [ndcg10(ranked[i], qrels[qids[i]]) for i in range(len(qvec)) if qids[i] in qrels]
    res["ndcg_at_10_test"] = round(float(np.mean(nd)), 4) if nd else None
    res["queries_answered"] = int((got[:, 0] >= 0).sum())
    print(f"  [{itype:8s}] build={res['build_ms']:.0f}ms batchQPS={res['batch_qps']} "
          f"serialQPS(server loop)={res.get('serial_qps')} recall@10={res['recall_at_10']} "
          f"req_p50={res['request_latency_ms']['p50']}ms nDCG@10={res['ndcg_at_10_test']}", flush=True)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:19530")
    ap.add_argument("--data", default="data")
    ap.add_argument("--out", default="results_nfcorpus.json")
    ap.add_argument("--model", default="BAAI/bge-small-en-v1.5")
    ap.add_argument("--indexes", default="HNSW,IVF_FLAT,IVF_PQ,IVF_SQ8")
    ap.add_argument("--batch-size", type=int, default=500)
    ap.add_argument("--serial-n", type=int, default=1000)
    ap.add_argument("--top-k", type=int, default=10)
    ap.add_argument("--custom-params", action="store_true", help="use nlist=64/nprobe=16/PQ m=48 instead of repo defaults")
    ap.add_argument("--transport", default="json", choices=["json", "binary"],
                    help="json: /v1/ingest/vectors + /v1/query/batch; binary: /v1/internal/rpc/* framing")
    ap.add_argument("--synthetic", type=int, default=0, help="skip NFCorpus; use N random vectors (smoke test)")
    a = ap.parse_args()
    url = a.url.rstrip("/")
    if a.custom_params:
        INDEX_PARAMS.update(CUSTOM_PARAMS)

    if a.synthetic:
        rng = np.random.default_rng(0)
        dvec = rng.standard_normal((a.synthetic, 384)).astype(np.float32)
        dvec /= np.linalg.norm(dvec, axis=1, keepdims=True)
        qvec = rng.standard_normal((min(1000, a.synthetic), 384)).astype(np.float32)
        qvec /= np.linalg.norm(qvec, axis=1, keepdims=True)
        doc_ids = [f"d{i}" for i in range(len(dvec))]
        qids, qrels, dataset = [f"q{i}" for i in range(len(qvec))], {}, f"synthetic-{a.synthetic}"
    else:
        docs, queries, qrels = load_nfcorpus(a.data)
        print(f"NFCorpus: {len(docs)} docs, {len(queries)} queries, {len(qrels)} test queries with qrels", flush=True)
        slug = a.model.replace("/", "_")
        dvec = embed([t for _, t in docs], a.model, os.path.join(a.data, f"nfc_docs_{slug}.npy"))
        qvec = embed([t for _, t in queries], a.model, os.path.join(a.data, f"nfc_queries_{slug}.npy"))
        doc_ids = [d for d, _ in docs]
        qids = [q for q, _ in queries]
        dataset = "BEIR/nfcorpus"

    sims = qvec @ dvec.T
    top = np.argpartition(-sims, a.top_k, axis=1)[:, :a.top_k]
    gt = [[doc_ids[j] for j in row] for row in top]
    exact_ndcg = [ndcg10([doc_ids[j] for j in np.argsort(-sims[i])[:10]], qrels[qids[i]])
                  for i in range(len(qids)) if qids[i] in qrels]

    out = {"meta": {"dataset": dataset, "model": a.model, "dim": int(dvec.shape[1]), "n_docs": len(dvec),
                    "n_queries": len(qvec), "batch_size": a.batch_size, "serial_n": a.serial_n, "top_k": a.top_k,
                    "params": "custom" if a.custom_params else "repo defaults", "transport": a.transport, "url": url, "exact_ndcg_at_10_test": round(float(np.mean(exact_ndcg)), 4) if exact_ndcg else None,
                    "started": time.strftime("%Y-%m-%dT%H:%M:%S")},
           "results": []}
    print(f"exact search nDCG@10 (test) = {out['meta']['exact_ndcg_at_10_test']}", flush=True)
    for itype in [x.strip().upper() for x in a.indexes.split(",") if x.strip()]:
        if a.transport == "binary":
            out["results"].append(bench_index_binary(url, itype, doc_ids, dvec, qvec, gt, qids, qrels,
                                                     a.batch_size, a.serial_n, a.top_k, a.custom_params))
        else:
            out["results"].append(bench_index(url, itype, doc_ids, dvec, qvec, gt, qids, qrels,
                                              a.batch_size, a.serial_n, a.top_k))
        with open(a.out, "w") as f:
            json.dump(out, f, indent=2)
    print(f"wrote {a.out}")
    if all(r.get("build_status") != 200 for r in out["results"]):
        print("\nNo index could be built. This server most likely lacks the native retrieval library "
              "(use the full Dockerfile build, not plasmod:lite).", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
