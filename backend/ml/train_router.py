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


def build_dataset() -> (
    tuple[list[list[dict[str, str]]], list[int], list[str], list[str]]
):
    """Build a balanced, diverse 624-sample dataset (312 fast, 312 frontier).

    Returns (messages_list, labels, categories, groups) where `groups` ties all
    template variations of the same underlying source item together so train/test
    and CV splits never leak templated siblings across folds.
    """
    samples: list[tuple[list[dict[str, str]], int, str, str]] = []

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
    for idx, (topic, _) in enumerate(qa_pairs):
        group_id = f"qa:{idx}"
        for tmpl in qa_templates:
            samples.append((_msg(tmpl.format(topic=topic)), 0, "qa", group_id))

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
    for idx, text in enumerate(summary_texts):
        group_id = f"summarization:{idx}"
        for tmpl in summary_templates:
            samples.append(
                (_msg(tmpl.format(text=text)), 0, "summarization", group_id)
            )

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
    for idx, (phrase, lang) in enumerate(translations):
        group_id = f"translation:{idx}"
        for tmpl in tr_templates:
            samples.append(
                (
                    _msg(tmpl.format(lang=lang, phrase=phrase)),
                    0,
                    "translation",
                    group_id,
                )
            )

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
    for idx, item in enumerate(cls_items):
        group_id = f"classification:{idx}"
        for tmpl in cls_templates:
            samples.append(
                (_msg(tmpl.format(text=item)), 0, "classification", group_id)
            )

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
    for idx, item in enumerate(rewrite_items):
        group_id = f"formatting:{idx}"
        for tmpl in rewrite_templates:
            samples.append(
                (_msg(tmpl.format(item=item)), 0, "formatting", group_id)
            )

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
    for idx, topic in enumerate(math_topics):
        group_id = f"math:{idx}"
        for tmpl in math_templates:
            samples.append((_msg(tmpl.format(topic=topic)), 1, "math", group_id))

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
    for idx, topic in enumerate(sysdesign_topics):
        group_id = f"system_design:{idx}"
        for tmpl in sd_templates:
            samples.append(
                (_msg(tmpl.format(topic=topic)), 1, "system_design", group_id)
            )
        samples.append((
            _multi_turn(
                f"We need to design a {topic}.",
                "I can outline the control plane, data plane, and key invariants first.",
                "Now evaluate split-brain failover, tail-latency bottlenecks, and exact "
                "cost vs consistency trade-offs with concrete SLAs.",
            ),
            1,
            "system_design",
            group_id,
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
    for idx, (snippet, issue) in enumerate(debug_cases):
        group_id = f"debugging:{idx}"
        for tmpl in dbg_templates:
            samples.append(
                (
                    _msg(tmpl.format(issue=issue, snippet=snippet)),
                    1,
                    "debugging",
                    group_id,
                )
            )
        samples.append((
            _multi_turn(
                f"We see a sporadic {issue} in production:\n{snippet}",
                "Let's trace concurrency ordering and resource lifetimes.",
                "Prove why the naive patch still fails under retries, then give the minimal "
                "correct fix.",
            ),
            1,
            "debugging",
            group_id,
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
    for idx, topic in enumerate(algo_topics):
        group_id = f"algorithm_proof:{idx}"
        for tmpl in algo_templates:
            samples.append(
                (_msg(tmpl.format(topic=topic)), 1, "algorithm_proof", group_id)
            )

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
    for idx, topic in enumerate(sec_topics):
        group_id = f"security_audit:{idx}"
        for tmpl in sec_templates:
            samples.append(
                (_msg(tmpl.format(topic=topic)), 1, "security_audit", group_id)
            )

    # ---- HARD / BOUNDARY FAST (label 0): ~72 ambiguous prompts ----
    hard_fast_items = [
        # Short coding syntax / stdlib lookups
        "How do I reverse a list in Python without modifying the original?",
        "What is the regex to match a YYYY-MM-DD date string?",
        "Write a one-line SQL SELECT to count orders grouped by status.",
        "How do I center a div vertically and horizontally with CSS flexbox?",
        "What Python method converts a JSON string into a dictionary?",
        "How do I check if a key exists in a JavaScript object?",
        "Give me the git command to undo the last commit but keep changes staged.",
        "How do I sort a list of dicts by the 'created_at' key in Python?",
        "What TypeScript type allows a string or null?",
        "How do I exit vim without saving changes?",
        "What is the bash command to find files larger than 100MB?",
        "How do I format a float to 2 decimal places in an f-string?",
        "How do I read an environment variable in Node.js?",
        "What is the Docker flag to map host port 8080 to container port 80?",
        "How do I deduplicate items in a Python list while keeping order?",
        "Show a quick curl command sending a JSON POST body with a Bearer token.",
        "What SQL keyword removes duplicate rows from a SELECT result?",
        "How do I make an async function return a resolved value in Python?",
        "What is the difference between `==` and `===` in JavaScript?",
        "How do I list all running systemd services on Linux?",
        "What pytest flag stops on the first failing test?",
        "How do I convert a Unix timestamp to an ISO string in JavaScript?",
        "What HTTP status code means a request exceeded the rate limit?",
        "How do I rename a local git branch?",
        # Short conceptual comparisons / explanations
        "Explain the difference between TCP and UDP in two sentences.",
        "Briefly compare REST and GraphQL for a mobile app.",
        "What is the difference between authentication and authorization?",
        "Explain what an index does in Postgres in plain English.",
        "Why do people use Redis instead of Postgres for rate limiting?",
        "In 3 bullets, compare synchronous and asynchronous I/O.",
        "What is idempotency in HTTP APIs? Give one simple example.",
        "Briefly explain what a JWT contains (header, payload, signature).",
        "What is the difference between a process and a thread?",
        "Explain horizontal vs vertical scaling in one short paragraph.",
        "What does CORS stand for and why do browsers enforce it?",
        "Compare `PUT` and `PATCH` in REST endpoints briefly.",
        "What is the difference between symmetric and asymmetric encryption?",
        "Explain what a CDN does for static assets in simple terms.",
        "What is a Python virtual environment and why use one?",
        "Compare SQL INNER JOIN and LEFT JOIN with a tiny example.",
        "What is the difference between latency and throughput?",
        "Explain what Docker Compose is in two sentences.",
        "What does ACID stand for in databases?",
        "Explain semantic caching vs exact caching in simple terms.",
        "What is the difference between 401 Unauthorized and 403 Forbidden?",
        "Briefly explain what Big-O O(n log n) means.",
        "What is a webhook compared to polling?",
        "Explain what rate limiting protects an API against.",
        # Multi-constraint summaries & formatting
        "Summarize this incident note in under 25 words without mentioning names: "
        "Alice restarted the worker after Redis OOM and latency dropped to normal.",
        "Extract only the HTTP method, path, and status code from: "
        "'POST /v1/chat/completions returned 429 after 120ms for tenant abc.'",
        "Rewrite this bug report politely, keeping the exact error code ECONNRESET "
        "and version 2.4.1 unchanged: 'fix ur broken api ECONNRESET on 2.4.1!'",
        "List the exact JSON keys from this snippet without changing values: "
        '{"model": "gpt-4o", "temperature": 0.2, "stream": true}',
        "Condense these requirements into 3 strict bullets: keep response under 150ms, "
        "never log API keys, and enforce a 2MB request body limit.",
        "Turn this slack message into a crisp commit message under 60 chars: "
        "'Hey fixed the missing null check in user profile email parser'",
        "Translate this log summary to clear non-technical English: "
        "'Circuit breaker opened after 5 upstream 503 timeouts in a row.'",
        "Convert this cron expression to plain English: '0 9 * * 1-5'.",
        # Simple debugging / typo fixes
        "Why does `nums = [3, 1, 2]; nums = nums.sort()` set nums to None?",
        "Fix the missing syntax error in this JSON: {'name': 'Bifrost', 'ok': true}",
        "Why is my React component logging twice in development mode?",
        "What causes a Python ModuleNotFoundError after installing with pip?",
        "Why does `git push` reject my commit with 'non-fast-forward'?",
        "My fetch call returns a Promise object instead of JSON. What did I miss?",
        "Why does a Postgres query say 'column \"user\" does not exist' when unquoted?",
        "Fix this Python indentation/typo: `if x = 5: print('hi')`.",
        # Mildly ambiguous short paraphrases / trade-off style phrasing
        "Compare Python list vs tuple memory usage briefly.",
        "When should I pick SQLite over Postgres for a small side project?",
        "Explain the basic trade-off between caching TTL length and staleness.",
        "Give a quick checklist of 4 things to verify before deploying a FastAPI app.",
        "Explain what a reverse proxy like Nginx does for a backend service.",
        "How do I debug a 502 Bad Gateway between Nginx and Uvicorn?",
        "What is the simplest way to benchmark an HTTP endpoint's p95 latency?",
        "Briefly explain why storing SHA-256 hashes is safer than plaintext API keys.",
    ]
    for idx, item in enumerate(hard_fast_items):
        samples.append((_msg(item), 0, "hard_fast", f"hard_fast:{idx}"))

    # ---- HARD / BOUNDARY FRONTIER (label 1): ~72 concise / subtle prompts ----
    hard_frontier_items = [
        # Concise architecture & design without giant walls of text
        "How do we prevent double-charging during concurrent Stripe webhook retries?",
        "Should we store tenant configs as Postgres JSONB or normalized tables at 50M rows?",
        "Why does Raft require a majority quorum, and how do split votes resolve?",
        "What is the flaw in checking account balance before updating it in two queries?",
        "Design the cache key schema for a multi-tenant LLM proxy so PII never leaks.",
        "How would you roll out a zero-downtime Postgres NOT NULL column migration?",
        "When does consistent hashing fail under hot keys, and how do virtual nodes help?",
        "Compare pessimistic locking vs optimistic concurrency for inventory reservations.",
        "How would you handle backpressure between an SSE upstream and a slow mobile client?",
        "Explain the thundering herd problem on cache expiry and compare two fixes.",
        "Why can DNS pinning break TLS SNI and HTTP/2 requests to a custom upstream?",
        "How do you safely isolate untrusted user URLs against DNS rebinding SSRF?",
        "Compare sliding-window log vs token-bucket rate limiting for bursty LLM traffic.",
        "How would you migrate a live Redis cache cluster with zero dropped sessions?",
        "Why does a circuit breaker need a single half-open probe instead of full traffic?",
        "Design a minimal idempotency-key store that survives worker crashes mid-request.",
        "What causes write amplification in LSM trees compared to B-trees?",
        "How would you shard a time-series metrics table to avoid monotonically hot pages?",
        "Compare event sourcing vs CDC outbox for guaranteeing reliable Kafka publishing.",
        "Why might global Secondary Indexes in DynamoDB cause throttling under burst writes?",
        "How do you prevent stale leader writes after a network partition in distributed locks?",
        "Explain tail-latency amplification in fan-out RPCs and how hedged requests fix it.",
        "How should an API gateway decide between retrying immediately and failing fast?",
        "Compare HNSW and IVF-Flat indexes for 10M 384-d embeddings under tight RAM limits.",
        # Subtle probability / math / ML reasoning
        "You pick a box at random from 3 boxes (GG, GS, SS) and draw gold. "
        "What is the chance the other coin is gold?",
        "Why does MSE perform poorly for heavily imbalanced fraud classification?",
        "Compare L1 and L2 regularization geometrically when two features are collinear.",
        "How do you detect and fix probability miscalibration in a binary classifier?",
        "Why can scaling unit-norm embeddings with StandardScaler hurt linear models?",
        "Derive why the birthday paradox reaches 50% collision around sqrt(N) samples.",
        "Explain Simpson's paradox with a concrete A/B testing conversion example.",
        "Why does cosine similarity degrade when comparing truncated 512-token embeddings?",
        "When is stratified k-fold cross-validation still optimistic due to template leakage?",
        "How does the variance-bias trade-off change as logistic regression C shrinks?",
        "What makes cross-entropy loss convex for logistic regression but not for MLPs?",
        "Show why taking the mean of per-bucket p95 latencies gives the wrong global p95.",
        "How many samples do you need to detect a 1% conversion lift with 80% power?",
        "Explain why precision-recall AUC is preferred over ROC-AUC for rare anomalies.",
        "Derive the expected wait time until the first retry succeeds with exponential backoff.",
        "Why does dropping correlated features change SHAP attribution values?",
        # Subtle debugging, concurrency, security (no fenced code blocks)
        "Our async FastAPI server freezes for 2s during embedding calls. Diagnose why.",
        "A client disconnects mid-SSE stream and our breaker flips from half-open to closed. Why?",
        "Why does Python's regex backtracking stall on 50,000 nested '{' characters?",
        "How could an attacker bypass a regex SSRF blocklist using CGNAT or IPv6-mapped IPs?",
        "Why does validating a URL host in Python before httpx connects leave a TOCTOU gap?",
        "Two Postgres transactions lock rows in opposite order under load. How do we eliminate it?",
        "Our Node/Python proxy leaks tenant A's semantic cache hit to tenant B on short prompts.",
        "How do you verify a credit card redactor doesn't corrupt order IDs or timestamps?",
        "Why is CORS not a defense against CSRF or server-side API abuse?",
        "How can JWT algorithm confusion let an attacker forge tokens with a public key?",
        "A Docker container runs as root with a writable mounted socket. Trace the escape path.",
        "Why does prompt injection via retrieved docs threaten tool-calling LLM agents?",
        "Our p99 latency spikes every 5 minutes only after adding Redis MGET hydration. Explain.",
        "How can a weak cache key omitting response_format or max_tokens break JSON callers?",
        "Why does storing raw provider keys in localStorage raise XSS blast radius?",
        "How do you keep a FastAPI + fastembed + ONNX container strictly under 512MB RSS?",
        # Ambiguous / nuanced engineering trade-offs
        "Evaluate whether we should route tool-calling prompts to a fast model at all.",
        "Compare Brier score vs log-loss when calibrating a thresholded routing model.",
        "Explain the trade-off between aggressive prompt compression and instruction adherence.",
        "When does adding an L2 semantic cache hurt total latency instead of helping?",
        "Analyze the risk of fail-open vs fail-closed rate limiting during a Redis outage.",
        "Should daily budget caps block sandbox demo traffic or only rate-limit by RPM?",
        "Compare storing audit diffs inline in Postgres vs offloading blobs to object storage.",
        "How would you design regression tests for non-deterministic LLM gateway fallbacks?",
        "What invariants guarantee a streaming proxy never double-counts or drops usage logs?",
        "Explain why greedy shortest-path routing breaks when weights are dynamic and delayed.",
        "Compare soft-revocation vs hard-deletion for hashed virtual API keys in audit logs.",
        "How do you balance recall vs false positives in entropy-based secret redaction?",
        "Evaluate the trade-off between pre-loading ML models at Docker build vs cold start.",
        "Why is a single-worker uvicorn process often safer than 4 workers on 512MB RAM?",
        "Compare cursor pagination vs offset pagination for a high-write trace log table.",
        "How would you structure an SLO and burn-rate alert for an LLM routing gateway?",
    ]
    for idx, item in enumerate(hard_frontier_items):
        samples.append((_msg(item), 1, "hard_frontier", f"hard_frontier:{idx}"))

    messages_list = [s[0] for s in samples]
    labels = [s[1] for s in samples]
    categories = [s[2] for s in samples]
    groups = [s[3] for s in samples]
    return messages_list, labels, categories, groups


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
    from sklearn.compose import ColumnTransformer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import (
        accuracy_score,
        brier_score_loss,
        f1_score,
        precision_score,
        recall_score,
        roc_auc_score,
    )
    from sklearn.model_selection import (
        GroupShuffleSplit,
        StratifiedGroupKFold,
        cross_val_score,
    )
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    messages_list, labels, categories, groups = build_dataset()
    y = np.asarray(labels, dtype=np.int64)
    groups_arr = np.asarray(groups)
    unique_groups = len(set(groups))
    print(
        f"Dataset size: {len(y)} across {unique_groups} groups "
        f"(fast={int((y == 0).sum())}, frontier={int((y == 1).sum())})"
    )

    print(
        f"Embedding prompts ({'test hash fallback' if use_test_embedder else MODEL_NAME})..."
    )
    embeddings = _embed_messages(messages_list, use_test_embedder=use_test_embedder)
    X = np.vstack(
        [
            build_feature_vector(emb, msgs)
            for emb, msgs in zip(embeddings, messages_list, strict=True)
        ]
    ).astype(np.float32)
    assert X.shape == (len(y), TOTAL_FEATURE_DIM), f"Unexpected shape: {X.shape}"

    gss = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=SEED)
    train_idx, test_idx = next(gss.split(X, y, groups=groups_arr))
    assert set(groups_arr[train_idx]).isdisjoint(set(groups_arr[test_idx])), (
        "Group leakage detected between train and test splits!"
    )
    X_train, X_test = X[train_idx], X[test_idx]
    y_train, y_test = y[train_idx], y[test_idx]

    emb_cols = list(range(EMBEDDING_DIM))
    struct_cols = list(range(EMBEDDING_DIM, TOTAL_FEATURE_DIM))
    preprocessor = ColumnTransformer(
        [
            ("emb", "passthrough", emb_cols),
            ("struct", StandardScaler(), struct_cols),
        ],
        remainder="drop",
    )
    pipe = Pipeline(
        [
            ("prep", preprocessor),
            ("clf", LogisticRegression(C=0.25, max_iter=1000, random_state=SEED)),
        ]
    )

    cv = StratifiedGroupKFold(n_splits=5)
    cv_f1_scores = cross_val_score(
        pipe, X, y, cv=cv, groups=groups_arr, scoring="f1"
    )
    cv_f1_mean = round(float(np.mean(cv_f1_scores)), 4)
    cv_f1_std = round(float(np.std(cv_f1_scores)), 4)

    pipe.fit(X_train, y_train)

    y_prob = pipe.predict_proba(X_test)[:, 1]
    y_pred = (y_prob >= PROFILE_THRESHOLDS["balanced"]).astype(np.int64)
    brier = round(float(brier_score_loss(y_test, y_prob)), 4)

    # Simple rule-based baseline evaluated on the exact same grouped test split.
    norm_tok = X_test[:, EMBEDDING_DIM + 0]
    has_code = X_test[:, EMBEDDING_DIM + 1]
    reasoning_density = X_test[:, EMBEDDING_DIM + 4]
    baseline_pred = (
        (has_code >= 1.0) | (reasoning_density >= 0.35) | (norm_tok >= 0.06)
    ).astype(np.int64)
    baseline_metrics = {
        "name": "rule_based_structural",
        "rule": (
            "has_code_block >= 1.0 or reasoning_keyword_density >= 0.35 "
            "or norm_token_count >= 0.06"
        ),
        "accuracy": round(float(accuracy_score(y_test, baseline_pred)), 4),
        "precision": round(
            float(precision_score(y_test, baseline_pred, zero_division=0)), 4
        ),
        "recall": round(
            float(recall_score(y_test, baseline_pred, zero_division=0)), 4
        ),
        "f1": round(float(f1_score(y_test, baseline_pred, zero_division=0)), 4),
    }

    q10, q25, q50, q75, q90 = np.quantile(y_prob, [0.1, 0.25, 0.5, 0.75, 0.9])
    metrics = {
        "accuracy": round(float(accuracy_score(y_test, y_pred)), 4),
        "precision": round(float(precision_score(y_test, y_pred)), 4),
        "recall": round(float(recall_score(y_test, y_pred)), 4),
        "f1": round(float(f1_score(y_test, y_pred)), 4),
        "roc_auc": round(float(roc_auc_score(y_test, y_prob)), 4),
        "brier_score": brier,
        "cv_f1_mean": cv_f1_mean,
        "cv_f1_std": cv_f1_std,
    }
    print(
        f"5-fold StratifiedGroupKFold CV F1: {cv_f1_mean:.4f} +/- {cv_f1_std:.4f}\n"
        f"Held-out grouped test ({len(y_test)} samples, "
        f"fast={int((y_test == 0).sum())}, frontier={int((y_test == 1).sum())}): "
        f"acc={metrics['accuracy']:.4f} prec={metrics['precision']:.4f} "
        f"rec={metrics['recall']:.4f} f1={metrics['f1']:.4f} "
        f"roc_auc={metrics['roc_auc']:.4f} brier={brier:.4f}\n"
        f"Rule-based baseline (same split): "
        f"acc={baseline_metrics['accuracy']:.4f} prec={baseline_metrics['precision']:.4f} "
        f"rec={baseline_metrics['recall']:.4f} f1={baseline_metrics['f1']:.4f}\n"
        f"Prob quantiles: min={float(y_prob.min()):.3f} p10={q10:.3f} p25={q25:.3f} "
        f"p50={q50:.3f} p75={q75:.3f} p90={q90:.3f} max={float(y_prob.max()):.3f}"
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
            "test_fast": int((y_test == 0).sum()),
            "test_frontier": int((y_test == 1).sum()),
            "fast": int((y == 0).sum()),
            "frontier": int((y == 1).sum()),
            "unique_groups": unique_groups,
            "split_strategy": "GroupShuffleSplit(80/20) + StratifiedGroupKFold(5)",
            "categories": category_counts,
        },
        "metrics": metrics,
        "baseline_metrics": baseline_metrics,
        "probability_quantiles": {
            "min": round(float(y_prob.min()), 3),
            "p25": round(float(q25), 3),
            "p50": round(float(q50), 3),
            "p75": round(float(q75), 3),
            "max": round(float(y_prob.max()), 3),
        },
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
