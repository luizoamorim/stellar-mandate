# TASK-007 · I-04 · Recovery policy for uncertain writes

Base `a0b10cd4a4a945e8f97e04feddb97af1d1cfe368`, local branch `fix/task-007-i04-recovery`, merged into the release candidate by commit `d787a5b`. The change answers a finding of the independent review of phase 2 R3: an acknowledgment of an uncertain write covered later attempts that nobody had seen (section 1). Everything here is offline. The plan still has `network_writes_allowed=false`, and the uploads keep `blocked_by: I-04` until the project owner decides otherwise.

## 1. What was wrong

The acknowledgment of an uncertain write (`--acknowledge-unknown`) was recorded by the pair (run, step). After attempt 1 of `upload_executor` was acknowledged, an interrupted attempt 2 of the same step was covered by the old record, and `_other_runs_guard` returned an empty list. In practice, one acknowledgment applied to attempts that the operator never saw.

## 2. Identity of an attempt

An acknowledgment covers **one** attempt, identified by five fields:

| Field | Source |
| --- | --- |
| `run_id` | run directory |
| `step` | step id in the plan |
| `attempt` | attempt number (`attempts_log[-1].attempt`) |
| `started_at` | start time, recorded before any effect |
| `tx_hash` | hash printed by the CLI in that attempt, or `null` if nothing was printed |

The uncertain attempt of a step is always the **last** one, the same one that `deploy reconcile` resolves. Any difference in any field is another attempt and needs a new acknowledgment: a new number, a hash that appears or changes, a rewritten start time. A `running` step with no attempt record, which only exists if the manifest was edited by hand, has a null `attempt`. It stays uncertain and never equals a real attempt.

The manifest records each acknowledgment with `binding: "attempt/v1"` and the list `attempts` (step, attempt, start, hash, condition). Old entries, with only `steps` and no `binding`, **cover nothing**: they are kept as history, and the next evaluation asks for the acknowledgment again.

## 3. Submission boundary

Every write attempt records the `submission` marker, always durably (atomic swap with fsync) and **before** the state changes:

| Value | When | What it proves |
| --- | --- | --- |
| `not_started` | recorded together with the attempt, after the write checks | no process able to sign or send was started |
| `started` | recorded immediately **before** the Stellar CLI starts | from here on the attempt may have been sent |

A write attempt without a marker, coming from a manifest older than this change, counts as `started`. If recording `started` fails, the CLI is not started and the disk still shows `not_started`, which is true. Validation refuses a printed hash together with `not_started`, and refuses the marker on steps that do not write.

## 4. Interruptions

| Moment of the interruption | State on disk | For other runs | When the run itself resumes |
| --- | --- | --- | --- |
| Before the `started` marker | `running`, `not_started` | not uncertain; with a live lock it is a write in progress | attempt marked `interrupted`, the step goes back to `pending` and is repeated in a new attempt, through every write lock (`rerun_after_presubmission_interrupt`) |
| After `started`, with no hash recorded | `running`, `started`, null hash | uncertain (`interrupted`), token `RUN/STEP#N@none` | the step becomes `unknown`; without a hash there is no way to bind a terminal response. Ways out: abandonment, or acknowledgment by the other runs |
| After the hash is recorded | `running` or `unknown`, `started`, hash | uncertain, token `RUN/STEP#N@<hash>` | the step becomes `unknown`, and `deploy reconcile` requires a terminal response for that hash |
| Live process holding the run lock | any write `running` | write in progress: refused, no acknowledgment possible | — |

Nothing is resent automatically after `started`, not even with `--retry-failed`.

## 5. Terminal proof and expiry

Terminal proof is the same as in R1, unchanged: `deploy reconcile` with the `getTransaction` response for the hash printed in the current attempt.

- `SUCCESS` resolves as `succeeded`, checking every expectation of the step.
- `FAILED` resolves as `failed_onchain`. A new attempt only with an explicit `--retry-failed`.
- `not_submitted` still requires a validity window recorded **before** sending and a `NOT_FOUND` response that covers it. The current CLI path does not record that window, so this outcome remains unreachable (limit **I-04-W**, §9).

An acknowledgment does not expire with time. It expires by identity: it applies only to the attempt it names. When that attempt is resolved by a terminal response, the acknowledgment is no longer needed and stays in the manifest as history. A new attempt of the same step never inherits an acknowledgment.

The `NOT_FOUND` query of an attempt that ended `unknown` is recorded in `confirmation` with a null `ledger`. The manifest schema did not accept this record and now accepts it. The strict profile still requires `SUCCESS` or `FAILED` for resolved steps.

