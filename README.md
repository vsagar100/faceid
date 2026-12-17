# FaceID Research Studio

A complete local face-recognition research application: a responsive frontend, FastAPI backend, real YuNet/SFace inference, encrypted participant gallery and human review workflow. Version **0.4.0** is the laptop-first demonstrative baseline for the PhD project.

## Start the whole application

Install **64-bit Python 3.11–3.13** (3.12 recommended) and Git, then run:

```powershell
git clone --branch dev --single-branch https://github.com/vsagar100/faceid.git
cd faceid
python run.py
```

On Linux/macOS, use `python3 run.py`. On Windows you can also double-click `start.bat` after cloning.

The launcher creates `.venv`, installs the pinned dependencies on first run, downloads and verifies the two model files (about 39 MB total), starts the backend and opens the connected frontend. Internet access is needed for initial installation/model download. Keep the terminal open while using the application; Ctrl+C stops the engine.

**No frontend build is needed to run the app.** HTML, CSS and JavaScript are bundled with the Python package and served by the same local FastAPI process. Node is used only for optional browser tests.

If the browser does not open, use the complete private URL printed in the terminal, including `#token=...`. The access key is retained only in the current browser tab. A server restart creates a new key. If Python is installed under a different command, use that command to invoke `run.py`.

```powershell
# Optional: choose a different port or suppress browser opening
python run.py --port 8767 --no-browser
```

## Apple Silicon (M-series Mac)

Clone the Apple Silicon branch separately. Use native ARM64 Python 3.12, not
Rosetta; `python3 -c "import platform; print(platform.machine())"` should print
`arm64`.

```bash
git clone --branch feature/apple-silicon --single-branch https://github.com/vsagar100/faceid.git faceid-mac
cd faceid-mac
python3 run.py --backend cpu
```

The CPU reference remains the default. To explicitly request Apple acceleration:

```bash
python3 run.py --backend coreml
.venv/bin/python -m face_research.cli doctor --backend coreml
```

The experimental Core ML path uses ONNX Runtime for SFace feature extraction;
YuNet detection, face alignment and all existing quality/decision logic remain
on the CPU. Core ML is configured for CPU/GPU eligibility (not Neural Engine)
and may execute some operations on the CPU. Startup compares a deterministic
non-biometric probe against the CPU reference and verifies that at least one
SFace operation was delegated to Core ML. If verification fails, startup stops;
explicitly use `--backend cpu` instead. Provider availability in doctor alone
does not prove acceleration. The runtime shown in the status and recorded-test
provenance identifies the selected backend, not per-operation GPU utilization.

Core ML uses a separate `data/apple-coreml` gallery and a runtime-specific model
identifier. Re-enroll consented participants for comparison; do not merge
templates or reuse calibrated thresholds without equivalence testing.
Use the same independent test observations and compare latency, FPS and
recognition results separately. No NVIDIA-equivalent performance or accuracy
gain is claimed. Physical Mac camera acceptance and GPU profiling are required.
If the browser camera is denied, allow the chosen browser in System Settings >
Privacy & Security > Camera, then reload the private local URL.

## What the interface includes

| Area | Behavior |
| --- | --- |
| Workspace | Live camera or image testing, device selection, mirror preview, face overlays and measured session metrics |
| Capture assistant | Contextual guidance on lighting, face detail, usable observations and readiness to enroll |
| Enrollment | Research-ID validation, duplicate-ID prevention, recorded-consent acknowledgement and encrypted reference crop |
| Human review | Side-by-side probe/reference evidence, cosine score, observation source, expiry, confirm/reject/uncertain actions |
| Participants | Searchable gallery, encrypted references and explicit deletion confirmation |
| Reviews & reports | Synchronized live queue, encrypted opt-in evidence archive, UTC/source/outcome filters, reviewer notes and Excel export with embedded images |
| Diagnostics & tests | Automatic operational logs, explicit encrypted test recording, all outcome types, original/annotated captures, integrity verification and evidence ZIP export |
| Activity | Real session events, completed-review counts and metadata-only JSON export |
| Quick actions | Ctrl/⌘ K command menu, keyboard navigation and contextual action availability |
| Help and settings | Guided first test, connection recovery, actual runtime information and provisional policy details |

The interaction design uses familiar contextual controls, progressive disclosure, explicit uncertain/error states and keyboard support. It is a custom application; it does not claim compliance with an unspecified official OpenAI UI framework. No external model API is required by the recognition pipeline.

## Your first end-to-end test

