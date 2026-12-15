#!/usr/bin/env python3
"""
Plasmod POC benchmark harness (stdlib only).

Reproduces, at laptop scale, the agent-native experiments of
"Plasmod: An Agent-Native Database for Event-Derived Memory, State, and Evidence"
(arXiv:2612.07772), Section 7, against a running Plasmod server over its public HTTP API.

  E1  ingest   - per-object-type write QPS, write latency p50/p95, write-to-visible (W2V)   [paper Fig. 7]
  E2  fresh    - mixed write stream at offered 10/100/500 ev/s, event-triggered queries     [paper Table 2]
  E3  modes    - strict / bounded / eventual visibility: query QPS, p95, W2V p95             [paper Table 3]
  E4  state    - dynamic state maintenance: tool_result->state, artifact, relation updates;
                 latest-state hit rate and query latency                                      [paper Table 4]
  E5  replay   - WAL preview scan time / throughput (3 runs)                                  [paper Fig. 8]
  E6  evidence - structured_evidence vs objects_only query cost and evidence completeness     [paper 7.6, evidence ablation]

Baseline "System-D" in the paper is anonymized and is NOT reproduced here.

Usage:
  python3 plasmod_bench.py --url http://127.0.0.1:8080 --out results.json [--scale small|medium] [--only ingest,fresh,...]
"""
from __future__ import annotations

import argparse
import heapq
import json
import queue
import random
import statistics
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

URL = "http://127.0.0.1:8080"
ADMIN_URL = ""
ADMIN_KEY = ""
TENANT = "t_bench"
RUN = uuid.uuid4().hex[:8]
READ_MATCH = True   # --read-consistency match: queries use the same visibility mode as the writes

WORDS = ("plan tool result memory agent session state artifact deploy test error fix build "
         "query index vector retrieval cache budget report schema user preference dark mode "
         "latency write visible replay evidence provenance relation version policy scope").split()


# ---------------------------------------------------------------- http helpers
def _req(method: str, path: str, body=None, timeout=60.0):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if ADMIN_KEY:
        headers["X-Admin-Key"] = ADMIN_KEY
    base = ADMIN_URL if (ADMIN_URL and (path.startswith("/v1/admin") or path == "/healthz")) else URL
    r = Request(base + path, data=data, method=method, headers=headers)
    t0 = time.perf_counter()
    try:
        with urlopen(r, timeout=timeout) as resp:
            raw = resp.read()
            dt = (time.perf_counter() - t0) * 1000
            try:
                return resp.status, json.loads(raw or b"null"), dt
            except json.JSONDecodeError:
                return resp.status, raw.decode(errors="replace"), dt
    except HTTPError as e:
        dt = (time.perf_counter() - t0) * 1000
        return e.code, e.read().decode(errors="replace")[:300], dt
    except (URLError, TimeoutError, ConnectionError, OSError) as e:
        dt = (time.perf_counter() - t0) * 1000
        return 0, str(e), dt


def pct(xs, p):
    if not xs:
        return None
    xs = sorted(xs)
    k = (len(xs) - 1) * p / 100.0
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (k - lo), 3)


def summ(xs):
    return {"n": len(xs), "mean": round(statistics.mean(xs), 3) if xs else None,
            "p50": pct(xs, 50), "p95": pct(xs, 95), "p99": pct(xs, 99)}


def text(n=12):
    return " ".join(random.choice(WORDS) for _ in range(n))