## 6. Acknowledgment

`--acknowledge-unknown` applies to `deploy run` and `deploy resume` and accepts two forms:

- **`RUN_ID`:** acknowledges every uncertain attempt of that run **as it is now**, each one recorded with its own identity. It does not cover a new attempt of a step that this run has already acknowledged: in that case the command requires the attempt token, so that a script repeating the same `--acknowledge-unknown RUN_ID` cannot cover new attempts without someone seeing them.
- **`RUN_ID/STEP#N[@TX_HASH|@none]`:** acknowledges exactly one attempt. The hash part is optional in the input, but the recorded identity always includes the hash and the start time. A token that matches no uncertain attempt still unacknowledged is refused: an earlier attempt cannot stand for a later one, and the hash must match.

`mt7 deploy uncertain` lists, offline, the uncertain attempts of every run on the network with their tokens. The refusal messages also show the token of each attempt.

The evaluation happens at three moments:

1. when a run is created;
2. when a run is resumed, where what that run has already acknowledged is not asked again;
3. **before every write**, without accepting a new acknowledgment. An uncertain attempt that appears in another run after the run was opened refuses the write (`NetworkWriteRefused`). Resuming re-evaluates and asks for the explicit acknowledgment.

An acknowledgment:

- does not change the acknowledged run, not a single byte of its manifest;
- does not authorize a resend, neither in the acknowledged run nor in this one;
- does not free the namespace and does not undo a possible inclusion.

## 7. Abandonment

`mt7 deploy abandon --run-id <id> --note "…"` records `abandoned` in the manifest, with time, note, effect and the list of uncertain attempts at that moment.

From then on:

- the run never resumes (`deploy resume` is refused, with or without `--retry-failed`) and never writes again, because the write check also refuses an abandoned manifest;
- abandonment is refused while a live process holds the run lock, and it cannot be repeated.

Abandonment **resolves nothing**:

- the uncertain attempts stay uncertain for every other run and appear as `(abandoned)` in the messages;
- the namespace stays occupied, because the same deployer, network and namespace give the same addresses;
- a later inclusion of the transaction is still possible.

Reconciling the attempts of an abandoned run is still allowed. Reconciliation only records facts and, with a terminal response, ends the uncertainty for the other runs.

## 8. Operational sequence

1. **Interrupted write or exit 7:**
   - `mt7 deploy status --run-id <id>` shows the state, the hash and the `submission` marker;
   - `mt7 deploy uncertain` lists the uncertain attempts on the network.
2. **With a hash:** query `getTransaction` for that hash and run `deploy reconcile` with the terminal response.
3. **Without a hash, or without a terminal response:** decide between waiting and abandoning. To continue with another run, use another namespace and explicitly acknowledge each attempt (`--acknowledge-unknown RUN/STEP#N@…`).
4. **Resume:** `deploy resume` re-evaluates everything. An interruption before submission is repeated, and an interruption after it becomes `unknown`.
5. **Never:**
   - edit the manifest to change the state;
   - reuse the namespace of a run with an uncertain write.

## 9. Limits that remain

- **I-04-W, validity window:** without a submission path that fixes and records the window before sending, an attempt with no hash or no terminal response can never be declared not sent. The way out is abandonment with a new namespace. Solving this requires choosing and validating on the network a flow such as build, sign and send, which is outside the scope of this change.
- **Local lock:** the run lock is a file with a pid, valid on this machine and in this state directory. Two state directories, or two machines with the same deployer, do not see each other.
- **Manifests are local and editable:** the protection applies to whoever uses `mt7`. Manual editing is not detected beyond the consistency checks.
- **The RPC source is not authenticated.** The terminal response is bound to the hash, not signed by the network.

## 10. What did not change

- **Write locks:** the eight conditions of the `WriteGuard` are unchanged, and the ninth (I-04) only adds refusals.
- **`network_writes_allowed`:** still `false`.
- **Plan:** `infra/testnet/deploy-plan.json` byte for byte, SHA-256 `ab28e538…`, 68 steps. The uploads keep `blocked_by: I-01, I-04`.
- **Contracts and delivery:** the `task-004` and `task-005` artifacts, the ABI, the namespaces (default `v2`, `v1` reserved), C-01 and the 22 delivery vectors were not touched.
- **Manifest schema:** it only gained optional fields and now accepts the `NOT_FOUND` observation. Earlier manifests remain valid.
