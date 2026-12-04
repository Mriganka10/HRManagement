"""Model key points for every interview question.

Each question is scored against the points a strong answer must make, like an
interviewer's scoring guide:

- technical questions have their own key points (what a correct answer contains);
- other questions use the scoring guide of their topic (for example, a behavioural
  answer needs a specific situation, the candidate's own actions, a result and the
  reasoning behind it).

Each point has *cues*: phrases that show the point was made. The AI judge receives the
points as text and judges meaning and correctness; the cues are the offline fallback and
a cross-check, so a fluent answer that never addresses the question cannot score well.

``dim`` says which interview dimension a point feeds: ``content`` (technical accuracy)
or ``reasoning`` (problem solving).
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

KeyPoint = dict[str, Any]


def _p(point: str, cues: str, dim: str = "content", weight: float = 1.0) -> KeyPoint:
    return {"point": point, "cues": cues, "dim": dim, "weight": weight}


# ------------------------------------------------------------------ topic scoring guides

STAR = [
    _p("Describes a specific situation: the project, team or context and when it happened",
       r"\b(?:when|while|during|at (?:my|our)|in (?:my|our) (?:last|previous|current|final)|project|internship|semester|client|customer|sprint|release|last year|in 20\d\d|our team|my team)\b"),
    _p("Explains what they personally did (their own actions, not only the team's)",
       r"\bI(?:'ve| have)? (?:\w+ly )?(?:decided|built|wrote|led|set up|created|designed|organi[sz]ed|spoke|talked|met|proposed|asked|changed|fixed|took|scheduled|analy[sz]ed|reviewed|implemented|introduced|started|reached out|escalated|mentored|helped|listened|explained|split|planned|negotiated|documented|tested|measured|automated|presented|pushed|called|sat down|paired|refactored|rewrote|migrated|owned)\b",
       "reasoning"),
    _p("Gives a concrete result, ideally measured (numbers, time, quality, feedback)",
       r"\b(?:result|outcome|as a result|in the end|eventually|delivered|launched|shipped|reduced|increased|improved|saved|cut|grew|on time|ahead of|feedback|promoted|award|\d+(?:\.\d+)? ?%|\d+x|\d+ (?:hours|days|weeks|months|users|customers|tickets|bugs|people|members))\b"),
    _p("Explains the reasoning or trade-off behind their choices",
       r"\b(?:because|so that|in order to|decided to|trade-?offs?|instead of|rather than|options?|prioriti[sz]|weigh|the reason|which meant|risk)\b", "reasoning"),
    _p("Reflects on what they learned or would do differently",
       r"\b(?:learn(?:ed|t)|lesson|would (?:do|have|now)|next time|differently|takeaway|since then|now I|taught me|realised|realized)\b", "reasoning", 0.5),
]

TOPIC_GUIDES: dict[str, list[KeyPoint]] = {
    "role_evidence": STAR,
    "behavioral_leadership": STAR,
    "delivery_and_growth": [
        _p("Breaks the work into concrete steps, milestones or a plan",
           r"\b(?:milestones?|phases?|break (?:it|the work|down)|broke (?:it|the work|down)|steps?|plan(?:ned)?|roadmap|backlog|first|then|estimate)\b", "reasoning"),
        _p("Explains how they prioritise (impact, urgency, risk, value)",
           r"\b(?:prioriti[sz]|urgent|important|impact|value|risk|dependency|deadline|critical path|must-have)\b", "reasoning"),
        _p("Measures progress or success with evidence (metrics, feedback, checks)",
           r"\b(?:metrics?|measure|tracked|kpis?|feedback|data|dashboard|target|benchmark|\d+ ?%)\b"),
        _p("Gives a specific example and its outcome",
           r"\b(?:for example|for instance|in my|at my|project|when I|result|delivered|reduced|improved|increased)\b"),
    ],
    "stakeholder_communication": [
        _p("Clarifies the stakeholder's real need or goal before acting",
           r"\b(?:ask(?:ed)?|clarif|understand|underlying|goal|need|why|requirement|expectation|listen)\w*", "reasoning"),
        _p("Adapts the message to the audience (simple language, data, demo, written summary)",
           r"\b(?:explain|simplif|plain|non-technical|data|demo|visual|document|summary|email|update|audience|tailor)\w*"),
        _p("Makes trade-offs, risks or options explicit",
           r"\b(?:trade-?offs?|options?|risks?|scope|timeline|impact|cost|alternatives?|priorit)\w*", "reasoning"),
        _p("Reaches an outcome while keeping trust (agreement, decision, follow-up)",
           r"\b(?:agreed|aligned|decision|compromise|trust|relationship|follow(?:ed)? up|outcome|result|signed off|escalat)\w*"),
    ],
    "technical_judgment": [
        _p("Names a specific technique, tool or approach and applies it to the question",
           r"\b(?:index|cache|caching|queue|unit tests?|integration tests?|profil|logging|metrics?|schema|api|sql|query|framework|library|pattern|design pattern|type hints?|linter|code review|benchmark|refactor|abstraction|module|interface|pipeline)\w*"),
        _p("Explains why it fits this situation, including the trade-off",
           r"\b(?:because|trade-?offs?|instead of|rather than|depends on|when the|pros?|cons?|downside|cost|simpler|complexity)\b", "reasoning"),
        _p("Says how the result was checked (tests, metrics, review, monitoring)",
           r"\b(?:tests?|tested|validat|verif|review|monitor|measur|benchmark|metrics?|staging|canary)\w*", "reasoning"),
        _p("Calls out a risk, limitation or failure mode",
           r"\b(?:risks?|edge cases?|fail|failure|limitation|bottleneck|security|regression|technical debt|rollback|fallback)\w*"),
    ],
    "system_design": [
        _p("Lays out the main components and how requests or data flow between them",
           r"\b(?:components?|services?|api|gateway|load balancer|frontend|backend|database|queue|worker|client|server|microservices?|flow)\b"),
        _p("Handles scale and reliability (replicas, caching, queues, autoscaling, partitioning)",
           r"\b(?:scal\w*|replica\w*|cach\w*|queue\w*|partition\w*|shard\w*|autoscal\w*|horizontal\w*|rate limit\w*|cdn|read replica|load balanc\w*)\b"),
        _p("Chooses storage and data model deliberately (indexes, consistency, backups)",
           r"\b(?:database|sql|nosql|postgres|mysql|dynamo|mongo|redis|schema|index\w*|consisten\w*|transaction\w*|backup\w*|replicat\w*|unique constraint)\b"),
        _p("Plans for failure (retries, timeouts, idempotency, fallbacks, rollbacks)",
           r"\b(?:retr(?:y|ies)|timeouts?|idempoten\w*|circuit breaker|fallback|dead[- ]letter|rollback|graceful\w*|failover|redundan\w*)\b", "reasoning"),
        _p("Adds observability: metrics, logs, alerts or SLOs",
           r"\b(?:monitor\w*|metrics?|alert\w*|logs?|logging|trac(?:e|ing)|dashboards?|slos?|slas?|observability)\b", "reasoning"),
    ],
    "quality_and_incidents": [
        _p("Investigates in a systematic order (reproduce, narrow down, compare what changed)",
           r"\b(?:first|then|next|reproduc\w*|isolat\w*|narrow\w*|bisect|what changed|recent (?:deploy|change|release)|step by step|hypothes\w*)\b", "reasoning"),
        _p("Uses evidence: logs, metrics, traces, error rates, data checks",
           r"\b(?:logs?|metrics?|traces?|dashboards?|error rate|stack trace|monitoring|data check|queries?|debugger|breakpoint|print)\b"),
        _p("Finds and states the root cause",
           r"\b(?:root cause|caused by|the cause|turned out|because|race condition|null|memory leak|config\w*|timeout)\b"),
        _p("Fixes it and prevents a repeat (tests, alerts, process change, post-mortem)",
           r"\b(?:fix\w*|patch\w*|regression tests?|unit tests?|alert\w*|runbook|post-?mortem|prevent\w*|guard\w*|validation)\b", "reasoning"),
        _p("Verifies the fix safely (staging, canary, monitoring after release, rollback plan)",
           r"\b(?:verif\w*|confirm\w*|staging|canary|feature flag|monitor\w* after|rollback|roll back|gradual\w*)\b", "reasoning", 0.5),
    ],
    "technical_leadership": [
        _p("Sets a clear direction and gets buy-in (proposal, RFC, data, involving people)",
           r"\b(?:proposal|rfc|design doc|buy-?in|aligned|convinc\w*|involv\w*|workshop|data|prototype|pilot|vision|direction)\b", "reasoning"),
        _p("Develops people: feedback, mentoring, delegation",
           r"\b(?:mentor\w*|coach\w*|feedback|delegat\w*|pair\w*|grow\w*|1:1|one-on-one|ownership)\b"),
        _p("Measures whether it worked",
           r"\b(?:metrics?|measur\w*|kpis?|dora|lead time|incidents?|adoption|survey|\d+ ?%)\b"),
        _p("Balances delivery with long-term quality and explains the trade-off",
           r"\b(?:trade-?offs?|technical debt|priorit\w*|roadmap|capacity|risk|deadline|balance)\b", "reasoning"),
    ],
    "data_engineering": [
        _p("Uses correct data-engineering concepts for the problem (partitioning, schema, idempotency, lineage)",
           r"\b(?:partition\w*|schema\w*|idempoten\w*|lineage|incremental|backfill|watermark|late data|dedup\w*|upsert|merge|checkpoint\w*)\b"),
        _p("Validates data quality with explicit checks",
           r"\b(?:validat\w*|checks?|quality|null|completeness|freshness|row counts?|great expectations|dbt tests?|constraints?)\b", "reasoning"),
        _p("Handles failure and replay safely",
           r"\b(?:replay\w*|retr(?:y|ies)|idempoten\w*|dead[- ]letter|quarantine|rerun|backfill|rollback)\b", "reasoning"),
        _p("Monitors pipelines and surfaces problems",
           r"\b(?:monitor\w*|alert\w*|sla|metrics?|logs?|dashboard\w*|lineage)\b", "reasoning", 0.5),
    ],
    "cloud_operations": [
        _p("Uses specific cloud or deployment mechanisms (IaC, managed services, IAM, secrets)",
           r"\b(?:terraform|cloudformation|iac|iam|roles?|secrets? manager|parameter store|kms|vpc|subnet|ecs|eks|kubernetes|lambda|s3|rds|autoscal\w*|helm)\b"),
        _p("Plans rollback, recovery or high availability",
           r"\b(?:rollback|roll back|blue[/ -]green|canary|multi-az|failover|backup\w*|restore|disaster recovery|rto|rpo|redundan\w*)\b", "reasoning"),
        _p("Applies security and least privilege",
           r"\b(?:least privilege|iam|policy|encrypt\w*|secrets?|mfa|audit|network polic\w*|security groups?)\b"),
        _p("Monitors health, cost or SLOs",
           r"\b(?:monitor\w*|cloudwatch|prometheus|grafana|alert\w*|metrics?|slos?|cost|budget\w*|logs?)\b", "reasoning"),
    ],
    "ml_and_ai": [
        _p("Uses correct ML concepts for the problem (data split, leakage, metrics, baselines)",
           r"\b(?:train(?:ing)?|validation|test set|split|leakage|baseline|cross[- ]validation|precision|recall|f1|auc|roc|rmse|mae|metric\w*|features?|labels?)\b"),
        _p("Evaluates rigorously (offline metrics, holdout, A/B test, human review)",
           r"\b(?:evaluat\w*|holdout|a/b|ab test|offline|online|human review|golden set|benchmark|confusion matrix|calibrat\w*)\b", "reasoning"),
        _p("Plans for production: monitoring, drift, retraining, latency",
           r"\b(?:drift|monitor\w*|retrain\w*|latency|deploy\w*|serving|feedback loop|rollback|shadow)\b", "reasoning"),
        _p("Addresses risks: bias, privacy, hallucination or misuse",
           r"\b(?:bias|fairness|privacy|pii|hallucinat\w*|guardrails?|access control|safety|explainab\w*)\b", "content", 0.5),
    ],
    "coding_exercise": [
        _p("Writes working logic for the task (loops, conditions, data structures)",
           r"\b(?:def|function|return|for|while|if|class|select|from|map|filter|dict|set|list)\b"),
        _p("Handles edge cases: empty input, duplicates, invalid values",
           r"\b(?:empty|none|null|len\(|\.length|invalid|edge|try|except|catch|raise|throw)\b", "reasoning"),
        _p("States or achieves a sensible time complexity",
           r"\bO\s*\(|\b(?:linear|constant time|log n|hash|set\(|dict\(|map\b)", "reasoning", 0.5),
    ],
    "job_fit": [
        _p("Connects their motivation or evidence to this specific role and its responsibilities",
           r"\b(?:this role|the role|responsibilit\w*|the team|your|kairoz|position|job|posting|requirements?)\b"),
        _p("Backs it with a concrete example of relevant work",
           r"\b(?:project|internship|built|led|delivered|worked on|at my|in my|for example|for instance)\b"),
        _p("Shows self-awareness: gaps, how they will ramp up, what support they need",
           r"\b(?:learn\w*|gap|ramp up|first (?:month|90 days|weeks)|support|improve|course|practice|plan)\b", "reasoning"),
    ],
}

# ------------------------------------------------------------------ question-specific key points
# Keyed by the start of the question (lower case); the AI judge sees these as the model answer.

QUESTION_POINTS: dict[str, list[KeyPoint]] = {
    "explain spark shuffle, partitioning, and data skew": [
        _p("Shuffle: data is redistributed across partitions/executors during wide transformations (groupBy, join, distinct)",
           r"\b(?:wide transformations?|groupby|group by|join|reduceby|distinct|redistribut\w*|across (?:executors|partitions|nodes)|exchange)\b"),
        _p("Skew: a few keys hold most rows, so a few tasks run far longer than the rest",
           r"\b(?:hot keys?|few keys|uneven|straggler|one (?:task|partition)|long[- ]running task|most of the (?:data|rows))\b"),
        _p("Diagnoses with the Spark UI: stage/task durations, shuffle read/write sizes",
           r"\b(?:spark ui|stages?|task (?:time|duration)|shuffle (?:read|write)|executor metrics|explain plan|query plan)\b", "reasoning"),
        _p("Fixes: salting hot keys, broadcast joins, repartitioning, AQE skew-join handling, filtering early",
           r"\b(?:salt\w*|broadcast\w*|repartition\w*|coalesce|aqe|adaptive query|skew ?join|filter\w* early|pre-?aggregat\w*)\b", "reasoning"),
    ],
    "design a pipeline that validates schema, handles late data, and supports safe replay": [
        _p("Validates schema at ingestion (schema registry/contracts) and quarantines bad records",
           r"\b(?:schema (?:registry|validation|contract|check)|contracts?|quarantin\w*|dead[- ]letter|reject\w*)\b"),
        _p("Handles late data with event time and watermarks / reprocessing windows",
           r"\b(?:event[- ]time|watermarks?|late (?:data|arriving|records)|window\w*|allowed lateness|reprocess\w*)\b"),
        _p("Makes writes idempotent (merge/upsert on keys, overwrite partitions) so replay is safe",
           r"\b(?:idempoten\w*|upsert|merge|overwrite (?:the )?partition|dedup\w*|natural key|unique key)\b", "reasoning"),
        _p("Keeps raw data immutable and checkpoints/offsets so a replay can restart from a point",
           r"\b(?:immutable|raw (?:zone|layer|data)|bronze|checkpoint\w*|offsets?|replay\w*|backfill)\b", "reasoning"),
    ],
    "how would you diagnose and correct skew, excessive shuffling, or poor partitioning": [
        _p("Diagnoses from stage/task metrics (Spark UI, task durations, shuffle sizes, partition sizes)",
           r"\b(?:spark ui|task (?:time|duration)|shuffle (?:read|write|size)|partition sizes?|stages?|metrics|explain)\b", "reasoning"),
        _p("Reduces shuffles: broadcast small tables, pre-aggregate, filter and project early",
           r"\b(?:broadcast\w*|pre-?aggregat\w*|filter\w* early|predicate pushdown|select only|prun\w*|reduce shuffles?)\b"),
        _p("Fixes skew: salting hot keys, AQE skew join, splitting hot keys",
           r"\b(?:salt\w*|aqe|adaptive|skew ?join|hot keys?|split\w* (?:the )?keys?)\b"),
        _p("Right-sizes partitions (repartition/coalesce, partition count, file sizes)",
           r"\b(?:repartition\w*|coalesce|partition count|shuffle\.partitions|file sizes?|small files|bucket\w*)\b", "reasoning"),
    ],
    "explain how you would backfill historical data": [
        _p("Backfills into a separate location or in isolated batches, not over live tables directly",
           r"\b(?:separate|staging|shadow|batch\w*|chunk\w*|date ranges?|partition by partition|one partition)\b", "reasoning"),
        _p("Uses idempotent writes so batches can be rerun",
           r"\b(?:idempoten\w*|overwrite|upsert|merge|rerun\w*|re-run)\b"),
        _p("Validates results (row counts, reconciliation) before switching consumers",
           r"\b(?:validat\w*|reconcil\w*|row counts?|compare|diff|checks?|sign-?off)\b", "reasoning"),
        _p("Protects downstream users and SLAs (throttling, off-peak runs, communication, atomic swap)",
           r"\b(?:throttl\w*|off-?peak|rate limit\w*|communicat\w*|notify|downstream|atomic|swap|views?|sla)\b"),
    ],
    "how do you make transformations idempotent": [
        _p("Uses a deterministic key for every record (natural or hashed key)",
           r"\b(?:natural key|unique key|primary key|hash\w*|deterministic|business key|id)\b"),
        _p("Writes with merge/upsert or partition overwrite instead of blind append",
           r"\b(?:merge|upsert|overwrite|replace partition|insert overwrite|on conflict)\b"),
        _p("Deduplicates incoming data (window/row_number, distinct on key)",
           r"\b(?:dedup\w*|row_number|distinct|latest record|window function)\b", "reasoning"),
        _p("Tracks processed batches/offsets so a rerun gives the same result",
           r"\b(?:checkpoint\w*|offsets?|watermark\w*|batch ids?|processed (?:files|batches)|audit table)\b", "reasoning"),
    ],
    "design data-quality checks": [
        _p("Completeness: null and row-count checks against expectations",
           r"\b(?:null\w*|row counts?|completeness|missing|expected count)\b"),
        _p("Validity and consistency: ranges, formats, referential integrity, uniqueness",
           r"\b(?:range|format|regex|referential|foreign key|unique\w*|valid\w*|consisten\w*|duplicates?)\b"),
        _p("Freshness: data arrives within the expected time",
           r"\b(?:fresh\w*|latency|arriv\w*|late|timeliness|sla|timestamp)\b"),
        _p("Acts on failures: block, quarantine or alert, with owners",
           r"\b(?:block\w*|quarantin\w*|alert\w*|fail the (?:job|pipeline)|owner\w*|page|notify)\b", "reasoning"),
    ],
    "how would you manage schema evolution": [
        _p("Uses a schema registry or data contracts with compatibility rules",
           r"\b(?:schema registry|contracts?|compatib\w*|backward|forward|avro|protobuf)\b"),
        _p("Prefers additive, backward-compatible changes (new optional fields, defaults)",
           r"\b(?:additive|optional|defaults?|nullable|new columns?|never (?:remove|rename))\b"),
        _p("Versions breaking changes and migrates consumers before removing old fields",
           r"\b(?:version\w*|deprecat\w*|migrat\w*|dual[- ]write|both versions|sunset)\b", "reasoning"),
        _p("Tests compatibility in CI before release",
           r"\b(?:ci|tests?|validat\w*|check\w* compatib\w*|staging)\b", "reasoning"),
    ],
    "compare incremental processing with full refreshes": [
        _p("Incremental: processes only new/changed data; cheaper and faster but more complex",
           r"\b(?:only (?:new|changed)|delta|change data capture|cdc|watermark|cheaper|faster)\b"),
        _p("Full refresh: simpler and self-correcting but expensive at scale",
           r"\b(?:simpl\w*|self-?correct\w*|expensive|costly|recompute|from scratch|whole table)\b"),
        _p("Incremental needs handling of late data, updates/deletes and periodic reconciliation",
           r"\b(?:late (?:data|arriving)|updates?|deletes?|reconcil\w*|merge|upsert|lookback)\b", "reasoning"),
        _p("Chooses based on data size, change rate, SLA and correctness needs",
           r"\b(?:size|volume|change rate|sla|depends|trade-?off|when)\b", "reasoning"),
    ],
    "how do you prove lineage": [
        _p("Captures lineage metadata from sources through transformations to the metric",
           r"\b(?:lineage|metadata|openlineage|data catalog|dbt docs|dag|graph|upstream|downstream)\b"),
        _p("Keeps record-level traceability: IDs, batch IDs, timestamps, versions",
           r"\b(?:ids?|batch ids?|run ids?|source file|timestamps?|version\w*|audit columns?)\b"),
        _p("Can reproduce the metric from source (versioned code and data, reconciliation)",
           r"\b(?:reproduc\w*|recompute|reconcil\w*|version\w* (?:code|data)|snapshot\w*|time travel)\b", "reasoning"),
    ],
    "describe a strategy for handling malformed records": [
        _p("Quarantines bad records (dead-letter/error table) with the reason instead of dropping silently",
           r"\b(?:quarantin\w*|dead[- ]letter|error table|reject\w* (?:table|file)|with the reason|error reason)\b"),
        _p("Keeps the pipeline running for good records while bounding the error rate",
           r"\b(?:threshold|error rate|percentage|fail if|keep (?:running|processing)|continue)\b", "reasoning"),
        _p("Alerts and reports trends so systemic source problems are fixed at the source",
           r"\b(?:alert\w*|monitor\w*|trend|dashboard|notify|source team|upstream|owner)\b", "reasoning"),
        _p("Supports reprocessing after a fix",
           r"\b(?:reprocess\w*|replay\w*|backfill|rerun\w*)\b", "reasoning", 0.5),
    ],
    "how would you tune a slow query": [
        _p("Reads the execution plan (EXPLAIN / EXPLAIN ANALYZE) first",
           r"\b(?:explain|execution plan|query plan|analy[sz]e)\b", "reasoning"),
        _p("Adds or fixes indexes for joins and the date filters (composite/covering indexes)",
           r"\b(?:index\w*|composite|covering|sargable)\b"),
        _p("Reduces work: filter early, select only needed columns, pre-aggregate, partition pruning",
           r"\b(?:filter\w* early|select only|pre-?aggregat\w*|partition\w*|prun\w*|materiali[sz]ed view|limit|avoid select \*)\b"),
        _p("Checks join order/types and statistics, and measures before/after",
           r"\b(?:join order|hash join|nested loop|statistics|stats|cardinality|measur\w*|before and after|benchmark)\b", "reasoning"),
    ],
    # --- entry-level design basics
    "design a simple url shortener": [
        _p("Stores a mapping from short code to long URL in a table/hash map",
           r"\b(?:table|map|mapping|dictionary|key[- ]value|hash ?map|columns?)\b"),
        _p("Generates unique short codes (base62 of an ID, hash with collision check)",
           r"\b(?:base ?62|base ?64|hash\w*|random|unique|auto[- ]increment|collision\w*|counter)\b"),
        _p("Looks codes up quickly with a primary key/index and caching",
           r"\b(?:index\w*|primary key|cach\w*|redis|o\(1\)|constant time|lookup)\b"),
        _p("Redirects with HTTP 301/302",
           r"\b(?:redirect\w*|301|302|http)\b", "reasoning", 0.5),
    ],
    "how would you design the backend for a college event registration form": [
        _p("Uses a unique constraint (student ID + event) in the database",
           r"\b(?:unique (?:constraint|index|key)|primary key|composite key|constraint)\b"),
        _p("Checks before insert and handles the duplicate error gracefully",
           r"\b(?:check\w*|already registered|duplicate|error message|409|conflict|exists)\b", "reasoning"),
        _p("Identifies the student reliably (login, roll number, email verification)",
           r"\b(?:login|roll (?:number|no)|student id|email|otp|verif\w*|authenticat\w*)\b"),
        _p("Handles double-clicks/concurrency (transactions, idempotency)",
           r"\b(?:transaction\w*|concurren\w*|race|double[- ]click|idempoten\w*|lock\w*)\b", "reasoning", 0.5),
    ],
    "explain the difference between a rest api's get and post": [
        _p("GET reads data and should not change anything (safe, idempotent, cacheable)",
           r"\bget\b.{0,80}\b(?:read|fetch|retriev\w*|safe|idempoten\w*|cach\w*|no side effects?)\b"),
        _p("POST sends data to create or change something (not idempotent)",
           r"\bpost\b.{0,80}\b(?:creat\w*|submit\w*|send\w*|change\w*|body|not idempoten\w*)\b"),
        _p("GET parameters go in the URL; POST data goes in the request body",
           r"\b(?:query (?:string|param\w*)|url|request body|in the body|payload)\b"),
        _p("Gives an example from their own app",
           r"\b(?:in my|my (?:app|project)|for example|for instance|we used)\b", "reasoning", 0.5),
    ],
    "if your project's database query became slow": [
        _p("Checks the query plan / which query is slow first",
           r"\b(?:explain|query plan|slow query log|profil\w*|which query|measure\w*)\b", "reasoning"),
        _p("Explains that an index lets the database find rows without scanning the whole table",
           r"\b(?:index\w*)\b.{0,120}\b(?:scan\w*|whole table|every row|faster lookup|b-?tree|sorted|look ?up)\b"),
        _p("Indexes the columns used in WHERE/JOIN/ORDER BY",
           r"\b(?:where|join|order by|filter\w*|columns?)\b"),
        _p("Mentions the cost of indexes (slower writes, storage)",
           r"\b(?:slower (?:writes|inserts)|write|storage|space|trade-?off|too many indexes)\b", "reasoning", 0.5),
    ],
    "how would you store user passwords": [
        _p("Stores a salted hash with a slow algorithm (bcrypt, scrypt, Argon2, PBKDF2)",
           r"\b(?:bcrypt|scrypt|argon2|pbkdf2|salt\w*|hash\w*)\b"),
        _p("Explains why plain text is dangerous (a leak exposes every account; password reuse)",
           r"\b(?:leak\w*|breach\w*|stolen|hack\w*|reuse|other sites|exposed)\b", "reasoning"),
        _p("Verifies by hashing the entered password and comparing, never decrypting",
           r"\b(?:compare|verify|check the hash|one-?way|cannot (?:be )?(?:reversed|decrypted)|never decrypt)\b"),
    ],
    "describe how a web request travels from the browser": [
        _p("DNS resolves the domain to an IP address",
           r"\bdns\b"),
        _p("A TCP/TLS connection is opened and an HTTP request is sent",
           r"\b(?:tcp|tls|ssl|https?|handshake|connection)\b"),
        _p("The server (load balancer, app, database) processes it and returns a response with a status code",
           r"\b(?:server|load balancer|backend|database|status code|200|404|500|response)\b"),
        _p("Names where it can fail (DNS, network, timeout, server error, database)",
           r"\b(?:fail\w*|timeout|down|error|unreachable|500|502|503|404)\b", "reasoning"),
    ],
    "how would you structure the code of a small project": [
        _p("Separates code into modules/layers with clear responsibilities",
           r"\b(?:modules?|layers?|folders?|separation|separate|mvc|routes?|services?|models?|components?)\b"),
        _p("Uses tests so changes that break existing features are caught",
           r"\b(?:tests?|unit tests?|ci|automated)\b", "reasoning"),
        _p("Documents and keeps conventions (README, naming, code review, version control)",
           r"\b(?:readme|document\w*|naming|conventions?|lint\w*|code review|git|branch\w*|pull requests?)\b"),
    ],
    "what would you log in a small web application": [
        _p("Logs requests and errors with context (time, endpoint, status, user/request ID)",
           r"\b(?:request ids?|endpoint|status codes?|timestamps?|errors?|exceptions?|stack traces?|user ids?)\b"),
        _p("Uses log levels and structured logs",
           r"\b(?:levels?|info|warn\w*|error|debug|structured|json)\b"),
        _p("Never logs secrets or personal data (passwords, tokens)",
           r"\b(?:never log|passwords?|tokens?|secrets?|personal data|pii|mask\w*|redact\w*)\b", "reasoning"),
    ],
    # --- entry-level debugging and testing
    "your program works on your laptop but fails for a friend": [
        _p("Compares environments: versions, dependencies, OS, configuration, paths",
           r"\b(?:versions?|dependenc\w*|requirements|os|operating system|environment|config\w*|paths?|python version|node version)\b"),
        _p("Gets the exact error message/logs and reproduces it",
           r"\b(?:error messages?|logs?|stack trace|reproduc\w*|screenshot)\b", "reasoning"),
        _p("Fixes it for everyone (pin dependencies, virtual env/Docker, README setup steps)",
           r"\b(?:pin\w*|requirements\.txt|virtual ?env|venv|docker|lock ?file|readme|setup steps)\b", "reasoning"),
    ],
    "walk me through how you debug a function that returns the wrong answer": [
        _p("Finds a small input that reproduces the wrong answer",
           r"\b(?:reproduc\w*|small(?:est)? input|failing (?:case|input)|minimal)\b", "reasoning"),
        _p("Inspects intermediate values (debugger, breakpoints, prints, logging)",
           r"\b(?:debugger|breakpoints?|print\w*|log\w*|step through|watch)\b"),
        _p("Forms a hypothesis about the cause and checks edge cases",
           r"\b(?:hypothes\w*|edge cases?|off[- ]by[- ]one|boundary|empty|negative)\b", "reasoning"),
        _p("Adds a test for the case so it stays fixed",
           r"\b(?:tests?|unit tests?|regression)\b", "reasoning"),
    ],
    "what test cases would you write for a function that checks whether a password is strong": [
        _p("Valid strong passwords that should pass",
           r"\b(?:valid|strong|should pass|meets? (?:all|the) rules)\b"),
        _p("Each rule failing on its own (length, uppercase, lowercase, digit, special character)",
           r"\b(?:length|too short|uppercase|lowercase|digit|number|special|symbol)\b"),
        _p("Boundary and odd inputs (exact minimum length, empty, spaces, unicode, very long)",
           r"\b(?:boundary|exactly|minimum|empty|blank|spaces?|unicode|very long|null|none)\b", "reasoning"),
    ],
    "what is the difference between a unit test and an integration test": [
        _p("A unit test checks one function/class in isolation (dependencies mocked), fast",
           r"\b(?:isolat\w*|single (?:function|unit|class)|one (?:function|unit|class)|mock\w*|fast)\b"),
        _p("An integration test checks several parts working together (database, API, services)",
           r"\b(?:together|multiple (?:parts|components)|database|api|services?|end[- ]to[- ]end|real)\b"),
        _p("Gives an example from their own work",
           r"\b(?:for example|for instance|in my|my project|i wrote|we wrote)\b", "reasoning", 0.5),
    ],
    "how would you use git to safely try a risky change": [
        _p("Creates a separate branch for the change",
           r"\bbranch\w*\b"),
        _p("Commits small steps and can go back (revert, reset, stash, checkout)",
           r"\b(?:commit\w*|revert|reset|stash|checkout|switch)\b"),
        _p("Merges through a pull request/review after testing",
           r"\b(?:pull requests?|merge\w*|review\w*|tests?|ci)\b", "reasoning"),
    ],
    "how do you check your code handles empty input, very large input and invalid input": [
        _p("Writes test cases for each kind of input (empty, very large, invalid)",
           r"\b(?:tests?|test cases?|unit tests?)\b"),
        _p("Validates inputs and fails with a clear error",
           r"\b(?:validat\w*|check\w*|raise|throw|error messages?|guard)\b", "reasoning"),
        _p("Considers performance and memory for large inputs (complexity, streaming)",
           r"\b(?:complexity|o\(|performance|memory|stream\w*|batch\w*|time limit)\b", "reasoning"),
    ],
}


def _normal(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


@lru_cache(maxsize=4096)
def _compiled(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.I | re.S)


@lru_cache(maxsize=1)
def _all_question_points() -> dict[str, list[KeyPoint]]:
    from .interview_role_bank import question_points

    return {**QUESTION_POINTS, **question_points()}


def key_points(question: dict) -> tuple[list[KeyPoint], str]:
    """The model key points for one interview question, and where they came from."""
    text = _normal(str(question.get("question") or ""))
    for prefix, points in _all_question_points().items():
        if text.startswith(prefix):
            return points, "question"
    topic = str(question.get("topic") or "")
    if topic in TOPIC_GUIDES:
        return TOPIC_GUIDES[topic], "topic"
    return STAR if topic in {"", "general"} else TOPIC_GUIDES["technical_judgment"], "topic"


def matches(point: KeyPoint, answer: str) -> bool:
    return bool(_compiled(point["cues"]).search(answer or ""))


def public(points: list[KeyPoint]) -> list[str]:
    """Key points as plain text (for HR and the AI judge; never sent to candidates)."""
    return [point["point"] for point in points]