# ---------------------------------------------------------------- event builders
def make_event(kind: str, ws: str, agent: str, session: str, seq: int, consistency="strict",
               parent: str | None = None, state_key: str | None = None, state_value: str | None = None):
    eid = f"evt_{RUN}_{kind}_{seq}_{uuid.uuid4().hex[:6]}"
    body = text()
    ev = {
        "schema_version": "plasmod.dynamic_event.v0.4",
        "identity": {"event_id": eid, "tenant_id": TENANT, "workspace_id": ws},
        "actor": {"agent_id": agent, "session_id": session},
        "time": {"event_time": int(time.time() * 1000), "logical_ts": seq + 1},
        "event": {"event_type": "user_message", "importance": round(random.random(), 2)},
        "object": {"object_type": "memory"},
        "access": {"consistency": consistency, "visibility": "workspace"},
        "materialization": {"enabled": True, "targets": ["memory", "object_version"]},
        "retrieval": {"index_text": body, "has_embedding": False},
        "payload": {"text": body},
    }
    if kind == "observation":
        ev["event"]["event_type"] = "user_message"
    elif kind == "tool_result":
        ev["event"]["event_type"] = "tool_result"
        ev["payload"].update({"tool_name": "pytest", "exit_code": random.choice([0, 1])})
    elif kind == "memory":
        ev["event"]["event_type"] = "memory_write_requested"
    elif kind == "state":
        ev["event"]["event_type"] = "state_update"
        ev["object"]["object_type"] = "agent_state"
        ev["materialization"]["targets"] = ["agent_state", "object_version"]
        ev["payload"].update({"state_key": state_key or f"task_{seq % 50}",
                              "state_value": state_value or f"v{seq}"})
    elif kind == "artifact":
        ev["event"]["event_type"] = "artifact"
        ev["object"].update({"object_type": "artifact", "object_id": f"art_{RUN}_{seq % 200}"})
        ev["materialization"]["targets"] = ["artifact", "object_version"]
        ev["payload"].update({"artifact_name": f"report_{seq % 200}.md",
                              "artifact_uri": f"file:///work/report_{seq % 200}.md",
                              "mime_type": "text/markdown"})
    elif kind == "relation":
        ev["event"]["event_type"] = "reflection"
        ev["materialization"]["targets"] = ["relation", "object_version"]
        ev["payload"]["relation_type"] = "supports"
    if parent:
        ev["causality"] = {"parent_event_id": parent, "causal_refs": [parent]}
    return ev, eid


def ingest(ev):
    return _req("POST", "/v1/ingest/events", ev)


def _q(body, read):
    if read and READ_MATCH:
        body["access_consistency"] = read
    return body


def query_ids(ws, agent, session, ids, mode="objects_only", qtext="memory", timeout=35.0, read=None):
    return _req("POST", "/v1/query", _q({
        "query_text": qtext, "tenant_id": TENANT, "workspace_id": ws, "agent_id": agent,
        "session_id": session, "requester_agent_id": agent, "target_object_ids": ids,
        "top_k": 10, "response_mode": mode}, read), timeout=timeout)


def query_text(ws, agent, session, qtext, mode="objects_only", top_k=10, read=None):
    return _req("POST", "/v1/query", _q({
        "query_text": qtext, "tenant_id": TENANT, "workspace_id": ws, "agent_id": agent,
        "session_id": session, "requester_agent_id": agent, "top_k": top_k, "response_mode": mode}, read))


class VisWatcher:
    """Server-side visibility lag.

    Each accepted write returns its WAL LSN. A background thread polls
    GET /v1/admin/consistency-mode as fast as it can and reads visible_watermark,
    the highest LSN up to which every write is visible. A write's visibility lag
    is the time from sending it until the watermark first covers its LSN. Unlike
    write-to-visible, this needs no queries from the client.
    """

    def __init__(self):
        self.pending = []          # heap of (lsn, t_send)
        self.lags = []
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.samples = 0
        self.errors = 0
        self.ok = False
        self.th = threading.Thread(target=self._run, daemon=True)

    def start(self):
        st, body, _ = _req("GET", "/v1/admin/consistency-mode", timeout=5)
        self.ok = st == 200 and isinstance(body, dict) and "visible_watermark" in body
        if self.ok:
            self.th.start()
        else:
            print(f"  [vislag] watermark unavailable (status {st}); visibility lag not measured", flush=True)
        return self

    def add(self, body, t_send):
        if not self.ok or not isinstance(body, dict):
            return
        lsn = body.get("lsn")
        if isinstance(lsn, (int, float)) and lsn > 0:
            with self.lock:
                heapq.heappush(self.pending, (int(lsn), t_send))

    def _run(self):
        while not self.stop.is_set():
            t_a = time.perf_counter()
            st, body, _ = _req("GET", "/v1/admin/consistency-mode", timeout=10)
            t_b = time.perf_counter()
            if st != 200 or not isinstance(body, dict):
                self.errors += 1
                time.sleep(0.01)
                continue
            self.samples += 1
            wm = body.get("visible_watermark") or 0
            t_vis = (t_a + t_b) / 2
            with self.lock:
                while self.pending and self.pending[0][0] <= wm:
                    _, t_send = heapq.heappop(self.pending)
                    self.lags.append(max(0.0, (t_vis - t_send) * 1000))
            time.sleep(0.001)

    def finish(self, wait=30.0):
        """Let remaining writes become visible (up to `wait` s), then stop."""
        deadline = time.perf_counter() + wait
        while self.ok and time.perf_counter() < deadline:
            with self.lock:
                if not self.pending:
                    break
            time.sleep(0.01)
        self.stop.set()
        if self.th.is_alive():
            self.th.join(timeout=15)
        with self.lock:
            unseen = len(self.pending)
        return {"vis_lag_p50_ms": pct(self.lags, 50), "vis_lag_p95_ms": pct(self.lags, 95),
                "vis_lag_observed": len(self.lags), "vis_lag_unseen": unseen,
                "watermark_samples": self.samples}


