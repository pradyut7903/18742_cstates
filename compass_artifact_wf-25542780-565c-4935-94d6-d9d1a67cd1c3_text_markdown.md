# Adversarial workload traces that break the Linux menu governor

The Linux CPU idle menu governor—which predicts idle duration from just 8 recent samples with outlier rejection and an exponentially decayed correction factor—is demonstrably brittle against real-world workloads. **At least 30 open-source trace datasets** naturally exhibit the bimodal distributions, rapid regime switches, and correlated multi-core patterns that defeat its heuristics. Even after a decade of patches, the menu governor achieves only **~53% prediction accuracy within 2× of actual idle duration**, and the academic literature now documents specific "idle virus" patterns that lock cores into shallow C-states indefinitely, wasting 30–40% more power. Below is a comprehensive catalog of adversarial datasets organized by workload domain, followed by the research specifically targeting governor weaknesses.

---

## BurstGPT is a near-ideal adversarial dataset

**BurstGPT** (https://github.com/HPMLL/BurstGPT, CC-BY-4.0) contains **10.3 million traces** spanning 213 days from a regional Azure OpenAI GPT service with 3,000+ users. Published at KDD '25 (arXiv:2401.17644), it ships as six CSV files totaling ~400 MB via GitHub Releases v1.2, with fields including timestamp, session ID, elapsed time, model type, and token counts.

The dataset is adversarial to the menu governor on every known vulnerability axis. **Gamma-distributed inter-arrival times** have shape (α) and rate (β) parameters that shift every ~20 minutes during working hours—faster than the correction factor's exponential decay (DECAY=4) can adapt. The workload is **strongly bimodal**: conversation traffic follows diurnal/weekly periodicity with human-paced arrivals (~0.019 RPS for ChatGPT), while API traffic is aperiodic and bursty (~0.21 RPS) with high variance in daily volumes. When both modes coexist on one server, the menu governor's 8-sample window with outlier rejection will systematically discard whichever mode is less frequent, misclassifying it as outlier noise. Response token distributions are themselves bimodal (documented in the paper), and the "burstiness doubling" analysis shows request load can double within a single 5-minute window—a textbook ramp-then-cliff pattern. LLM inference's multi-core prefill phase creates correlated wake-ups across cores that independent per-core prediction cannot anticipate.

**To use it:** Extract inter-arrival times from timestamps, partition by API vs. conversation log type, and replay the resulting idle-duration sequence through a menu governor simulator. The 20-minute regime shifts provide a controlled knob for measuring correction factor lag.

---

## LLM serving traces offer the richest modern adversarial workloads

Beyond BurstGPT, several production-scale LLM inference datasets are now publicly available, each adversarial in distinct ways.

**Azure LLM Inference Traces** (https://github.com/Azure/AzurePublicDataset, CC-BY) include three datasets: a 1-day trace from November 2023 (used in Splitwise, ISCA '24), a 1-week trace from May 2024 (DynamoLLM, HPCA '25), and a 1-week multimodal trace from October 2024 (ModServe, SoCC '25). The Splitwise characterization reveals that every single LLM request internally splits into a **compute-intensive prefill phase** and a **memory-bound decode phase**, creating bimodal CPU utilization *within* each request. The coding service traces show long inputs with short outputs; conversation traces show the opposite—meaning the two services produce different idle-time signatures on shared hardware.

**ServeGen** (https://github.com/alibaba/ServeGen, arXiv:2505.09999) is built on billions of requests from Alibaba's production LLM clusters over four months. It models per-client burstiness through individual CDFs, capturing that different clients have different coefficient-of-variation values, rates, and length distributions. The paper shows that naive workload generation misses **50% of actual production load**, implying real LLM workloads have far more extreme burstiness than synthetic Poisson models. Reasoning models like DeepSeek-R1 produce very long "thinking" compute bursts followed by extended idle, then short output bursts—a classic ramp-then-cliff.

**WildChat** (https://huggingface.co/datasets/allenai/WildChat-4.8M, ODC-BY) provides 4.8 million timestamped conversations from 68+ languages. Global timezone mixing means overlapping diurnal peaks create a workload that never truly goes quiet but fluctuates unpredictably. The model split—25.5% GPT-4 (heavy compute) vs. 74.5% GPT-3.5 (lighter)—produces bimodal compute distributions. **LMSYS-Chat-1M** (https://huggingface.co/datasets/lmsys/lmsys-chat-1m) adds multi-model diversity across 25 LLMs with "battle mode" sending requests to two models simultaneously, creating correlated multi-core activation. **ShareGPT** (https://huggingface.co/datasets/RyokoAI/ShareGPT52K) is the standard vLLM benchmark workload with Zipf-distributed prompt lengths but lacks timestamps—it must be paired with an arrival-time generator.

---

## Cloud and serverless traces exhibit extreme idle-time multimodality

The **Huawei Cloud Serverless Traces** (https://github.com/sir-lab/data-release) are perhaps the single most valuable dataset for menu governor testing. Published at SoCC 2023 and EuroSys 2025, they contain **1.4 trillion function requests** at **per-second granularity** over 235 days—exactly the timescale the menu governor operates at. The invocation frequency range spans **9 orders of magnitude** (some functions execute over 1 billion times/day; others are nearly dormant). The papers explicitly characterize burstiness at different timescales and document cold-start distributions spanning 2–4 orders of magnitude with very long tails. Individual functions show sharp diurnal transitions rather than gradual ramps, creating rapid regime switches.

**Microsoft Azure Functions Traces** are available in two versions. **MAF1** (AzureFunctionsDataset2019, https://github.com/Azure/AzurePublicDataset) covers 14 days from July 2019 with per-minute invocation counts, documented in the "Serverless in the Wild" paper (USENIX ATC 2020). Invocation frequencies span **8 orders of magnitude**, and coefficient of variation ranges from CV=0 for timer-triggered functions to CV≫1 for event-driven bursts. Only 2.2% of functions are event-triggered, but they generate 24.7% of all invocations in massive spikes. Keep-alive policies create a natural ramp-then-cliff: idle times increase gradually during warm periods, then cliff when containers are evicted. **MAF2** (2021, SOSP '21 "Faster and Cheaper Serverless Computing") adds per-invocation timestamps and documents Harvest VM CPU changes with a mean interval of 17.8 hours but 30% shorter than 10 minutes—random, unpredictable resource fluctuations causing correlated multi-core interference.

**Google Borg/Cluster Traces** (https://github.com/google/cluster-data) are available in three generations. The 2019 version covers 8 Borg cells worldwide (~2.4 TiB compressed via Google Cloud Storage or BigQuery) with 5-minute CPU usage histograms. The workload mix of latency-sensitive production tasks (priority 9–11) with batch jobs (priority 0–1) creates bimodal idle distributions, and priority-based preemption causes sudden CPU idle changes—correlated multi-core interference from aggressive bin-packing. The 2011 version (41 GB compressed) includes random 1-second CPU samples.

**Alibaba Cluster Traces** (https://github.com/alibaba/clusterdata) provide the strongest colocation interference data. The **v2018 trace** (~48 GB compressed, 280 GB uncompressed) covers 4,000 machines over 8 days with online services (Sigma scheduler) and batch workloads (Fuxi scheduler) colocated on the same hardware. DAG-structured batch workloads create cascading wake patterns. The **v2021 microservices trace** covers 20,000+ microservices on 10,000+ bare-metal nodes with call-graph data—cascading microservice calls create correlated idle-to-active transitions across multiple cores simultaneously. The **v2017 trace** uniquely includes cpuset allocation data showing which specific CPUs are assigned to each service, directly modeling multi-core idle correlation.

**Twitter Cache Traces** (https://github.com/twitter/cache-trace, ~2.8 TB compressed at ftp://ftp.pdl.cmu.edu/pub/datasets/twemcacheWorkload/) provide one week from March 2020 across 54 in-memory caching clusters with per-request timestamps. Zipf-distributed key popularity creates intense bursts on specific cores; mixed TTL patterns produce bimodal idle times.

---

## Classic web and batch traces provide controlled adversarial patterns

**WorldCup98** (https://ita.ee.lbl.gov/html/contrib/WorldCup.html, also on Zenodo) is the gold standard for ramp-then-cliff patterns: **1.35 billion requests** over 88 days where traffic grew ~100× from pre-tournament to peak match days, with sub-minute goal-event spikes of 10–100× normal. Between matches, servers sit nearly idle; during matches, they saturate—creating extreme bimodal idle distributions. All 33 web servers experience correlated load spikes during the same events.

**SWIM** (https://github.com/SWIMProjectUCB/SWIM) contains real Facebook MapReduce workload traces (FB-2009: 600-machine cluster, ~1M jobs over 6 months) in TSV format. MapReduce workloads show extreme burstiness with task-time per hour varying by orders of magnitude, and map→shuffle→reduce phase transitions create distinct CPU activity patterns with barrier-synchronization cliffs.

**Wikipedia Pageview Dumps** (https://dumps.wikimedia.org/other/pageview_complete/) provide billions of pageviews from December 2007 to present with hourly granularity. Breaking-news events create massive sudden traffic spikes that decay over hours; election seasons and sporting events produce week-long ramps followed by cliffs.

---

## Network and storage traces map directly to CPU idle distributions

**MAWI Working Group Traffic Archive** (https://mawi.wide.ad.jp/mawi/) provides freely downloadable daily 15-minute pcap traces since 2006 from the WIDE backbone transit link. Self-similar traffic with Hurst parameter ~0.7–0.9 means burstiness persists across multiple timescales. MAWILab provides anomaly labels for DDoS attacks and scans that cause sudden traffic regime changes.

**CAIDA Anonymized Internet Traces** (https://www.caida.org/catalog/datasets/passive_dataset/, requires AUP) offer nanosecond-precision pcap captures from commercial backbone links (172–198 GB per one-hour trace). Heavy-tailed inter-arrival distributions with long-range dependence create rapid regime switches between dense packet bursts and lulls—directly mapping to CPU idle durations between interrupt processing.

The **IMC 2010 Data Center Traces** from Benson et al. (https://pages.cs.wisc.edu/~tbenson/IMC10_Data.html) are perhaps the most directly adversarial network dataset: the paper explicitly documents **ON/OFF patterns** at both 15ms and 100ms granularities, with heavy-tailed inter-arrival times within ON periods. ON periods map to rapid short CPU idles; OFF periods to long idles; the transition is the exact cliff the menu governor's 8-sample window cannot predict.

**Facebook Data Center Packet Traces** (request via networkanalytics@fb.com, CC-BY-NC) document bimodal packet sizes in Hadoop traffic—nearly all packets are either MTU-length or TCP ACKs—creating bimodal inter-arrival times. Frontend, Database, and Hadoop clusters exhibit radically different traffic regimes, so mixed-workload servers experience rapid regime switches.

For storage, the **MSR Cambridge Block I/O Traces** (http://iotta.snia.org/traces/block-io/388, free SNIA license) contain one week of block-level I/O from 13 Microsoft Research servers. Exchange workloads show **45% of idle periods under 15ms but a tail extending beyond 1 second**—explicitly bimodal. The **TraceTracker Reconstructed Traces** (https://trace.camelab.org/2016/03/01/flash.html) are especially valuable because they provide **pre-computed inter-arrival times and idle-time estimates** across 577 traces from FIU, MSR Cambridge, and Microsoft Production Server workloads—these can be fed directly into a menu governor simulator without additional processing.

**Alibaba Block Storage Traces** (https://github.com/alibaba/block-traces, 181 GB compressed) cover 31 days from 1,000 virtual disks in production. Multi-tenant VM multiplexing creates a superposition of independent I/O streams producing complex multi-modal idle distributions. The **SNIA IOTTA Repository** (https://iotta.snia.org/traces/block-io) aggregates additional traces including Baleen (CMU, FAST '24), YCSB RocksDB SSD, Systor '17 VDI traces, and FIU developer workstation traces where compilation bursts interspersed with editing pauses create classic bimodal idle distributions.

---

## HPC traces feature documented flurries and synchronized phase switches

The **Parallel Workloads Archive** (https://www.cs.huji.ac.il/labs/parallel/workload/logs.html) hosts dozens of HPC job traces in Standard Workload Format (SWF). Several traces contain documented "flurries"—single users submitting thousands of small jobs in short periods—that are devastating for the menu governor. The **HPC2N Seth** trace is the most extreme: user 2 submitted 57.8% of all 305,178 jobs, creating burst patterns that alternate with quiet periods. **CEA Curie** (80,640 Intel cores) has identified flurries from users 288 and 553 alongside hybrid CPU/GPU partitions with very different utilization profiles. **MetaCentrum** (2009–2023 versions) covers multi-cluster scheduling across 19–30 heterogeneous Linux clusters with jobs spanning multiple clusters, creating correlated idle patterns across different hardware.

The **LANL Mustang and Trinity traces** (https://www.pdl.cmu.edu/ATLAS/) are particularly interesting because tightly-coupled scientific simulations synchronize all cores on allocated nodes, and periodic checkpointing every few hours creates highly regular compute→I/O→compute cycles. Hard runtime limits cause abrupt job terminations creating sudden core idle events (cliff patterns), and node failures cause immediate job termination with checkpoint restart on different nodes—sudden idle-to-busy transitions on new hardware.

---

## Academic research has mapped the menu governor's failure modes precisely

The most important paper is **"Powernightmares: The Challenge of Efficiently Using Sleep States on Multi-core Systems"** (Ilsche et al., TU Dresden, Euro-Par 2017 Workshops). The authors identified an **"idle virus" pattern**: repeated short task bursts cause the 8-entry history window to fill with short intervals, and on tickless kernels, no periodic interrupt arrives to correct the misprediction. Idle power consumption spiked from **74W to 105W** on Intel systems due to this single failure mode. Intel's Len Brown reproduced it, commenting that "maybe the outlier rejection heuristic isn't such a great heuristic." On multi-core systems, a single badly-predicting core can prevent the entire package from entering deeper C-states.

**"Yawn: A CPU Idle-state Governor for Datacenter Applications"** (Sharafzadeh et al., ACM APSys 2019, https://www.cs.jhu.edu/~erfan/files/yawn.pdf) demonstrated that the menu governor **completely ignores network I/O patterns**, relying only on disk I/O correction factors—a critical blind spot for datacenter workloads. Yawn's online ML approach reduced **99th-percentile Memcached latency by 40%** compared to menu.

Rafael Wysocki's 2018 critique on LWN (https://lwn.net/Articles/775618/) identified three fundamental design flaws: the menu governor uses all interrupts for prediction but already knows when the next timer fires (timer correlation failure); using I/O waiter count as a correction is wrong (I/O wait has no impact on available idle modes); and pattern detection considers values too large to matter. Wysocki concluded it was better to build a new governor (TEO) than to fix menu.

Arjan van de Ven's 2010 benchmarks (https://lwn.net/Articles/386990/) on 69,854 samples showed that even after his improvements, only **34.1% of predictions were within 1.5×** and **52.9% within 2×** of actual idle duration—demonstrating a fundamental heuristic ceiling. IBM's Pratik Sampat (OSPM 2020, https://community.ibm.com/community/user/blogs/pratik-sampat1/2021/03/05/weighted-idle-governor) tested increasing the history buffer from 8 to 128 entries and found **it did not improve accuracy**, concluding that "an average is not a good model of the distribution of sleep times."

Multiple papers propose ML-based replacements. Pattanayak and Thangaraju (IEEE CONECCT 2019) model idle selection as a Markov Decision Process solved with SARSA reinforcement learning. Diao and Song (Intel, ~2008) achieved **12% additional CPU power savings** over the menu governor using table-based ML prediction. Palmur et al. (Stony Brook) proposed HMM-based prediction in user space. Puchalski's ml-idle project (https://github.com/mrkajetanp/ml-idle) implements ML-based governors directly in the kernel.

---

## Tools and benchmarks for governor evaluation

Several purpose-built tools exist for testing cpuidle governors against adversarial workloads:

- **idlestat** (https://github.com/scheduler-tools/idlestat, Linaro): Uses kernel FTRACE to capture C-state transitions, reporting total/average/min/max time per state per CPU. Supports energy model files and comparison mode across kernel versions.
- **turbostat** (Linux kernel tools): Reports C-state residency, "above" counts (governor should have selected deeper), and "below" counts (should have selected shallower) from sysfs.
- **Pseudo cpuidle driver** (https://lwn.net/Articles/820870/, Abhishek Goel): A loadable kernel module that emulates idle states via busy-wait loops, enabling direct governor comparison without hardware variance.
- **rt-app** (https://github.com/Arm-software/workload-automation): JSON-configurable workload generator that can create specific idle patterns with controlled duty cycles—useful for synthesizing bimodal and burst patterns from trace data.
- **schbench**: Measures wakeup latency distribution, directly revealing C-state exit latency impact. With C-states enabled, 99th-percentile latency reaches ~506μs vs. ~12μs with C-states disabled.

---

## Conclusion: a structured approach to adversarial testing

The most actionable path combines three trace categories. **For per-second idle-time sequences**, the Huawei serverless traces and TraceTracker pre-computed idle times can be fed directly into a menu governor simulator. **For bimodal stress testing**, BurstGPT's API-vs-conversation split and the IMC 2010 datacenter ON/OFF patterns create the purest two-mode distributions. **For correlated multi-core interference**, the Alibaba v2018 colocation traces with cpuset data and the LANL HPC traces with synchronized checkpoint I/O provide ground truth.

The TEO governor (merged Linux 5.1) addresses several menu weaknesses—eliminating correction factor inertia, I/O waiter misuse, and timer/non-timer confusion—but does not solve multi-core package-level interference or network I/O blindness. Christian Loehle's 2024 TEO patches showed **4,597–4,756 IOPS vs. menu's 2,571–2,917** on ARM I/O workloads, confirming that the menu governor's fundamental heuristic approach remains outperformed. The datasets cataloged here provide the empirical foundation to quantify exactly how much, and under what conditions, the menu governor fails.