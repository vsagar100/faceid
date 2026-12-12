# CPU reliability and traceable test evidence — v0.4.0

## What changed and why

Close distance alone does not ensure recognition: a face can be clipped, strongly backlit, blurred or sufficiently turned to change its embedding. The screenshots supplied during development demonstrate intermittent nominations and failures; they do not reveal detector landmarks, input JPEGs or similarity histories. No measured accuracy gain is inferred from those screenshots.

| Change | Purpose and boundary |
| --- | --- |
| Up to five explicitly consented views per research ID | Compare against frontal and moderate side views, without forcing different poses into one enrollment vector. The best view scores each identity; the ambiguity gap still compares distinct identities. More templates can increase false nominations, so recalibrate using non-enrolled participants as well. |
| Quality and recency weighted last-eight observations | Reduce the influence of stale, poor observations. The temporary buffer remains bounded at 12. This engineering policy is uncalibrated; its benefit requires matched ablation tests. |
| Current-frame support plus two supporting nominations among the last three usable/rejected observations | Prevent an old pooled identity persisting when the present face no longer supports it. Camera enrollment still requires three usable observations. Image tests remain single observations. |
| Quality measured on the aligned central face | Reduce background influence on brightness/sharpness estimates. Clipped faces and unreliable eye landmarks produce explicit reasons. Pose proxy is a heuristic, not a calibrated angle. |
| Optional higher-detail camera processing | Choose balanced up-to-640×480 or up-to-1280×720 in Engine & settings; restart camera. Higher detail costs CPU time and cannot recover invisible features. The browser awaits each inference; no growing frame queue is introduced. |
| Cached enrollment arrays | Avoid rebuilding normalized gallery templates for every frame. Cache invalidates on every enrollment change. |

Cosine threshold **0.45**, distinct-identity margin **0.06**, encoder weights and model embedding space remain unchanged. The policy identifier changes to `cpu-multiview-temporal-v2-uncalibrated`. The compatible model identifier retains its historical `mean12-v1` suffix to preserve existing galleries; aggregation is now explicitly recorded in policy/provenance. A new encoder will require a separate gallery. Existing encrypted enrollments remain usable; adding real moderate left/right views is recommended. No automatic template updates, invented restoration or automatic alerts are added.

## Start collecting evidence

1. Stop the previous app, then run `git pull --ff-only origin dev` and `python run.py` in the existing repository. Python 3.11–3.13 is supported; 3.12 is recommended. Keep the existing `data` directory and encryption key.
2. Enroll a consenting participant with the whole face inside the frame. Capture a separate moderate left or right view, choose **Add enrollment viewpoint**, select the existing ID and view label, and acknowledge consent. Keep all views of one identity under the same ID. Up to five total views are permitted. Use independently captured views; duplicate photographs do not add pose diversity.
3. Select **Start recorded test** in Workspace or Diagnostics & tests. Enter a descriptive test label, research IDs, lighting, pose, occlusion, optional measured distance and camera label. Acknowledge permission from everyone visible: original evidence includes full backgrounds and bystanders. Enrollment is frozen while recording.
4. Reproduce good and difficult cases; allow each pose time to generate several processed observations. Do not stop a test simply because a failure occurs. The visible recording status shows processed-observation and captured-image counts. Pausing the camera or clearing the transient queue does not end the recorded test. A processed observation is an inference request, not every frame emitted by the physical camera.
5. **Stop recording**, open Diagnostics & tests, then **View captures**. Open original and annotated images, inspect metadata, **Verify integrity**, and **Download evidence ZIP**. Verification/export rejects damaged or incomplete captured evidence. Save the ZIP to approved study storage and separately record its hash/custody. Export and review regularly, before quotas are reached.

The original Workspace Review queue and Reviews & reports / Excel exports remain. Report capture retains nominated face crops; recorded tests separately retain successes, unknowns, insufficient evidence, no-face frames and runtime failures. Enable the relevant mechanism before testing: old frames cannot be recovered retrospectively.

## Storage and records