def has_obj(resp, oid):
    if not isinstance(resp, dict):
        return False
    s = json.dumps(resp.get("objects") or resp.get("nodes") or [])
    return oid in s


def wait_visible(ws, agent, session, mem_id, t_send, timeout=10.0, read=None):
    """Poll until the derived memory is returned by /v1/query. Returns W2V ms or None."""
    deadline = t_send + timeout
    while time.perf_counter() < deadline:
        st, body, _ = query_ids(ws, agent, session, [mem_id], read=read)
        if st == 200 and has_obj(body, mem_id):
            return (time.perf_counter() - t_send) * 1000
        time.sleep(0.002)
    return None


# ---------------------------------------------------------------- E1 ingest by type
def exp_ingest(n_per_type, conc, w2v_samples, consistency="strict"):
    out = {}
    for kind in ["observation", "tool_result", "memory", "state", "artifact", "relation"]:
        ws, agent, session = f"ws_ing_{RUN}_{consistency}_{kind}", f"agent_{kind}", f"sess_{kind}"
        parent_id, _ = None, None
        if kind == "relation":
            pev, parent_id = make_event("observation", ws, agent, session, 0)
            ingest(pev)
        evs = [make_event(kind, ws, agent, session, i, consistency=consistency, parent=parent_id)[0] for i in range(n_per_type)]
        lat, errs = [], []
        t0 = time.perf_counter()
        with ThreadPoolExecutor(conc) as ex:
            for st, body, dt in ex.map(ingest, evs):
                (lat if st == 200 else errs).append(dt if st == 200 else (st, str(body)[:120]))
        wall = time.perf_counter() - t0
        # W2V: separate sequential probe writes in eventual mode so visibility is not folded into the ack
        w2v = []
        for i in range(w2v_samples):
            ev, eid = make_event(kind, ws, agent, session, n_per_type + i, consistency="eventual", parent=parent_id)
            t_send = time.perf_counter()
            st, body, _ = ingest(ev)
            if st == 200:
                v = wait_visible(ws, agent, session, f"mem_{eid}", t_send)
                if v is not None:
                    w2v.append(v)
        out[kind] = {"consistency": consistency, "concurrency": conc, "events": n_per_type, "ok": len(lat), "errors": len(errs), "error_sample": errs[:3],
                     "write_qps": round(len(lat) / wall, 2), "write_latency_ms": summ(lat),
                     "w2v_ms": summ(w2v), "w2v_missing": w2v_samples - len(w2v)}
        print(f"  [ingest] {kind:12s} qps={out[kind]['write_qps']:8.1f} p95={out[kind]['write_latency_ms']['p95']} "
              f"w2v_p95={out[kind]['w2v_ms']['p95']} err={len(errs)}", flush=True)
    return out


# ---------------------------------------------------------------- E2 freshness
MEM_TYPES = {"user_message", "tool_result", "memory_write_requested"}

