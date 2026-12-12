# Implementation checkpoint — 12 December 2026

## v0.3 reviews and report evidence

The original queue is preserved. A left-panel Reviews & reports page mirrors its live actions and provides an opt-in encrypted archive, notes, filters, selection and XLSX export. Stored outcomes distinguish pending, human-confirmed, rejected, uncertain, expired and cleared evidence. Excel exports embed both images, include capture/model/policy provenance and offer printable comparison panels. This implements report preparation; it does not establish new recognition results.

Persistence uses the existing key with encrypted SQLite payloads (500 records maximum); capture defaults off. Live review TTL remains unchanged. Participant deletion purges associated saved evidence, while exported files/backups need separate retention management. Exports contain up to 100 selected/filtered records and are not encrypted. See the README for detailed lifecycle semantics.

The v0.3 Python suite had 32 passing tests. Two added browser scenarios cover synchronized review, saved notes/history, XLSX download and mobile report controls; current CI results provide the rendered-browser evidence for a commit.

## v0.2 workspace update

The complete frontend now includes guided capture, camera selection, separate image testing, contextual enrollment, encrypted enrollment reference crops, side-by-side human review, a searchable participant gallery, session activity/export, settings/help dialogs and a keyboard command palette. `python run.py` prepares and opens the complete application. Image and camera evidence remain separate: one snapshot versus at least three usable live observations. Camera Stop retains pending reviews until expiry; Clear removes transient evidence.

The v0.2 Python/API suite had 22 passing tests. A seven-scenario Playwright suite and GitHub Actions workflow check real-model browser flows, synthetic camera access, denied-permission recovery and responsive layout. Browser verification for each commit is recorded by the workflow; do not infer success from merely providing the test suite.


## Authoritative project sources

- `final synopsis (2)-4.docx` — approved aim, three objectives and methodology.
- `AI_Face_Recognition_Research_Implementation_Framework(1).docx` — controlled demonstrative boundary, model comparison strategy and experimental discipline.
- `Face_Recognition_Springer_Research_Report(1).docx` — proposed bounded-evidence controller, compatible galleries, causal evaluation, separate terminal outcomes and research work packages.

The supplied originals are unchanged. No source manuscript or measured research result has been rewritten by this implementation.

## Objective-to-code mapping

| Objective | Implemented foundation | Remaining evidence and implementation |
| --- | --- | --- |
| O1: Robust recognition under environmental variation | Detection/alignment, fixed encoder, exact search, quality gates, bounded quality/recency pooling and explicitly consented multi-view templates, unknown/ambiguous/insufficient-evidence handling | Recorded-video causal replay; E0 single frame and E1 best/uniform/quality pooling; stronger encoders; pose/occlusion assessment; strong tracking; diverse buffers; calibrated controller; held-out condition tests |
| O2: Fairness and privacy | Consented pseudonymous enrollment, authenticated local access, encrypted templates/audit, active template deletion, opt-in encrypted sampled frame evidence | Consented subgroup labels, group error/coverage/delay, measured bias mitigation, retention controls, centralized versus federated learning, participant-level differential privacy/accountant, attack protocol and held-out attack tests |
| O3: Practical effectiveness | Candidate queue, confirm/reject/uncertain review, recorded reviewer time and decision, provisional deduplication per temporary track | Independent ground truth, multi-frame review evidence, camera-hour exposure accounting, passage deduplication, reviewer study, workload and time-to-decision comparison |

These foundations do not establish full completion of any PhD objective. Fairness analysis is not bias mitigation, encryption is not differential privacy, and a technical demonstration does not measure population crime reduction.

## Engineering choices

YuNet/SFace/OpenCV provide a low-dependency, licensed CPU starting point for the laptop camera. This is an engineering substitute for the manuscript's initially suggested exported ONNX Runtime reference, and does not select the final research encoder. The exact model revision and SHA-256 digests are pinned. SFace's embeddings are incompatible with unrelated ArcFace/AdaFace/EdgeFace embeddings even when dimensions happen to agree. A future encoder gets its own gallery and calibration.

