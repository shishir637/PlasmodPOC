# Scene content for "Plasmod, explained" (INI8 Labs POC video).
# Each element with class "r" is revealed in DOM order; narration drives scene length.

SCENES = [
# ---------------------------------------------------------------- 1 title
dict(id="s01_title", narration=(
"This is Plasmod, explained. Plasmod is a research database built for AI agents. "
"It turns everything an agent does into memory, state and evidence that the agent can query later. "
"We read the paper, rebuilt the system on a laptop, and reran its retrieval benchmarks."),
html="""
<div class="label r">RESEARCH EXPLAINER · ARXIV 2612.07772 · 2026</div>
<div style="display:flex;gap:56px;margin-top:150px">
  <div style="flex:1.25">
    <div class="hero r">Plasmod</div>
    <div class="sub r">An agent-native database for event-derived memory, state and evidence.</div>
    <div class="card side r" style="margin-top:44px"><div class="k">THE PROBLEM</div>
      <div class="v">Agents keep memory, state and artifacts in stores that don't share one set of rules.</div></div>
    <div class="card side r" style="margin-top:22px"><div class="k">OUR POC</div>
      <div class="v">We rebuilt Plasmod on a laptop and reran the paper's retrieval benchmarks.</div></div>
  </div>
  <div style="flex:1;padding-top:40px">
    <div class="card paper r"><div class="meta">arXiv:2612.07772 · 2026</div>
      <div class="ptitle">Plasmod: An Agent-Native Database for Event-Derived Memory, State, and Evidence</div>
      <div class="line"></div><div class="line" style="width:88%"></div><div class="line" style="width:94%"></div><div class="line" style="width:70%"></div>
    </div>
  </div>
</div>"""),

# ---------------------------------------------------------------- 2 problem
dict(id="s02_problem", narration=(
"A long-running agent has to recall what it learned, track its current task, and keep the files and results it produced. "
"Vector databases are good at similarity search, but they leave versions, state and relationships to the application. "
"So the hard coordination work falls on the developer."),
html="""
<div class="label r">01 · THE PROBLEM</div>
<div class="title r">Long-running agents need more than a vector store.</div>
<div class="grid3" style="margin-top:70px">
  <div class="card tile r"><div class="big">M</div><div class="tt">Memory</div><div class="v">What the agent learned and can recall</div></div>
  <div class="card tile r"><div class="big">S</div><div class="tt">Agent state</div><div class="v">Plans, task progress, budgets, beliefs</div></div>
  <div class="card tile r"><div class="big">A</div><div class="tt">Artifacts &amp; relations</div><div class="v">Files and tool outputs, and how they connect</div></div>
</div>
<div class="take r" style="margin-top:64px"><span class="tk">THE GAP</span>
Vector and hybrid stores do similarity search well, but leave versions, state and relationships to application code.</div>"""),

# ---------------------------------------------------------------- 3 idea
dict(id="s03_idea", narration=(
"Plasmod records every agent action as an event in an ordered log. "
"From each event it derives typed objects: memories, agent states and artifacts. "
"Each object keeps a stable identity, a version history, and links back to the events that created it."),
html="""
<div class="label r">02 · THE IDEA</div>
<div class="title r">Every agent action becomes typed, versioned state.</div>
<div style="display:flex;align-items:center;gap:36px;margin-top:90px">
  <div class="card step r" style="flex:1"><div class="k">EVENT LOG</div><div class="tt">Ordered, causal history</div>
    <div class="v">Observations, tool calls, results, messages</div></div>
  <div class="arrow r">→</div>
  <div style="flex:1.1;display:flex;flex-direction:column;gap:16px">
    <div class="chip r c1">Memory</div><div class="chip r c2">Agent State</div><div class="chip r c3">Artifact</div>
  </div>
  <div class="arrow r">→</div>
  <div class="card step r" style="flex:1"><div class="k">EVERY OBJECT KEEPS</div><div class="tt">Identity · versions · sources</div>
    <div class="v">Linked back to the events that created it</div></div>
</div>"""),

# ---------------------------------------------------------------- 4 architecture
dict(id="s04_arch", narration=(
"The design splits the database into two planes. "
"The canonical plane holds the event log, objects, versions and relations, and is the source of truth. "
"The retrieval plane holds vector and keyword indexes, which can be rebuilt at any time. "
"A query retrieves candidates from the indexes, hydrates them against the true state, and returns them with their evidence."),
html="""
<div class="label r">03 · ARCHITECTURE</div>
<div class="title r">Two planes: one for truth, one for search.</div>
<div style="display:flex;gap:32px;margin-top:64px">
  <div class="card plane r" style="flex:1;background:#1E3A8A;color:#fff"><div class="k" style="color:#BFD3FF">CANONICAL STATE PLANE</div>
    <div class="tt" style="color:#fff">The source of truth</div><div class="v" style="color:#DCE6FF">Event log, typed objects, versions and relations</div></div>
  <div class="card plane r" style="flex:1"><div class="k">RETRIEVAL PROJECTION PLANE</div>
    <div class="tt">Rebuildable copies</div><div class="v">Dense, sparse and keyword indexes that point to candidates</div></div>
</div>
<div style="display:flex;gap:24px;margin-top:40px;align-items:center">
  <div class="card mini r"><span class="n">1</span>Retrieve candidates</div><div class="arrow sm r">→</div>
  <div class="card mini r"><span class="n">2</span>Hydrate from canonical state</div><div class="arrow sm r">→</div>
  <div class="card mini r"><span class="n">3</span>Return with evidence</div>
</div>"""),

# ---------------------------------------------------------------- 5 paper results
dict(id="s05_paper", narration=(
"In the paper, Plasmod is fast. "
"On NFCorpus it reports up to seventy-seven thousand batch queries per second. "
"On ten million DEEP vectors, it claims five point three six times the batch throughput of the best baseline, at matched recall. "
"And it ingests agent records seven to eleven times faster than a distributed vector database."),
html="""
<div class="label r">04 · THE PAPER'S RESULTS</div>
<div class="title r">The paper reports large speed gains.</div>
<div class="grid3" style="margin-top:80px">
  <div class="card stat r"><div class="k">NFCORPUS · TABLE 1</div><div class="num">77,180</div><div class="v">batch queries per second (HNSW), recall 0.982</div></div>
  <div class="card stat r"><div class="k">DEEP-10M · 10M VECTORS</div><div class="num">5.36×</div><div class="v">batch QPS over System-A at recall 0.954 (23,367 vs 4,361)</div></div>
  <div class="card stat r"><div class="k">AGENT-NATIVE INGEST</div><div class="num">7.5–10.9×</div><div class="v">more writes per second than System-D (841 vs 77 for observations)</div></div>
</div>
<div class="foot r">Source: Plasmod paper, Table 1, Section 7.1 and Figure 7. Baselines are anonymized in the paper.</div>"""),

# ---------------------------------------------------------------- 6 POC setup
dict(id="s06_setup", narration=(
"For our proof of concept, we built Plasmod from its public repository, including its native vector library, "
"and ran it in Docker on a twenty-two core laptop. "
"We tested the paper's two retrieval benchmarks: NFCorpus, with four index types, and DEEP, with ten million vectors."),
html="""
<div class="label r">OUR POC · 1 OF 3 · SETUP</div>
<div class="title r">We rebuilt Plasmod and reran its retrieval tests.</div>
<div class="grid2" style="margin-top:64px">
  <div class="card row r"><div class="k">BUILD</div><div class="v">Plasmod full build with its native C++ vector library, in Docker on a 22-core laptop</div></div>
  <div class="card row r"><div class="k">METHOD</div><div class="v">Repository defaults; on DEEP-10M, search width tuned to the paper's recall. Recall vs exact search</div></div>
  <div class="card row r"><div class="k">NFCORPUS</div><div class="v">3,633 documents · 3,237 queries · HNSW, IVF-FLAT, IVF-PQ, IVF-SQ8</div></div>
  <div class="card row r"><div class="k">DEEP-10M</div><div class="v">10 million vectors · 10,000 queries · official ground truth</div></div>
</div>"""),

# ---------------------------------------------------------------- 7 NFCorpus
dict(id="s07_nfc", narration=(
"On NFCorpus, recall matches the paper. Three of four index types land within four thousandths of the reported value. "
"Speed depended on how we talked to the server. Through the JSON API we got about two thousand batch queries per second. "
"Through Plasmod's binary interface, batch throughput rose to between fourteen and twenty-six thousand, "
"and single-query latency matched the paper, at about point two milliseconds for HNSW."),
html="""
<div class="label r">OUR POC · 2 OF 3 · NFCORPUS</div>
<div class="title r">Recall matches the paper; speed depends on transport.</div>
<div style="display:flex;gap:40px;margin-top:44px">
  <div class="card r" style="flex:1.05;padding:30px 34px">
    <div class="k">RECALL@10 · PAPER VS OUR POC</div>
    <div class="legend"><span class="sw o"></span>Paper <span class="sw b"></span>Our POC</div>
    BARS_RECALL
  </div>
  <div style="flex:1;display:flex;flex-direction:column;gap:22px">
    <div class="card stat2 r"><div class="num">0.20 ms</div><div class="v">HNSW per-query latency (paper: 0.21 ms)</div></div>
    <div class="card stat2 r"><div class="num">14k–26k</div><div class="v">batch QPS over binary RPC (paper: 30k–77k; JSON API: about 2k)</div></div>
  </div>
</div>
<div class="take r" style="margin-top:34px"><span class="tk">OUR TAKE</span>Index quality reproduces; most of the speed gap is transport, not the engine.</div>"""),

# ---------------------------------------------------------------- 8 DEEP
dict(id="s08_deep", narration=(
"At ten million vectors, we tuned the search width to match the paper's recall, and sent queries in batches of five hundred. "
"At a recall of point nine five nine, Plasmod handled about fifteen thousand seven hundred batch queries per second, "
"two thirds of the paper's twenty-three thousand four hundred. "
"Single queries ran at about twenty-one hundred per second, under half of the paper's figure. "
"Plasmod's query reordering, L2 norm sort, added up to thirty-nine percent in batches."),
html="""
<div class="label r">OUR POC · 3 OF 3 · DEEP-10M</div>
<div class="title r">At 10M vectors: two-thirds of the paper's batch speed.</div>
<div style="display:flex;gap:40px;margin-top:40px">
  <div class="card r" style="flex:1.2;padding:30px 34px">
    <div class="k">QUERIES PER SECOND AT MATCHED RECALL</div>
    <div class="legend"><span class="sw o"></span>Paper <span class="sw b"></span>Our POC</div>
    BARS_DEEP
  </div>
  <div style="flex:1;display:flex;flex-direction:column;gap:22px">
    <div class="card stat2 r"><div class="num">15,674</div><div class="v">batch QPS at recall 0.959 (paper: 23,367 at 0.954)</div></div>
    <div class="card stat2 r"><div class="num">2,130</div><div class="v">serial QPS (paper: 4,661)</div></div>
  </div>
</div>
<div class="take r" style="margin-top:34px"><span class="tk">OUR TAKE</span>Same index quality; on a laptop, batch speed is 67% of the paper's and serial 46%.</div>
<div class="foot r">Our run: ef 128, batches of 500, L2NormSort on. Paper: batches of 500, recall-matched sweep.</div>"""),

# ---------------------------------------------------------------- 9 takeaway
dict(id="s09_takeaway", narration=(
"So what did we learn? Plasmod's retrieval quality reproduces on both benchmarks, "
"and on the smaller corpus its single-query speed matches the paper. "
"At ten million vectors and matched recall, it reached two thirds of the paper's batch throughput, "
"and under half its single-query speed, on a laptop. "
"The speed claims depend heavily on hardware, transport and tuning."),
html="""
<div class="label r">WHAT WE LEARNED</div>
<div class="title r">Accuracy reproduces; the speed claims depend on the setup.</div>
<div style="display:flex;flex-direction:column;gap:22px;margin-top:64px">
  <div class="card check r"><span class="ic ok">✓</span><div><div class="tt">Recall reproduces on both benchmarks</div><div class="v">NFCorpus within 0.004 on three of four indexes · DEEP-10M 0.959 at the paper's 0.954 point</div></div></div>
  <div class="card check r"><span class="ic ok">✓</span><div><div class="tt">Per-query latency matches on NFCorpus</div><div class="v">HNSW 0.20 ms vs 0.21 ms, using Plasmod's binary interface</div></div></div>
  <div class="card check r"><span class="ic mid">≈</span><div><div class="tt">10M-vector speed comes close, but falls short</div><div class="v">15,674 vs 23,367 batch QPS (67%) · 2,130 vs 4,661 serial (46%) at matched recall</div></div></div>
</div>"""),

# ---------------------------------------------------------------- 10 outro
dict(id="s10_outro", narration="That was Plasmod, explained.", tail=2.2,
html="""
<div class="center">
  <div class="r" style="font-size:34px;color:#2563EB;font-weight:500">Plasmod, explained.</div>
  <img class="r" src="LOGO_BIG" style="width:400px;margin:40px auto 46px;display:block">
  <div class="r" style="font-size:52px;font-weight:800;color:#0B1530">Judge a database by what it does on your hardware.</div>
  <div class="r" style="font-size:30px;color:#64748B;margin-top:24px">Based on Plasmod · arXiv 2612.07772 · 2026</div>
</div>"""),
]