def exp_fresh(rates, duration, writers):
    out = []
    kinds = ["observation", "tool_result", "memory", "state", "artifact"]
    for rate in rates:
        ws, agent, session = f"ws_fr_{RUN}_{rate}", "agent_fr", "sess_fr"
        q: queue.Queue = queue.Queue()
        stop = threading.Event()
        wlat, w2v, qlat = [], [], []
        werr = [0]
        lock = threading.Lock()
        seq = [0]

        def writer():
            interval = writers / rate
            nxt = time.perf_counter()
            while not stop.is_set():
                with lock:
                    seq[0] += 1
                    s = seq[0]
                ev, eid = make_event(random.choice(kinds), ws, agent, session, s, consistency="eventual")
                t_send = time.perf_counter()
                st, body, dt = ingest(ev)
                if st == 200:
                    with lock:
                        wlat.append(dt)
                        probe_n[0] += 1
                        take = ev["event"]["event_type"] in MEM_TYPES and probe_n[0] % probe_every == 0
                    vw.add(body, t_send)
                    q.put((f"mem_{eid}", t_send))
                    if take:
                        pq.put((f"mem_{eid}", t_send))
                else:
                    with lock:
                        werr[0] += 1
                nxt += interval
                sl = nxt - time.perf_counter()
                if sl > 0:
                    time.sleep(sl)

        def consumer():
            # single foreground thread: one query per successful write, sequential
            while not (stop.is_set() and q.empty()):
                try:
                    mem_id, t_send = q.get(timeout=0.1)
                except queue.Empty:
                    continue
                st, body, dt = query_ids(ws, agent, session, [mem_id], qtext=text(3), read="eventual")
                qlat.append(dt)

        def prober():
            # write-to-visible on a sample of memory-producing writes, off the query path:
            # repeat the query until the new memory is returned
            while not (stop.is_set() and pq.empty()):
                try:
                    mem_id, t_send = pq.get(timeout=0.1)
                except queue.Empty:
                    continue
                # strict read: returns once the write is visible (eventual reads can keep
                # serving an older view for many seconds under concurrent writes)
                v = wait_visible(ws, agent, session, mem_id, t_send, timeout=20, read="strict")
                with lock:
                    if v is not None:
                        w2v.append(v)
                    else:
                        w2v_miss[0] += 1

        vw = VisWatcher().start()
        pq: queue.Queue = queue.Queue()
        probe_n, w2v_miss = [0], [0]
        probe_every = max(1, int(rate * duration / 3 / 40))   # ~40 probes per rate (3/5 of writes make memories)
        probers = [threading.Thread(target=prober, daemon=True) for _ in range(4)]
        [t.start() for t in probers]
        c = threading.Thread(target=consumer, daemon=True)
        ws_threads = [threading.Thread(target=writer, daemon=True) for _ in range(writers)]
        t0 = time.perf_counter()
        c.start()
        [t.start() for t in ws_threads]
        time.sleep(duration)
        stop.set()
        [t.join() for t in ws_threads]
        c.join(timeout=60)
        t_qdone = time.perf_counter()
        [t.join(timeout=25) for t in probers]
        pending = q.qsize()
        abandon = True
        while not q.empty():
            try:
                q.get_nowait()
            except queue.Empty:
                break
        wall = time.perf_counter() - t0
        row = {"offered_rate": rate, "achieved_write_qps": round(len(wlat) / duration, 2), "write_errors": werr[0],
               "query_qps": round(len(qlat) / (t_qdone - t0), 2), "query_p50_ms": pct(qlat, 50), "query_p95_ms": pct(qlat, 95),
               "w2v_p95_ms": pct(w2v, 95), "w2v_p50_ms": pct(w2v, 50), "writes": len(wlat), "queries": len(qlat),
               "queries_abandoned": pending, "query_timeouts_30s": sum(1 for x in qlat if x > 29000),
               "w2v_observed": len(w2v), "w2v_not_visible_20s": w2v_miss[0], "read_consistency": "eventual" if READ_MATCH else "server default"}
        row.update(vw.finish())
        out.append(row)
        print(f"  [fresh] vis_lag_p95={row['vis_lag_p95_ms']} unseen={row['vis_lag_unseen']}", flush=True)
        print(f"  [fresh] rate={rate:4d} wqps={row['achieved_write_qps']} qqps={row['query_qps']} "
              f"q_p95={row['query_p95_ms']} w2v_p95={row['w2v_p95_ms']} abandoned={pending}", flush=True)
        drain(ws, agent, session)
    return out