1. Open the application. Choose **Live camera** and allow camera access, or choose **Test an image** and select a JPEG/PNG/WebP image of a consenting participant. You can also drop an image on the capture area.
2. Follow the **Capture assistant** until enrollment is ready. Camera mode needs three usable observations; image mode uses one independent snapshot.
3. Click **Enroll participant**, enter a research ID such as `P001` and acknowledge the participant's recorded consent to store a template and reference crop.
4. Capture a **separate observation** or use another image. A qualifying candidate enters the review queue; a person outside the gallery can remain unknown. Poor evidence remains insufficient rather than being forced into an identity.
5. Compare the new observation and enrollment reference. Confirm a demonstrative alert, reject the candidate or mark it uncertain.
6. Open **Activity** to inspect real events or export session metadata. Open **Participants** to search or delete an enrollment.

Stop pauses camera capture and clears the active tracking buffer. Pending review crops remain available for up to two minutes. **Clear capture** removes active and pending evidence; explicitly saved report records remain until deleted. Closing/reloading the page releases the browser camera. Background cleanup expires abandoned transient evidence. Recorded tests continue until explicitly stopped or application shutdown.

Image tests never masquerade as multi-frame evidence: every image analysis starts a fresh single-observation track. Reusing the same image validates functionality only; it cannot establish recognition accuracy. Browser-visible figures are measured processing/session values, not benchmark accuracy claims.

## CPU reliability and recorded test evidence

Version 0.4 adds up to five consented enrollment views per ID, quality/recency pooling, current-frame support, aligned-face quality checks and optional higher-detail camera processing. Existing compatible enrollments are preserved. Defaults remain uncalibrated; no measured accuracy gain is claimed.

Application logs are automatic under `data/logs`. Use **Start recorded test** before reproducing misses to save encrypted metadata for every processed frame and sampled full-frame images, including no-face/unknown/rejected/error outcomes. Stop recording, then open **Diagnostics & tests** to inspect, verify and export. Gallery enrollment is frozen during recording. Protect the encryption key and decrypted exports.

See [CPU reliability and evidence guide](docs/CPU_RELIABILITY_EVIDENCE.md) for exact paths, sampling/retention limits, security boundaries, upgrade steps and a controlled testing protocol.

## Review evidence and Excel reports

The original workspace **Review queue** retains its layout and actions. The new **Reviews & reports** item in the left navigation offers the same pending queue and a second **Evidence history** view. A decision in either place updates both.

- **Save new candidate evidence** is off by default. Enable it only where the study consent covers retaining probe images. It saves new candidate crops, the exact enrollment-reference snapshot, capture context and subsequent review outcomes in encrypted local storage. It applies to future candidates; use **Save current pending evidence** to retain the current queue.
- Live review still expires after two minutes. Saved evidence remains reportable as **Expired** when unreviewed, or **Cleared** when its transient session is reset. Confirmed/rejected/uncertain outcomes remain distinct. Expired/cleared records cannot be retrospectively turned into a live confirmation. Existing already-expired crops cannot be recovered.
- Search research IDs/notes, filter by outcome/source/UTC date, select rows across pages, and add a reviewer label or report notes. Saving notes explicitly retains that evidence, even if automatic capture is off.
- **Export Excel** exports the pending view, the filtered history, or the selected rows. Choose a title and optional prepared-by label. The workbook contains **Overview**, **Review evidence**, **Report panels** and **Provenance** sheets. Probe/reference images are embedded as actual workbook images, not external links. The evidence table is filterable, and the comparison panels have page breaks for report printing.
- A report export is limited to 100 records; narrow filters or use selected rows for larger collections. The encrypted archive holds up to 500 records. When full, saving stops with an explicit message while live review continues; existing evidence is never silently overwritten. Exporting an unsaved pending item does not automatically retain it on the server.
- Saved evidence lives in `data/reviews.sqlite3`; its payloads and capture setting are encrypted with the existing local key. Only random evidence identifiers remain outside the encrypted payload. The capture setting survives a restart; unresolved prior-session pending records become expired. SQLite connections are closed after each operation for Windows compatibility.
- Delete individual evidence with its confirmation dialog. Deleting a participant also removes associated saved report evidence and all pending session evidence. Pseudonymous audit events remain. Downloaded files and filesystem backups are not recalled or securely erased; manage those under the study retention policy.

The Excel file is **not encrypted** and contains face images. Keep it within the authorized report audience. Notes and titles are written as literal text, including formula-like inputs. Similarity scores and reviewer decisions are not accuracy measurements or independent identity ground truth. The original **Activity → Export session** JSON still excludes images and embeddings.

## What runs behind the interface

- YuNet detection with five-landmark SFace alignment and 128-dimensional embeddings, on **OpenCV CPU** by default; the Apple branch offers experimental Core ML SFace inference.
- Geometry-based temporary tracking, an appearance consistency guard and quality/recency pooling of the last eight observations in a bounded 12-observation buffer.
- Exact cosine gallery search with candidate, unknown, ambiguous, insufficient-evidence and empty-gallery states.
- Versioned, encrypted participant templates, authorized reference thumbnails and encrypted audit events.
- Input-size bounds, random per-run API access key, same-origin controls and loopback-only serving.
- Passage-level offline evaluation utility that preserves failures in the denominator and clusters uncertainty by participant.