For the user's current checkout, default files are beneath `D:\Sagar\Study\acad proj\phd\face recognition\faceid\data`. The virtual environment is its sibling `.venv` under `faceid`, not inside `data`. The CLI can select another data root using `--data`; the launcher uses `data`.

| Location | Content and retention |
| --- | --- |
| `data/logs/application.jsonl` plus `.1`–`.5` | Automatic UTF-8 structured JSON operational log, 5 MB per file, six files total. UTC timestamps, severity, version, run ID, correlation request ID, route template, method/status, elapsed time, frame outcome/count, sanitized exception class and stack locations. No tokens/headers, images, embeddings, research IDs, free text or exception messages. Older operational records rotate; download them after test campaigns. |
| `data/audit.enc.jsonl` | Existing encrypted audit metadata: consent/enrollment, nominations, review, deletion, image access and exports. No automatic audit expiration/rotation; manage under study retention. Inspect using the authorized local audit CLI. This older audit stream has no external signature or hash chain. |
| `data/gallery.enc` | Encrypted compatible identity templates and reference crops, including separately labeled additional views. |
| `data/reviews.sqlite3` | Existing opt-in encrypted candidate evidence/history and notes, with embedded-image Excel export. |
| `data/experiments/ledger.sqlite3` | Encrypted test contexts, immutable configuration/gallery snapshot, per-processed-frame metadata, final count and authenticated chain head. Random IDs/sequence/index information remain visible. Restart marks an active prior test interrupted. |
| `data/experiments/<test-id>/*.enc` | Encrypted original input JPEG and pipeline-annotated JPEG pairs. Images sampled once per second, at decision-state changes, for every uploaded image, and for processing failures. This is not continuous video recording. |
| `data/local.key` | Default local Fernet key; required to decrypt all saved gallery/audit/report/test data. Never commit or include it in evidence exports. An externally supplied `FACE_RESEARCH_KEY` is supported consistently across runs. |

Each processed valid JPEG within an active test gets a random frame ID, server UTC, untrusted browser-supplied capture UTC, HTTP correlation ID, input SHA-256, source/dimensions, tracking ID, final outcome, current-frame decision, nearest identities/scores, ambiguity, quality metrics/reasons and observation count. Metadata distinguishes pipeline time excluding evidence persistence from total backend processing time. Browser encoding, network and the interval between requests are outside pipeline latency. Operational HTTP elapsed time supplies separate request timing. Invalid/oversized requests receive logged HTTP rejection; malformed JPEGs cannot supply a valid image. Startup errors are logged after the log directory opens; inability to open that directory is a terminal startup failure.

Session provenance records application source digests, pinned model asset hashes, Python/OpenCV/OS/CPU count, exact policy/quality/pooling/sampling configuration, gallery version and an encrypted gallery snapshot. The protected snapshot preserves templates/reference images used by that test; it is never exposed by status/list APIs. Evidence exports omit embeddings but include enrollment reference JPEGs and the snapshot hash. Template count, not just identity count, affects score distributions.

Original evidence means the exact JPEG received by the backend. The browser resizes and JPEG-encodes camera frames and uploaded PNG/JPEG/WebP files before sending them; this is not an untouched copy of the source file or a camera sensor raw image. Annotated captures are rendered by the pipeline, not OS/browser screenshots. Keep original study source files separately if required by the protocol.

## Encryption, integrity and custody

Fernet authenticated encryption protects image and ledger payloads at rest. Authorized local portal requests decrypt them for viewing, with same-origin/token checks and `Cache-Control: no-store`. Plain operational logs contain only restricted technical metadata. Temporary decrypted data necessarily exists in RAM/browser memory.

The default key is stored beside the encrypted data. Use OS account permissions and disk encryption, and keep a separately controlled backup of the key. POSIX mode bits are applied where supported; they are not a Windows ACL policy. Anyone obtaining both the data and key can decrypt it. Do not rotate, delete or substitute the key during this release; automated key rotation and centralized key management are not implemented. Back up the complete stopped application data folder, and protect any backed-up key separately. Copying a live SQLite database without a consistent backup method is not recommended.