def drain(ws, agent, session, max_wait=300):
    """Wait until the server answers a query quickly again (projection backlog drained)."""
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < max_wait:
        st, body, dt = query_ids(ws, agent, session, ["probe"], timeout=10)
        if st == 200 and dt < 1000:
            break
        time.sleep(2)
    print(f"  [drain] backlog drained after {time.perf_counter() - t0:.1f}s", flush=True)


# ---------------------------------------------------------------- E3 visibility modes
def exp_modes(n):
    out = []
    for mode in ["strict", "bounded_staleness", "eventual"]:
        ws, agent, session = f"ws_md_{RUN}_{mode}", "agent_md", "sess_md"
        wlat, qlat, w2v = [], [], []
        errs = 0
        vw = VisWatcher().start()
        t0 = time.perf_counter()
        for i in range(n):
            ev, eid = make_event(random.choice(["observation", "tool_result", "memory"]), ws, agent, session, i,
                                 consistency=mode)
            t_send = time.perf_counter()
            st, body, dt = ingest(ev)
            if st != 200:
                errs += 1
                continue
            wlat.append(dt)
            vw.add(body, t_send)
            v = wait_visible(ws, agent, session, f"mem_{eid}", t_send, read=mode)
            if v is not None:
                w2v.append(v)
            st, body, qd = query_text(ws, agent, session, text(3), read=mode)
            qlat.append(qd)
        wall = time.perf_counter() - t0
        row = {"mode": mode, "events": n, "errors": errs, "query_qps": round(len(qlat) / wall, 2),
               "query_p95_ms": pct(qlat, 95), "write_p95_ms": pct(wlat, 95), "w2v_p95_ms": pct(w2v, 95),
               "w2v_p50_ms": pct(w2v, 50), "read_consistency": mode if READ_MATCH else "server default"}
        row.update(vw.finish())
        out.append(row)
        print(f"  [modes] {mode:9s} qqps={row['query_qps']} q_p95={row['query_p95_ms']} "
              f"write_p95={row['write_p95_ms']} w2v_p95={row['w2v_p95_ms']} vis_lag_p95={row['vis_lag_p95_ms']}", flush=True)
    return out


# ---------------------------------------------------------------- E4 dynamic state
def _states(agent, session, ws):
    st, body, dt = _req("GET", f"/v1/states?agent_id={agent}&session_id={session}&tenant_id={TENANT}&workspace_id={ws}")
    items = body if isinstance(body, list) else (body.get("states") or body.get("items") or body.get("objects") or []) \
        if isinstance(body, dict) else []
    return st, items, dt


