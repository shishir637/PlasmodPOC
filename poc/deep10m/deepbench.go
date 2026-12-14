//go:build retrieval

// deepbench: DEEP-10M recall/throughput sweep against Plasmod's retrieval layer
// (retrievalplane.GlobalSegmentRetriever, the same path as src/cmd/benchmark -mode vector-only),
// with batches of 500 like the paper.
//
// One HNSW build, many search widths: every search path in cpp/retrieval/segment_index.cpp uses
// ef = max(2*topk, PLASMOD_HNSW_EF_SEARCH), and PLASMOD_HNSW_EF_SEARCH is read once per process.
// We therefore sweep ef by requesting k' = ef/2 results and scoring the first 10 (top-10 of a
// k'-search with ef = 2k' equals a top-10 search at that ef).
package main

import (
	"encoding/binary"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"sort"
	"strconv"
	"strings"
	"time"
	"unsafe"

	"plasmod/retrievalplane"
)

func loadFbin(path string, limit int) ([]float32, int, int) {
	data, err := os.ReadFile(path)
	if err != nil {
		panic(err)
	}
	n := int(binary.LittleEndian.Uint32(data[0:4]))
	dim := int(binary.LittleEndian.Uint32(data[4:8]))
	if limit > 0 && n > limit {
		n = limit
	}
	// zero-copy view of the little-endian float32 payload
	v := unsafe.Slice((*float32)(unsafe.Pointer(&data[8])), n*dim)
	return v, n, dim
}

func loadGT(path string, nq int) ([][]int64, int) {
	data, err := os.ReadFile(path)
	if err != nil {
		panic(err)
	}
	gnq := int(binary.LittleEndian.Uint32(data[0:4]))
	k := int(binary.LittleEndian.Uint32(data[4:8]))
	if gnq < nq {
		panic(fmt.Sprintf("gt has %d queries < %d", gnq, nq))
	}
	gt := make([][]int64, nq)
	for i := 0; i < nq; i++ {
		row := make([]int64, k)
		for j := 0; j < k; j++ {
			row[j] = int64(binary.LittleEndian.Uint32(data[8+4*(i*k+j):]))
		}
		gt[i] = row
	}
	return gt, k
}

func recallAt10(ids []int64, kq int, gt [][]int64) float64 {
	tot := 0.0
	for i := range gt {
		set := map[int64]bool{}
		for _, g := range gt[i][:10] {
			set[g] = true
		}
		hit := 0
		for _, id := range ids[i*kq : i*kq+10] {
			if set[id] {
				hit++
			}
		}
		tot += float64(hit) / 10
	}
	return tot / float64(len(gt))
}

func pct(s []float64, p float64) float64 {
	if len(s) == 0 {
		return 0
	}
	return s[int(float64(len(s)-1)*p)]
}

type Row struct {
	Ef            int     `json:"ef"`
	Kq            int     `json:"k_requested"`
	Plugin        int     `json:"plugin"`
	BatchSize     int     `json:"batch_size"`
	Recall        float64 `json:"recall_at_10"`
	BatchMs       float64 `json:"batch_ms"`
	BatchQPS      float64 `json:"batch_qps"`
	SerialQPS     float64 `json:"serial_qps"`
	SerialRecall  float64 `json:"serial_recall_at_10"`
	MeanMs        float64 `json:"mean_ms"`
	P50Ms         float64 `json:"p50_ms"`
	P95Ms         float64 `json:"p95_ms"`
	P99Ms         float64 `json:"p99_ms"`
	BatchFullQPS  float64 `json:"batch_all_in_one_qps"`
	Errors        int     `json:"errors"`
}