Default cosine **0.45**, distinct-identity gap **0.06**, quality gates and tracking settings are provisional engineering values. They have not been calibrated to project FPIR. A score is a similarity, not a probability. A one-person gallery has no distinct second candidate with which to measure ambiguity.

NVIDIA acceleration, stronger recognition models, the proposed research controller, federated/private learning, fairness mitigation and presentation-attack evaluation remain separate work packages. Merely installing CUDA does not accelerate this CPU adapter. A new incompatible encoder needs its own gallery and calibration.

## Automated checks

Python/API and decision tests:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

On Linux/macOS use `.venv/bin/python`. Test data directories are temporary and disposable.

The browser suite launches a **separate real-model server** and isolated Chromium session, then checks frontend-to-backend flows, image enrollment, reference comparison, human review, export, deletion, keyboard navigation, synthetic camera capture, permission recovery and mobile overflow. The public upstream image used by these engineering checks is downloaded transiently and is not a research dataset or redistributed participant record.

```powershell
# Requires Node.js 22+ in addition to the Python installation above
npm ci
npx playwright install chromium
.\.venv\Scripts\python.exe scripts/prepare_e2e.py
npm run test:e2e
```

For browser tests on Windows, activate the virtual environment first (`.\.venv\Scripts\Activate.ps1`) or put its `Scripts` directory on PATH, so Playwright's `python` command uses the installed application. On Linux use `source .venv/bin/activate`. The application launcher itself does not require environment activation.

GitHub Actions runs Python checks and browser tests on pushes to `dev`. The **Verify application** workflow uploads screenshots, an HTML report and failure traces as `browser-test-evidence` (7-day retention). The cloud browser in this chat cannot access the execution workspace's localhost; check the workflow results for rendered-browser validation of a given commit. Physical laptop webcam and Windows behavior still require a target-device acceptance run.

## Privacy and storage

`data/` contains encrypted templates, encrypted 160×160 enrollment reference crops, optional encrypted report/test evidence, encrypted audit records and rotating metadata-only application logs and, by default, a local encryption key. The consent acknowledgement explicitly includes saving that reference crop. Full-frame test images are retained only during an explicitly consented recorded test; continuous video is not recorded. Temporary probe crops and decrypted templates exist in the matching process and authorized browser memory.

Fernet provides authenticated encryption at rest. The default key sits beside the encrypted files, so protection relies on OS-account/disk access controls; obtaining the entire folder or process memory defeats that separation. POSIX file permissions are applied where supported. A valid Fernet key can instead be supplied through `FACE_RESEARCH_KEY` before first enrollment, consistently on every subsequent run. Losing the key makes saved data unreadable. Key rotation is not implemented.

Deleting a participant removes its active templates, reference crops, associated reports, recorded tests containing its context/gallery snapshot and transient evidence. Pseudonymous audit events remain; there is no automatic audit-retention or backup-purge policy. Do not publish `data/`, keys, face images or decrypted audit exports. The metadata-only export contains pseudonymous activity; its caption explains that it contains no images or embeddings.

The service binds to `127.0.0.1` for one local operator. Public hosting, multi-user role management and production transport/security hardening require additional work. Exact cosine search decrypts authorized vectors in RAM; encryption is distinct from differential privacy and does not search ordinary ciphertext.

## Offline research evaluation

Use independently annotated passages, with one CSV row for every person-passage opportunity, including failures:

| Column | Meaning |
| --- | --- |
| passage_id | Unique passage opportunity, not an individual frame |
| participant_id | Independent ground-truth participant cluster ID |
| enrolled | `1` for enrolled, `0` for non-enrolled |
| true_id | Enrolled ID; empty for non-enrolled |
| predicted_id | Nominated ID; empty if no nomination |
| outcome | `candidate`, `unknown`, `insufficient_evidence` or `failure` |

```powershell
.\.venv\Scripts\python.exe -m face_research.evaluate passages.csv --output results/run.json
```

The evaluator does not supply missing ground truth, calibrate a full streaming stopping policy or turn correlated frames into independent trials. Reviewer confirmation is not ground truth. Small-sample and zero-error bootstrap intervals may be degenerate and cannot justify extreme rare-error claims.

Hardware diagnostics: `.venv\Scripts\python.exe -m face_research.cli doctor`. Authorized local audit inspection: `.venv\Scripts\python.exe -m face_research.cli audit`.

Project alignment and remaining research work are in `docs/IMPLEMENTATION_STATUS.md`; model provenance/notices are in `docs/SOURCES.md` and `models/`. Original project manuscripts are unchanged.