Recorded-test ciphertext events form an HMAC-SHA256 chain. Verification checks sequence, chain, encrypted final head/count, frame/capture indices, decrypted image hashes and unindexed image files left by an interrupted write. Image writes flush/fsync; SQLite commits event and session count/head in one transaction. A crash can still leave an incomplete session, which is reported instead of silently repaired into purported complete evidence. A local chain detects modification/deletion but is not an externally timestamped, independently signed forensic record and cannot prove integrity against someone holding the key or deleting an entire test. Export hash manifests and keep separately governed copies/custody records if stronger evidence is needed.

ZIP export contains `session.json`, `observations.jsonl`, `observations.csv`, `verification.json`, captures, enrollment references, `SHA256SUMS.txt` and interpretation notes. It is decrypted, as are existing Excel exports. Limit distribution and retention under the study consent. ZIP CSV rows are correlated frame observations; they are not evaluator passage rows and must not be passed directly to the passage-level evaluator as independent trials.

## Retention and failure handling

Global recorded-test limits are **20 sessions, 100,000 observed frames, 1,000 captured pairs and 500 MB of encrypted image assets**. The 500 MB bound excludes SQLite metadata, audit and operational logs; those require disk monitoring/retention as well. Recording stops visibly on a quota or write/read failure, and no new image is claimed saved. Recognition can continue. A new session does not reclaim space: export then explicitly delete old sessions. Evidence export may use substantial RAM up to the bounded collection size; export smaller sessions on low-memory laptops.

No automatic deletion silently discards recorded evidence. Delete tests through the portal when the approved retention period ends. Deleting a participant also deletes sessions naming that participant in context or including their frozen gallery snapshot, plus associated candidate reports and transient review evidence. This deliberately removes a whole affected test, not a partial chain. It does not identify unlisted people in backgrounds or recall exports/backups. Secure erasure of SSD/backups is not claimed. The app should be stopped before filesystem maintenance.

## Repeatable CPU evaluation before GPU selection

Create a frozen development protocol with consented enrolled and non-enrolled participants; keep validation/final-test identities and sessions appropriately separate. Use separate enrollment and probe capture sessions. Record a condition matrix: frontal/moderate-left/moderate-right, even light/backlight/low light, uncovered/partial occlusion, measured distances (including approximately 0.6 m where physically appropriate), stationary/motion and camera detail setting. Keep the whole face visible for normal-pose comparisons; label clipped-head tests separately rather than removing failures from the analysis.

Assign independent person-passage ground truth outside the recognition output. A test's participant list and pose/lighting tags are operator context, not verified per-frame identity labels. Unknown/no-face/quality rejection/runtime failure must remain in denominators. Report time to stable correct nomination, missed passages, incorrect nominations, non-enrolled false nominations and coverage, using participant/passage units and uncertainty rather than treating repeated frames as independent samples. Review confirmations are not independent identity ground truth.

For a causal improvement claim, compare legacy single-template/uniform pooling against multi-view and new pooling using the same held-out recordings, encoder, budgets and frozen policy; multi-view enrollment must use a fixed protocol. This release records traceable live observations; it does not yet implement a recorded-video replay/ablation runner. Collect failures for subsequent analysis instead of changing thresholds after looking at the final test. GPU evaluation must use the same conditions and compatible encoder to distinguish throughput improvements from model changes.

## Synopsis mapping and deployment limits

This release supplies capture provenance for robustness experiments and privacy-conscious local handling. It does not establish fairness/bias mitigation, federated learning, differential privacy, liveness/spoof resistance, crowd tracking, crime reduction, extreme-pose recognition, statistical accuracy or NVIDIA performance. Those require their own methods and measured evidence. The portal remains a loopback single-operator demonstrator; enterprise deployment also requires organizational identity/RBAC, centrally managed keys, off-device immutable log collection, backup/restore drills, monitoring, documented retention and transport hardening. No certification or complete enterprise compliance is claimed.