func main() {
	base := flag.String("base", "/data/base.10M.fbin", "")
	query := flag.String("query", "/data/query.public.10K.fbin", "")
	gtPath := flag.String("gt", "/data/gt_10M_k10.ibin", "")
	nIdx := flag.Int("n", 0, "vectors to index (0 = all)")
	nq := flag.Int("queries", 10000, "")
	bs := flag.Int("batch-size", 500, "")
	efs := flag.String("efs", "20,96,112,128,144,160,192,256", "ef values; 20 => plain top-10 search at the env ef (sanity check vs earlier run)")
	plugins := flag.String("plugins", "0,1", "batch plugins to test: 0=NONE, 1=L2_NORM_SORT")
	out := flag.String("out", "/work/results_deep_sweep.json", "")
	flag.Parse()

	t0 := time.Now()
	bv, n, dim := loadFbin(*base, *nIdx)
	qv, qn, _ := loadFbin(*query, *nq)
	gt, _ := loadGT(*gtPath, qn)
	fmt.Fprintf(os.Stderr, "loaded base=%d dim=%d queries=%d in %.1fs\n", n, dim, qn, time.Since(t0).Seconds())

	seg := "deep10m_sweep"
	tb := time.Now()
	if err := retrievalplane.GlobalSegmentRetriever.BuildSegment(seg, bv, n, dim); err != nil {
		panic(err)
	}
	buildMs := float64(time.Since(tb).Microseconds()) / 1000
	fmt.Fprintf(os.Stderr, "build %.0f ms\n", buildMs)

	envEf := 96
	if s := os.Getenv("PLASMOD_HNSW_EF_SEARCH"); s != "" {
		envEf, _ = strconv.Atoi(s)
	}
	var rows []Row
	save := func() {
		b, _ := json.MarshalIndent(map[string]any{
			"dataset": "DEEP-10M", "n_indexed": n, "dim": dim, "n_queries": qn, "build_ms": buildMs,
			"env_ef_search": envEf, "note": "ef = max(2*k_requested, env_ef_search); recall scored on first 10",
			"rows": rows}, "", "  ")
		os.WriteFile(*out, b, 0o644)
	}
	for _, es := range strings.Split(*efs, ",") {
		ef, _ := strconv.Atoi(strings.TrimSpace(es))
		kq := ef / 2
		if kq < 10 {
			kq = 10
		}
		effEf := 2 * kq
		if envEf > effEf {
			effEf = envEf
		}
		for _, ps := range strings.Split(*plugins, ",") {
			pl, _ := strconv.Atoi(strings.TrimSpace(ps))
			if err := retrievalplane.SetBatchPlugin(retrievalplane.BatchPluginMode(pl)); err != nil {
				panic(err)
			}
			r := Row{Ef: effEf, Kq: kq, Plugin: pl, BatchSize: *bs}
			_, _, _ = retrievalplane.GlobalSegmentRetriever.Search(seg, qv[:dim*(*bs)], *bs, kq) // warm-up
			ids := make([]int64, qn*kq)
			tq := time.Now()
			for s := 0; s < qn; s += *bs {
				e := s + *bs
				if e > qn {
					e = qn
				}
				got, _, err := retrievalplane.GlobalSegmentRetriever.Search(seg, qv[s*dim:e*dim], e-s, kq)
				if err != nil {
					r.Errors++
					continue
				}
				copy(ids[s*kq:e*kq], got)
			}
			r.BatchMs = float64(time.Since(tq).Microseconds()) / 1000
			r.BatchQPS = float64(qn) / (r.BatchMs / 1000)
			r.Recall = recallAt10(ids, kq, gt)

			tf := time.Now()
			_, _, _ = retrievalplane.GlobalSegmentRetriever.Search(seg, qv[:qn*dim], qn, kq)
			r.BatchFullQPS = float64(qn) / time.Since(tf).Seconds()

			if pl == 0 { // serial path does not use the batch plugin; measure once per ef
				lat := make([]float64, qn)
				sids := make([]int64, qn*kq)
				for i := 0; i < qn; i++ {
					st := time.Now()
					got, _, _ := retrievalplane.GlobalSegmentRetriever.Search(seg, qv[i*dim:(i+1)*dim], 1, kq)
					lat[i] = float64(time.Since(st).Nanoseconds()) / 1e6
					copy(sids[i*kq:(i+1)*kq], got)
				}
				tot := 0.0
				for _, l := range lat {
					tot += l
				}
				r.SerialQPS = float64(qn) / (tot / 1000)
				r.MeanMs = tot / float64(qn)
				sort.Float64s(lat)
				r.P50Ms, r.P95Ms, r.P99Ms = pct(lat, .5), pct(lat, .95), pct(lat, .99)
				r.SerialRecall = recallAt10(sids, kq, gt)
			}
			rows = append(rows, r)
			save()
			fmt.Fprintf(os.Stderr, "ef=%d plugin=%d recall@10=%.4f batch500_qps=%.0f all_in_one_qps=%.0f serial_qps=%.0f mean=%.3fms\n",
				effEf, pl, r.Recall, r.BatchQPS, r.BatchFullQPS, r.SerialQPS, r.MeanMs)
		}
	}
	save()
	fmt.Fprintln(os.Stderr, "SWEEP DONE")
}
