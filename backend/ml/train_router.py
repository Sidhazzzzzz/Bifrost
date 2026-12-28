"""Train and export the Bifrost v2 ONNX complexity router.

Usage (from backend/ with optional ml dependencies installed):
    pip install -e ".[ml]"
    python ml/train_router.py

Outputs:
    backend/app/ml/router.onnx
    backend/app/ml/router_meta.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.pipeline.embedder import EMBEDDING_DIM, MODEL_NAME, _hash_embed  # noqa: E402
from app.pipeline.router import (  # noqa: E402
    ESCALATION_MARGIN,
    FEATURE_VERSION,
    PROFILE_THRESHOLDS,
    STRUCTURAL_FEATURE_NAMES,
    TOTAL_FEATURE_DIM,
    build_feature_vector,
)

DEFAULT_OUTPUT_DIR = BACKEND_ROOT / "app" / "ml"
SEED = 42
MAX_ONNX_BYTES = 5 * 1024 * 1024


def _msg(text: str) -> list[dict[str, str]]:
    return [{"role": "user", "content": text}]


def _multi_turn(u1: str, a1: str, u2: str) -> list[dict[str, str]]:
    return [
        {"role": "user", "content": u1},
        {"role": "assistant", "content": a1},
        {"role": "user", "content": u2},
    ]


def build_dataset() -> tuple[list[list[dict[str, str]]], list[int], list[str]]:
    """Build a balanced, diverse 480-sample dataset (240 fast, 240 frontier)."""
    samples: list[tuple[list[dict[str, str]], int, str]] = []

    # ---- SIMPLE / FAST (label 0): 5 categories x 48 samples = 240 ----
    qa_pairs = [
        ("capital of France", "Paris"),
        ("capital of Japan", "Tokyo"),
        ("capital of Canada", "Ottawa"),
        ("capital of Brazil", "Brasilia"),
        ("capital of Australia", "Canberra"),
        ("chemical symbol for gold", "Au"),
        ("chemical symbol for iron", "Fe"),
        ("chemical symbol for sodium", "Na"),
        ("freezing point of water in Celsius", "0"),
        ("boiling point of water in Fahrenheit", "212"),
        ("number of continents on Earth", "7"),
        ("number of planets in the solar system", "8"),
        ("speed of light in vacuum rounded", "3e8"),
        ("who wrote Hamlet", "Shakespeare"),
        ("who wrote Pride and Prejudice", "Austen"),
        ("who painted the Mona Lisa", "da Vinci"),
    ]
    qa_templates = [
        "What is the {topic}?",
        "Quick question: tell me the {topic} in one sentence.",
        "Can you remind me what the {topic} is?",
    ]
    for topic, _ in qa_pairs:
        for tmpl in qa_templates:
            samples.append((_msg(tmpl.format(topic=topic)), 0, "qa"))

    summary_texts = [
        "Team sync moved from 10am to 2pm Thursday because Sara is traveling.",
        "Our Q3 release ships dark mode, faster search, and CSV export on Friday.",
        "The package arrived damaged with a cracked lid; customer requested a refund.",
        "Server restarted cleanly after the config update with zero dropped requests.",
        "Book club picked Dune for next month and will meet at Maya's house.",
        "We decided to keep Postgres for billing and revisit archiving next quarter.",
        "Dental appointment confirmed for May 14 at 9:30 AM with Dr. Patel.",
        "Onboarding checklist now includes laptop setup, Slack invite, and VPN key.",
        "Lunch order includes three veggie wraps, two turkey clubs, and sparkling water.",
        "The webinar covers caching basics and ends with a ten minute Q&A session.",
        "Flight 412 is delayed by forty minutes due to heavy fog at the origin airport.",
        "Quarterly survey shows faster support replies drove higher customer scores.",
        "New gym hours start Monday: open 6 AM to 10 PM weekdays and 8 AM weekends.",
        "Draft blog post announces mobile offline mode and includes two short demos.",
        "Printer on floor three is out of cyan toner; IT ordered a replacement cartridge.",
        "Workshop notes list three goals: clear docs, fewer alerts, and quicker deploys.",
    ]
    summary_templates = [
        "Summarize this in one short line: {text}",
        "Give a brief TL;DR of the following note: {text}",
        "Condense this update into two bullet points: {text}",
    ]
    for text in summary_texts:
        for tmpl in summary_templates:
            samples.append((_msg(tmpl.format(text=text)), 0, "summarization"))

    translations = [
        ("Good morning, how are you?", "Spanish"),
        ("Where is the nearest train station?", "French"),
        ("Thank you for your help today.", "German"),
        ("Please send the invoice by Friday.", "Italian"),
        ("I would like a cup of green tea.", "Japanese"),
        ("The meeting starts in fifteen minutes.", "Portuguese"),
        ("Happy birthday and best wishes!", "Spanish"),
        ("Excuse me, is this seat taken?", "French"),
        ("We are closed on national holidays.", "Dutch"),
        ("Please call me when you arrive.", "Swedish"),
        ("This report looks ready to share.", "Polish"),
        ("Could you repeat that more slowly?", "Korean"),
        ("Have a safe trip home tonight.", "Spanish"),
        ("Turn left at the second traffic light.", "German"),
        ("The Wi-Fi password is on the whiteboard.", "French"),
        ("See you tomorrow morning at nine.", "Japanese"),
    ]
    tr_templates = [
        "Translate to {lang}: '{phrase}'",
        "How do you say '{phrase}' in {lang}?",
        "Provide a natural {lang} translation for: {phrase}",
    ]
    for phrase, lang in translations:
        for tmpl in tr_templates:
            samples.append((_msg(tmpl.format(lang=lang, phrase=phrase)), 0, "translation"))

    cls_items = [
        "I love how snappy this new dashboard feels!",
        "My order has been stuck in processing for two weeks.",
        "Can I update the billing address on invoice #1042?",
        "Win a free gift card now by clicking this urgent link!",
        "The export button throws a blank screen on Safari.",
        "Thanks for fixing the typo so quickly, appreciate it.",
        "Where do I download my annual tax receipt?",
        "Stop calling me about extended car warranties.",
        "Battery life improved a lot after the latest update.",
        "Payment failed twice even though my card is valid.",
        "Do you offer student discounts for annual plans?",
        "Great customer service from Alex on chat today.",
        "Reset link expired before I opened my inbox.",
        "Congratulations! You were selected for an exclusive prize!",
        "Feature request: add keyboard shortcuts for tagging.",
        "This app crashes every time I upload a photo.",
    ]
    cls_templates = [
        "Classify the sentiment (positive/neutral/negative): '{text}'",
        "Label this message as billing, bug, praise, or spam: '{text}'",
        "Tag the primary customer intent in one word: '{text}'",
    ]
    for item in cls_items:
        for tmpl in cls_templates:
            samples.append((_msg(tmpl.format(text=item)), 0, "classification"))

    rewrite_items = [
        "fix grammer: she dont like going to the store yesterday",
        "turn into a polite email subject: need those slides asap",
        "suggest a short title for a note about weekly meal prep",
        "convert these items to a comma list: apples bananas pears",
        "format this phone number nicely: 4155550192",
        "capitalize properly: introduction to python dictionaries",
        "extract the date from: Party happens on October 12th.",
        "extract the email from: Reach Jen at jen@example.org soon.",
        "rewrite casually: I am unable to attend the luncheon.",
        "rewrite formally: hey can we push the call to later?",
        "list three synonyms for the word reliable",
        "give an antonym for the word scarce",
        "convert 5 kilometers to miles rounded to two decimals",
        "convert 98.6 Fahrenheit to Celsius",
        "spell out the acronym HTTP",
        "what day of the week comes three days after Tuesday?",
    ]
    rewrite_templates = [
        "{item}",
        "Quick helper task: {item}.",
        "Keep the answer short: {item}",
    ]
    for item in rewrite_items:
        for tmpl in rewrite_templates:
            samples.append((_msg(tmpl.format(item=item)), 0, "formatting"))

    # ---- COMPLEX / FRONTIER (label 1): 5 categories x 48 samples = 240 ----
    math_topics = [
        "expected number of tosses to see two consecutive heads using a Markov chain",
        "closed-form solution for the recurrence T(n) = 2T(n/2) + n log n via induction",
        "eigenvalues and orthogonal diagonalization of a 3x3 symmetric covariance matrix",
        "conditional probability of a rare disease given two independent false-positive tests",
        "constrained optimum of f(x, y, z) = xyz subject to x^2 + 2y^2 + 3z^2 = 6",
        "volume of the solid bounded by z = x^2 + y^2 and z = 4 - x^2 - y^2 in cylindrical coords",
        "variance of the hypergeometric distribution derived from indicator random variables",
        "number of derangements D(n) using inclusion-exclusion and its asymptotic limit",
        "minimum number of weighings with a balance scale to locate a counterfeit coin",
        "convergence radius and closed form for the power series sum n^2 x^n",
        "steady-state distribution of an M/M/c queue with finite buffer capacity K",
        "Nash equilibrium in a two-player asymmetric sealed-bid auction with uniform priors",
        "Laplace transform solution to y'' + 4y' + 4y = t e^(-2t) with y(0)=1, y'(0)=0",
        "Bayes optimal decision boundary between two multivariate Gaussians with unequal covs",
        "Chernoff bound on the tail probability of a sum of biased Bernoulli trials",
        "duality gap and KKT conditions for a convex quadratic program with linear constraints",
    ]
    math_templates = [
        "Derive step-by-step and rigorously justify the {topic}. Verify all edge cases.",
        "Solve this multi-step problem without skipping algebra: {topic}. "
        "Include a sanity check for small parameters.",
        "Prove the correctness of your formula for the {topic}, stating every assumption.",
    ]
    for topic in math_topics:
        for tmpl in math_templates:
            samples.append((_msg(tmpl.format(topic=topic)), 1, "math"))

    sysdesign_topics = [
        "multi-region active-active payment ledger with idempotency and strong auditability",
        "globally distributed sliding-window rate limiter handling 2M req/s under Redis partitions",
        "real-time collaborative document editor using CRDTs with offline conflict reconciliation",
        "event-sourced order fulfillment pipeline supporting saga compensation and replays",
        "log-structured merge-tree storage engine with tiered compaction and bloom filters",
        "high-throughput notification dispatcher with per-tenant backpressure and dead-letter "
        "queues",
        "multi-tenant semantic vector search service with online HNSW updates and strict isolation",
        "zero-downtime database sharding migration splitting hot tenant keys across 32 shards",
        "distributed cron scheduler guaranteeing at-least-once execution and lease fencing",
        "global feature flag control plane with streaming propagation under 200ms p99",
        "observability trace ingestion pipeline sampling tail latency errors at 1M spans/sec",
        "secure CI/CD ephemeral build runner fleet with sandbox isolation and supply-chain signing",
        "adaptive LLM gateway with circuit breakers, hedging, semantic caching, and token budgets",
        "ride-matching geospatial index balancing driver supply under sudden demand spikes",
        "video transcoding DAG orchestrator minimizing cold-start latency and spot preemption loss",
        "cross-cloud disaster recovery strategy meeting RPO < 30s and RTO < 2m with failover "
        "drills",
    ]
    sd_templates = [
        "Design a {topic}. Include architecture components, failure modes, consistency trade-offs, "
        "and capacity estimates.",
        "How would you architect a {topic}? Compare two competing designs and justify your "
        "storage, replication, and backpressure choices.",
    ]
    for topic in sysdesign_topics:
        for tmpl in sd_templates:
            samples.append((_msg(tmpl.format(topic=topic)), 1, "system_design"))
        samples.append((
            _multi_turn(
                f"We need to design a {topic}.",
                "I can outline the control plane, data plane, and key invariants first.",
                "Now evaluate split-brain failover, tail-latency bottlenecks, and exact "
                "cost vs consistency trade-offs with concrete SLAs.",
            ),
            1,
            "system_design",
        ))

    debug_cases = [
        (
            "```python\nasync def fetch(lock, cache, k):\n"
            "    async with lock:\n"
            "        if k not in cache:\n"
            "            cache[k] = await fetch(lock, cache, 'parent')\n"
            "    return cache[k]\n```",
            "deadlock under concurrent cold-cache requests",
        ),
        (
            "```go\nfor _, item := range items {\n"
            "    go func() { results <- process(item) }()\n}\n```",
            "data race and stale closure capture across goroutines",
        ),
        (
            "```sql\nSELECT o.id FROM orders o WHERE o.tenant_id = $1 "
            "AND LOWER(o.email) LIKE '%@acme.com' ORDER BY o.created_at DESC LIMIT 50;\n```",
            "sequential scan regression after table grew to 120M rows",
        ),
        (
            "```python\nclass LRUCache:\n"
            "    def get(self, k):\n"
            "        v = self.data.pop(k)\n"
            "        self.data[k] = v\n"
            "        return v\n```",
            "memory leak from unbounded asyncio tasks holding references to LRUCache",
        ),
        (
            "```typescript\nuseEffect(() => {\n"
            "  const id = setInterval(() => setCount(count + 1), 1000);\n"
            "  return () => clearInterval(id);\n}, []);\n```",
            "stale state closure combined with batched React 18 strict-mode double mount",
        ),
        (
            "```python\ndef debit(session, acct_id, amt):\n"
            "    row = session.query(Account).get(acct_id)\n"
            "    if row.balance >= amt:\n"
            "        row.balance -= amt\n        session.commit()\n```",
            "double-spend lost update under READ COMMITTED isolation",
        ),
        (
            "```rust\nfn split_mut(s: &mut [i32], i: usize) -> (&mut i32, &mut i32) {\n"
            "    (&mut s[i], &mut s[i+1])\n}\n```",
            "borrow checker rejection and safe panic-free refactor using split_at_mut",
        ),
        (
            "```python\nhttpx_client = httpx.AsyncClient(http2=True)\n"
            "await httpx_client.post(f'https://{pinned_ip}/v1/chat', "
            "headers={'Host': orig_host})\n```",
            "HTTP/2 :authority mismatch and TLS SNI failure during IP pinning",
        ),
        (
            "```yaml\nreadinessProbe:\n  httpGet: {path: /health/ready, port: 8000}\n"
            "  initialDelaySeconds: 5\n  failureThreshold: 3\n```",
            "CrashLoopBackOff cascade during cold-start ONNX model download",
        ),
        (
            "```python\ndef gen():\n    try:\n        yield from stream()\n"
            "    finally:\n        breaker.record_success()\n```",
            "client disconnect falsely closing a HALF_OPEN circuit breaker",
        ),
        (
            "```sql\nBEGIN;\nUPDATE accounts SET bal = bal - 10 WHERE id = $1;\n"
            "UPDATE accounts SET bal = bal + 10 WHERE id = $2;\nCOMMIT;\n```",
            "AB-BA deadlock graph under concurrent opposing transfers",
        ),
        (
            "```python\ndef parse_json(text):\n"
            "    for i, ch in enumerate(text):\n"
            "        if ch == '{': decoder.raw_decode(text, i)\n```",
            "O(N^2) event-loop stall on adversarial payload of 50k opening braces",
        ),
        (
            "```c\nchar *buf = malloc(n + 1);\nmemcpy(buf, src, n);\n"
            "if (err) return NULL;\nfree(buf);\n```",
            "integer overflow in n+1 and memory leak on error branch",
        ),
        (
            "```python\nasync def worker(q):\n    while True:\n"
            "        item = await q.get()\n        await handle(item)\n"
            "        q.task_done()\n```",
            "silent queue hang when handle() raises CancelledError or ValueError",
        ),
        (
            "```js\napp.use((req, res, next) => {\n"
            "  const cacheKey = req.headers.host + req.url;\n"
            "  if (mem[cacheKey]) return res.send(mem[cacheKey]);\n  next();\n});\n```",
            "cache poisoning and cross-tenant data leak via unnormalized key",
        ),
        (
            "```python\ndef embed_batch(texts):\n"
            "    vecs = list(model.embed(texts))\n"
            "    return np.stack(vecs)\n```",
            "event-loop blocking and RSS spike on 512MB container under concurrency",
        ),
    ]
    dbg_templates = [
        "Diagnose this {issue}, explain the exact root cause, and provide a safe fix with "
        "regression test invariants:\n{snippet}",
        "Analyze why the following snippet exhibits a {issue}. Compare two remediation options "
        "and highlight edge cases:\n{snippet}",
    ]
    for snippet, issue in debug_cases:
        for tmpl in dbg_templates:
            samples.append((_msg(tmpl.format(issue=issue, snippet=snippet)), 1, "debugging"))
        samples.append((
            _multi_turn(
                f"We see a sporadic {issue} in production:\n{snippet}",
                "Let's trace concurrency ordering and resource lifetimes.",
                "Prove why the naive patch still fails under retries, then give the minimal "
                "correct fix.",
            ),
            1,
            "debugging",
        ))

    algo_topics = [
        "correctness of Dijkstra's algorithm with non-negative weights and failure on negative",
        "amortized O(1) cost of dynamic array doubling using the potential method",
        "NP-completeness of 3-SAT reduced to Hamiltonian Cycle with gadget construction",
        "optimal substructure and O(n log n) algorithm for Longest Increasing Subsequence",
        "correctness of Tarjan's strongly connected components algorithm via lowlink invariants",
        "max-flow min-cut theorem using residual graphs and augmenting paths",
        "lower bound Omega(n log n) for comparison-based sorting using decision trees",
        "amortized inverse-Ackermann bound for Union-Find with path compression and rank",
        "optimality of Huffman coding via greedy exchange argument",
        "correctness of Bellman-Ford negative cycle detection after V-1 relaxations",
        "competitive ratio of 2 for the online ski-rental break-even algorithm",
        "correctness of Morris in-order tree traversal in O(1) auxiliary space",
        "time-space trade-off for Count-Min Sketch epsilon-delta error guarantees",
        "Kruskal's MST proof using the cut property and cycle property",
        "expected O(n) runtime of randomized Quickselect via indicator random variables",
        "equivalence of bipartite matching and unit-capacity network flow",
    ]
    algo_templates = [
        "Write a formal proof of the {topic}. Explicitly state the loop invariant or "
        "induction hypothesis and analyze worst-case Big-O complexity.",
        "Prove and evaluate the {topic}. Include a counterexample where a key assumption is "
        "violated and compare alternative algorithms.",
        "Analyze the {topic} step-by-step, deriving tight upper and lower bounds.",
    ]
    for topic in algo_topics:
        for tmpl in algo_templates:
            samples.append((_msg(tmpl.format(topic=topic)), 1, "algorithm_proof"))

    sec_topics = [
        "SSRF bypass via DNS rebinding, IPv6-mapped IPv4, and CGNAT 100.64.0.0/10 ranges",
        "JWT algorithm confusion (RS256 to HS256), kid path traversal, and jku spoofing",
        "blind second-order SQL injection in dynamically constructed ORDER BY and JSON paths",
        "OAuth 2.0 authorization code interception and CSRF when PKCE and state are omitted",
        "timing side-channel in HMAC verification and constant-time mitigation trade-offs",
        "container escape risks from privileged Docker sockets and writable /proc mounts",
        "cache-key confusion causing cross-tenant PII leakage in multi-tenant LLM proxies",
        "prompt injection exfiltrating system instructions and tool credentials via Markdown URLs",
        "stored XSS escaping SVG foreignObject sanitizers with Content-Security-Policy gaps",
        "IAM privilege escalation through PassRole combined with Lambda deployment permissions",
        "TLS downgrade and certificate pinning pitfalls behind corporate interception proxies",
        "race-condition coupon redemption TOCTOU bypass across distributed API workers",
        "insecure pickle/YAML deserialization enabling RCE through gadget chains",
        "password reset token predictability from weak PRNG entropy and missing rate limits",
        "supply-chain dependency confusion across private and public package registries",
        "webhook replay attacks due to missing timestamp tolerance and nonce deduplication",
    ]
    sec_templates = [
        "Perform a security threat model and audit for {topic}. Outline realistic exploit "
        "paths, blast radius, and defense-in-depth mitigations.",
        "Evaluate how an attacker could exploit {topic} without tripping naive regex filters. "
        "Specify strict controls and verification tests.",
        "Design a layered mitigation strategy against {topic} covering ingress validation, "
        "runtime isolation, logging, and automated regression checks.",
    ]
    for topic in sec_topics:
        for tmpl in sec_templates:
            samples.append((_msg(tmpl.format(topic=topic)), 1, "security_audit"))

    messages_list = [s[0] for s in samples]
    labels = [s[1] for s in samples]
    categories = [s[2] for s in samples]
    return messages_list, labels, categories


def _embed_messages(
    messages_list: list[list[dict[str, str]]],
    *,
    use_test_embedder: bool = False,
) -> np.ndarray:
    def _query_text(msgs: list[dict[str, str]]) -> str:
        return "\n".join(
            f"{m.get('role', 'user')}: {m.get('content', '')}"
            for m in msgs
            if m.get("role") != "system"
        ).strip()

    texts = [_query_text(m) for m in messages_list]
    if use_test_embedder:
        return np.vstack([_hash_embed(t) for t in texts]).astype(np.float32)

    from fastembed import TextEmbedding

    cache_dir = os.getenv("FASTEMBED_CACHE_PATH") or None
    threads = max(1, int(os.getenv("FASTEMBED_THREADS", "2")))
    model = TextEmbedding(model_name=MODEL_NAME, cache_dir=cache_dir, threads=threads)
    vecs = []
    for raw in model.embed(texts):
        arr = np.asarray(raw, dtype=np.float32)
        norm = float(np.linalg.norm(arr))
        vecs.append(arr / norm if norm > 0.0 else arr)
    return np.vstack(vecs).astype(np.float32)


def train_and_export(
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    *,
    use_test_embedder: bool = False,
) -> dict[str, Any]:
    import onnxruntime as ort
    from skl2onnx import convert_sklearn
    from skl2onnx.common.data_types import FloatTensorType
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import (
        accuracy_score,
        f1_score,
        precision_score,
        recall_score,
        roc_auc_score,
    )
    from sklearn.model_selection import train_test_split
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    messages_list, labels, categories = build_dataset()
    y = np.asarray(labels, dtype=np.int64)
    print(f"Dataset size: {len(y)} (fast={int((y == 0).sum())}, frontier={int((y == 1).sum())})")

    print(
        f"Embedding prompts ({'test hash fallback' if use_test_embedder else MODEL_NAME})..."
    )
    embeddings = _embed_messages(messages_list, use_test_embedder=use_test_embedder)
    X = np.vstack(
        [build_feature_vector(emb, msgs) for emb, msgs in zip(embeddings, messages_list)]
    ).astype(np.float32)
    assert X.shape == (len(y), TOTAL_FEATURE_DIM), f"Unexpected shape: {X.shape}"

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, stratify=y, random_state=SEED
    )

    pipe = Pipeline(
        [
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(C=1.5, max_iter=1000, random_state=SEED)),
        ]
    )
    pipe.fit(X_train, y_train)

    y_prob = pipe.predict_proba(X_test)[:, 1]
    y_pred = (y_prob >= PROFILE_THRESHOLDS["balanced"]).astype(np.int64)

    metrics = {
        "accuracy": round(float(accuracy_score(y_test, y_pred)), 4),
        "precision": round(float(precision_score(y_test, y_pred)), 4),
        "recall": round(float(recall_score(y_test, y_pred)), 4),
        "f1": round(float(f1_score(y_test, y_pred)), 4),
        "roc_auc": round(float(roc_auc_score(y_test, y_prob)), 4),
    }
    print(
        f"Held-out test ({len(y_test)} samples): "
        f"acc={metrics['accuracy']:.4f} prec={metrics['precision']:.4f} "
        f"rec={metrics['recall']:.4f} f1={metrics['f1']:.4f} roc_auc={metrics['roc_auc']:.4f}"
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = output_dir / "router.onnx"
    meta_path = output_dir / "router_meta.json"

    initial_types = [("features", FloatTensorType([None, TOTAL_FEATURE_DIM]))]
    clf = pipe.named_steps["clf"]
    onnx_model = convert_sklearn(
        pipe,
        initial_types=initial_types,
        options={id(clf): {"zipmap": False}},
        target_opset=17,
    )
    onnx_bytes = onnx_model.SerializeToString()
    if len(onnx_bytes) >= MAX_ONNX_BYTES:
        raise RuntimeError(f"ONNX model exceeds 5 MB limit: {len(onnx_bytes)} bytes")
    onnx_path.write_bytes(onnx_bytes)

    # Parity verification between scikit-learn and onnxruntime.
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    input_name = sess.get_inputs()[0].name
    ort_out = sess.run(None, {input_name: np.ascontiguousarray(X_test, dtype=np.float32)})
    ort_prob = np.asarray(ort_out[1], dtype=np.float32)[:, 1]
    max_diff = float(np.max(np.abs(ort_prob - y_prob)))
    print(f"Exported {onnx_path} ({len(onnx_bytes)} bytes), max ORT diff={max_diff:.2e}")
    if max_diff > 1e-4:
        raise RuntimeError(f"ONNX parity check failed: max_diff={max_diff}")

    category_counts: dict[str, int] = {}
    for cat in categories:
        category_counts[cat] = category_counts.get(cat, 0) + 1

    meta: dict[str, Any] = {
        "feature_version": FEATURE_VERSION,
        "embedding_model": "hash_fallback" if use_test_embedder else MODEL_NAME,
        "embedding_dim": EMBEDDING_DIM,
        "structural_features": list(STRUCTURAL_FEATURE_NAMES),
        "total_feature_dim": TOTAL_FEATURE_DIM,
        "class_labels": {"0": "fast", "1": "frontier"},
        "dataset": {
            "total": len(y),
            "train": len(y_train),
            "test": len(y_test),
            "fast": int((y == 0).sum()),
            "frontier": int((y == 1).sum()),
            "categories": category_counts,
        },
        "metrics": metrics,
        "profile_thresholds": dict(PROFILE_THRESHOLDS),
        "escalation_margin": ESCALATION_MARGIN,
        "onnx_size_bytes": len(onnx_bytes),
        "ort_max_abs_diff": round(max_diff, 8),
        "seed": SEED,
    }
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote metadata to {meta_path}")
    return meta


def main() -> None:
    parser = argparse.ArgumentParser(description="Train Bifrost v2 ONNX complexity router.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory for router.onnx and router_meta.json",
    )
    parser.add_argument(
        "--test-embedder",
        action="store_true",
        help="Use deterministic hash fallback instead of downloading bge-small (testing only).",
    )
    args = parser.parse_args()
    train_and_export(output_dir=args.output_dir, use_test_embedder=args.test_embedder)


if __name__ == "__main__":
    main()