def exp_state(n_updates, keys):
    out = {}
    # (a) tool_result -> state : each tool result carries a state_key/value that must become the latest state
    for label, kind in [("tool_result->state", "tool_result"), ("state_update", "state")]:
        ws, agent, session = f"ws_st_{RUN}_{kind}", "agent_st", "sess_st"
        truth, hits, checks, qlat = {}, 0, 0, []
        for i in range(n_updates):
            k = f"task_{i % keys}"
            v = f"value_{i}"
            ev, eid = make_event(kind, ws, agent, session, i, consistency="strict", state_key=k, state_value=v)
            ev["payload"]["state_key"], ev["payload"]["state_value"] = k, v
            st, body, _ = ingest(ev)
            if st != 200:
                continue
            truth[k] = v
            if i % 5 == 0:  # check latest state after update
                sst, items, dt = _states(agent, session, ws)
                qlat.append(dt)
                checks += 1
                got = {it.get("state_key"): it.get("state_value") for it in items if isinstance(it, dict)}
                if got.get(k) == v:
                    hits += 1
        sst, items, _ = _states(agent, session, ws)
        got = {it.get("state_key"): it.get("state_value") for it in items if isinstance(it, dict)}
        final_acc = sum(1 for k, v in truth.items() if got.get(k) == v) / max(1, len(truth))
        out[label] = {"updates": n_updates, "state_hit_rate": round(hits / max(1, checks), 4),
                      "final_accuracy": round(final_acc, 4), "avg_query_latency_ms": round(statistics.mean(qlat), 3)
                      if qlat else None, "query_latency": summ(qlat)}
    # (b) artifact updates: same artifact id rewritten, latest version should be served
    ws, agent, session = f"ws_st_{RUN}_art", "agent_st", "sess_st"
    qlat, hits, checks = [], 0, 0
    for i in range(n_updates):
        ev, eid = make_event("artifact", ws, agent, session, i, consistency="strict")
        ev["object"]["object_id"] = f"art_{RUN}_fixed_{i % keys}"
        ingest(ev)
        if i % 5 == 0:
            st, body, dt = query_ids(ws, agent, session, [ev["object"]["object_id"]])
            qlat.append(dt)
            checks += 1
            hits += 1 if (st == 200 and has_obj(body, ev["object"]["object_id"])) else 0
    out["artifact_update"] = {"updates": n_updates, "hit_rate": round(hits / max(1, checks), 4),
                              "avg_query_latency_ms": round(statistics.mean(qlat), 3) if qlat else None,
                              "query_latency": summ(qlat)}
    # (c) relation updates: causal child events produce derived_from edges; check edges via trace
    ws, agent, session = f"ws_st_{RUN}_rel", "agent_st", "sess_st"
    pev, pid = make_event("observation", ws, agent, session, 0)
    ingest(pev)
    qlat, hits, checks, edges_total = [], 0, 0, 0
    for i in range(n_updates):
        ev, eid = make_event("relation", ws, agent, session, i + 1, consistency="strict", parent=pid)
        st, body, _ = ingest(ev)
        if isinstance(body, dict):
            edges_total += int(body.get("edge_count") or 0)
        if i % 5 == 0:
            st, body, dt = _req("GET", f"/v1/traces/mem_{eid}")
            qlat.append(dt)
            checks += 1
            hits += 1 if (st == 200 and pid in json.dumps(body)) else 0
    out["relation_update"] = {"updates": n_updates, "edges_reported": edges_total,
                              "trace_links_parent_rate": round(hits / max(1, checks), 4),
                              "avg_query_latency_ms": round(statistics.mean(qlat), 3) if qlat else None}
    for k, v in out.items():
        print(f"  [state] {k:20s} {json.dumps({x: v[x] for x in v if x != 'query_latency'})}", flush=True)
    return out


# ---------------------------------------------------------------- E5 WAL replay preview
def exp_replay(runs=3):
    out = []
    for r in range(runs):
        t0 = time.perf_counter()
        st, body, dt = _req("POST", "/v1/admin/replay", {"from_lsn": 0, "limit": 0, "dry_run": True}, timeout=600)
        el = time.perf_counter() - t0
        entries = None
        if isinstance(body, dict):
            for key in ("scanned_entries", "entries", "scanned", "total"):
                if isinstance(body.get(key), int):
                    entries = body[key]
                    break
        out.append({"run": r + 1, "status": st, "scan_s": round(el, 4), "entries": entries,
                    "throughput_eps": round(entries / el, 2) if entries else None,
                    "raw": body if not isinstance(body, dict) else {k: body[k] for k in list(body)[:12]}})
        print(f"  [replay] run{r + 1} status={st} scan={el:.3f}s entries={entries}", flush=True)
    return out


