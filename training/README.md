# Verified planner traces and local student training

Training data is private, opt-in, and derived from verified planner outcomes.
The production backend defaults to `teacher_only`; training and adapter files stay
on the laptop in a private directory outside Git.

## Lifecycle contract

The backend records a trace only when the user has enabled training consent. A
trace may describe a pending, rejected, cancelled, failed, corrected, undone,
or successful lifecycle. Only a `successful` trace with a non-empty backend
execution receipt and no correction/undo is eligible for the positive training
set. A teacher proposal, model prose, or unexecuted action is never ground
truth.

Raw rows expire after 90 days. Disabling consent deletes the user's raw rows;
the delete/export endpoints are user-scoped. Local exports are redacted and
include a SHA-256 manifest. Never publish raw traces, exports, credentials,
provider keys, Firebase service-account JSON, or personal conversations.

## Export and training handoff

Export through the authenticated user endpoint or the local service function
`export_training_traces(db, user_id, output_dir)`. Store the resulting files in
a private directory outside Git. Before training:

1. Inspect the manifest checksum and keep it with the private dataset.
2. Split records chronologically into train, validation, and held-out test sets.
3. Use eligible successful traces as positive examples; retain other lifecycle
   labels for safety/error evaluation, not imitation targets.
4. Remove revoked-consent data before rebuilding any derived dataset or adapter.
5. Train resumable QLoRA shards with replay samples; do not train each shard to
   convergence in isolation.
6. Evaluate JSON validity, guard compatibility, action correctness, ambiguity,
   unauthorized/duplicate mutation, safety, latency, and regression behavior.

Example local preparation commands:

```text
python training/export_traces.py private-export.json private-shards/
python training/train_qlora.py --manifest private-shards/manifest.json \
  --benchmark private-benchmark.json --output private-adapter/
```

`train_qlora.py` refuses to start without an explicit approved 4-bit benchmark,
CUDA, and the dedicated dependencies in `training/requirements.txt`. The
approximately 6 GB GPU should begin with a measured 3B model; a 5B experiment
requires its own successful benchmark. Checkpoints and raw exports must remain
outside Git and must record the base model, tokenizer, package versions,
hardware, seed, shard checksum, and metrics.

The production backend remains teacher-only until the student passes the
promotion gates. Student inference can never bypass preflight, confirmation,
ownership checks, execution receipts, or undo. Shadow mode never executes a
student proposal; canary mode is bounded to at most 5% and 200 requests within
seven days and requires manual promotion.