The buffer holds 12 normalized observations; v0.4 combines the last eight with bounded quality and recency weights, with separate current-frame support. Explicitly consented views are retained separately per identity. The proposed diverse retention and streaming controller are not implemented or claimed as novel here. Geometry selects track associations; abrupt incompatible embeddings start a new buffer without using nominated gallery identities to merge tracks. This simple guard is an engineering precaution pending tracking experiments.

## Next milestones and exit evidence

| Milestone | Work | Exit evidence |
| --- | --- | --- |
| Laptop acceptance | Run setup/doctor and first consenting capture on the actual OS, CPU, RAM and integrated camera | Camera feasibility, actual processing distributions, face size and failure notes |
| Reproducible baseline | Add timestamped recorded-video replay input, frozen manifests, passage annotations, E0/E1 comparison and complete causal-policy calibration | Traceable development curves, TPIR/FPIR with complete passage denominators |
| Research controller | Compare best frame, uniform pool, quality pool and diversity retention; add track-consistency and ambiguity state | Development ablations with compatible fixed encoders and matched budgets |
| Stronger models and NVIDIA | Select GPU from measured memory/workload, implement ONNX Runtime CUDA or TensorRT adapter, separate compatible galleries | Native/export parity, numerical drift checks, recalibration and sustained profiling |
| Responsible-AI experiments | Group mitigation, federated/private training and presentation-attack work packages | Measured utility/coverage/privacy/attack records |
| Frozen final test and controlled pilot | Freeze models/galleries/policy; independent sessions and camera holdout; reviewer workflow study | Participant-clustered comparisons, full failure taxonomy and publication-ready records |

NVIDIA purchase/model selection is deliberately deferred until the laptop workload is measured. Installing a CUDA package alone does not accelerate this OpenCV CPU adapter. No GPU performance, multiple-stream capability, attack resistance or validated recognition accuracy is claimed.

## Engineering checks

- Automated tests exercise open-set and ambiguity handling, invalid vectors, bounded buffers, track expiry/contamination safeguards, encryption, consent, deletion, authentication, input bounds, stale enrollment, review expiry, poor-quality outcomes and complete evaluation denominators.
- Real model smoke check: the pinned YuNet and SFace files loaded, detected a face in an upstream OpenCV sample, produced a unit-normalized 128-dimensional embedding, and returned no detections on a blank image. See `model-smoke-check.json`. This is an inference check, not a recognition benchmark.
- Testing environment: Linux, Python 3.12.16, CPU only. `requirements-tested.txt` records exact installed versions. Target laptop/Windows, real webcam and NVIDIA checks are pending.
- The hosted browser cannot access the execution workspace localhost. An isolated Playwright server/browser suite is supplied and run through GitHub Actions; use its current run result as the rendered-browser evidence. Physical-camera behavior still requires the target laptop.

## Inputs needed for later evidence gates

Laptop OS/CPU/RAM, camera feasibility, approved consent/recruitment arrangements, expected gallery size and streams, primary FPIR operating point, maximum decision delay, compute budget and institutional protocol. These do not block the code foundation; final acceptance criteria and experiment design depend on them.


## v0.4 evidence foundation

Automatic rotating operational logs and explicit encrypted recorded tests now retain all processed-outcome metadata and sampled original/annotated JPEGs, with source/model/policy/gallery provenance, local chain/hash verification and portal export. This supplies a traceable capture foundation; causal replay, independent passage annotations and research claims remain open. See [CPU reliability and evidence guide](CPU_RELIABILITY_EVIDENCE.md).

Current validation: 49 Python tests and 11 real-model Chromium scenarios. Check the Verify application workflow for the matching commit. Laptop-specific Windows and physical-camera acceptance, GPU profiling and research accuracy remain unverified.