# ---------------------------------------------------------------- E6 evidence
def exp_evidence(n_seed, n_q):
    ws, agent, session = f"ws_ev_{RUN}", "agent_ev", "sess_ev"
    pev, pid = make_event("observation", ws, agent, session, 0)
    ingest(pev)
    ids = []
    for i in range(n_seed):
        ev, eid = make_event(random.choice(["tool_result", "memory", "relation"]), ws, agent, session, i + 1,
                             parent=pid)
        if ingest(ev)[0] == 200:
            ids.append(f"mem_{eid}")
    out = {}
    for mode in ["objects_only", "structured_evidence"]:
        lat, nonempty, comp = [], 0, {"edges": 0, "versions": 0, "provenance": 0, "proof_trace": 0}
        for _ in range(n_q):
            st, body, dt = query_text(ws, agent, session, text(3), mode=mode)
            lat.append(dt)
            if isinstance(body, dict):
                if body.get("objects"):
                    nonempty += 1
                for k in comp:
                    if body.get(k):
                        comp[k] += 1
        out[mode] = {"queries": n_q, "latency": summ(lat), "nonempty_rate": round(nonempty / n_q, 3),
                     "evidence_component_rate": {k: round(v / n_q, 3) for k, v in comp.items()}}
        print(f"  [evidence] {mode:20s} p50={out[mode]['latency']['p50']} p95={out[mode]['latency']['p95']} "
              f"comp={out[mode]['evidence_component_rate']}", flush=True)
    st, body, _ = query_text(ws, agent, session, "tool result memory", mode="structured_evidence")
    out["sample_response_keys"] = sorted(body.keys()) if isinstance(body, dict) else str(body)[:200]
    return out


SCALES = {
    "small": dict(n_per_type=300, conc=8, w2v=30, rates=[10, 100, 500], dur=10, writers=8, modes_n=150,
                  st_n=200, keys=20, ev_seed=200, ev_q=100),
    "medium": dict(n_per_type=2000, conc=16, w2v=100, rates=[10, 100, 500], dur=30, writers=16, modes_n=500,
                   st_n=1000, keys=50, ev_seed=1000, ev_q=300),
}


def main():
    global URL, ADMIN_KEY, ADMIN_URL
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=URL)
    ap.add_argument("--admin-key", default="")
    ap.add_argument("--admin-url", default="", help="management base URL in split-port mode, e.g. http://plasmod:9091")
    ap.add_argument("--out", default="results.json")
    ap.add_argument("--scale", default="small", choices=list(SCALES))
    ap.add_argument("--ingest-consistency", default="strict", choices=["strict", "bounded_staleness", "eventual"])
    ap.add_argument("--concurrency", type=int, default=0)
    ap.add_argument("--only", default="ingest,fresh,modes,state,replay,evidence")
    ap.add_argument("--read-consistency", default="match", choices=["match", "default"],
                    help="match: queries in the freshness/modes tests use the writes' visibility mode; "
                         "default: queries use the server default (strict), as in our first runs")
    a = ap.parse_args()
    global READ_MATCH
    READ_MATCH = a.read_consistency == "match"
    URL, ADMIN_KEY, ADMIN_URL = a.url.rstrip("/"), a.admin_key, a.admin_url.rstrip("/")
    s = SCALES[a.scale]
    st, body, _ = _req("GET", "/healthz")
    if st != 200:
        sys.exit(f"server not healthy at {URL}: {st} {body}")
    res = {"meta": {"url": URL, "scale": a.scale, "run": RUN, "started": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "health": body, "admin_url": ADMIN_URL,
                    "read_consistency": a.read_consistency}}
    st, cfg, _ = _req("GET", "/v1/admin/consistency-mode")
    res["meta"]["consistency_mode"] = cfg
    only = set(a.only.split(","))
    steps = [
        ("ingest", lambda: exp_ingest(s["n_per_type"], a.concurrency or s["conc"], s["w2v"], a.ingest_consistency)),
        ("fresh", lambda: exp_fresh(s["rates"], s["dur"], s["writers"])),
        ("modes", lambda: exp_modes(s["modes_n"])),
        ("state", lambda: exp_state(s["st_n"], s["keys"])),
        ("evidence", lambda: exp_evidence(s["ev_seed"], s["ev_q"])),
        ("replay", lambda: exp_replay(3)),
    ]
    for name, fn in steps:
        if name not in only:
            continue
        print(f"== {name}", flush=True)
        t0 = time.time()
        try:
            res[name] = fn()
        except Exception as e:  # keep going; record failure
            res[name] = {"error": repr(e)}
            print(f"  !! {name} failed: {e!r}", flush=True)
        res.setdefault("timings_s", {})[name] = round(time.time() - t0, 1)
        with open(a.out, "w") as f:
            json.dump(res, f, indent=2, default=str)
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
