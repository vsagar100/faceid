# PhD AI Face Recognition — Laptop Baseline v0.1

This is the first implementation milestone for **AI-Enabled Face Recognition Under Real-Life Conditions for Crime Control**. It implements a local, consent-based engineering baseline for the approved project. The research contribution and full PhD evaluation remain to be implemented and measured.

## What runs now

- Browser access to the laptop's integrated webcam; no separate camera or NVIDIA GPU required for this baseline.
- YuNet detection and five-landmark SFace alignment/128-dimensional embeddings through OpenCV CPU inference.
- Short-lived geometric tracks with an appearance consistency guard, a bounded 12-observation buffer and uniform pooling.
- Exact cosine gallery search with candidate, unknown, ambiguous, empty-gallery and insufficient-evidence states.
- Participant enrollment with research IDs and an explicit consent acknowledgement, encrypted templates and deletion.
- Human confirmation, rejection or uncertainty, with encrypted audit records. A machine nomination alone does not create a demonstrative alert.
- Processing latency display and an offline passage-level evaluation utility with participant-clustered intervals.

Model weights are downloaded separately, about 39 MB in total. The `models` command downloads them from a pinned official OpenCV repository revision and verifies file sizes and SHA-256 digests. Python dependency installation and the initial model download require internet access. Camera analysis runs locally.

## Start on Windows (PowerShell)

Install Git and 64-bit Python 3.12, then open PowerShell. These commands clone the `dev` branch and avoid requiring PowerShell script activation:

```powershell
git clone --branch dev --single-branch https://github.com/vsagar100/faceid.git
cd faceid
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-tested.txt
.\.venv\Scripts\python.exe -m pip install -e . --no-deps
.\.venv\Scripts\python.exe -m face_research.cli models
.\.venv\Scripts\python.exe -m face_research.cli doctor
.\.venv\Scripts\python.exe -m face_research.cli serve
```

Open the **complete private URL printed in the terminal**, including its `#token=...` fragment, in Chrome or Edge. Start the camera and allow the browser's camera permission. If a page reload loses the connection key, reopen that complete terminal URL. Keep the terminal running; Ctrl+C stops the server.

## Start on Linux

```bash
git clone --branch dev --single-branch https://github.com/vsagar100/faceid.git
cd faceid
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-tested.txt
.venv/bin/python -m pip install -e . --no-deps
.venv/bin/python -m face_research.cli models
.venv/bin/python -m face_research.cli doctor
.venv/bin/python -m face_research.cli serve
```

For a different local port, append `--port 8766`. If a system lacks OpenCV's shared libraries, install its distribution's OpenGL/GLib runtime packages. Windows N editions may require Microsoft's Media Feature Pack for browser camera access. Windows and physical webcam compatibility need verification on the target laptop; the automated checks here ran on Linux Python 3.12.

## First controlled demonstration

1. Record the participant's actual research consent outside the app. The checkbox acknowledges that record; it is not a complete consent-management system.
2. Start the camera, keep one participant in frame and use good lighting with a clearly visible face.
3. Wait for at least three usable observations. Enter a research ID such as `P001`, acknowledge consent and click **Enroll current participant**.
4. Stop and restart the camera for a separate capture. A matching track can enter the review queue. Confirm, reject or choose **Unsure** using independently known participant identity.
5. Test a consenting non-enrolled participant. Weak usable matches remain unknown; poor frames remain insufficient evidence. Neither creates an alert.
6. Delete an enrolled participant using the gallery button. Active buffers and pending reviews are cleared along with the stored template.

This demonstration establishes functionality, not accuracy. Same-session self-matching is unsuitable as a research result. The UI presents a probe crop and research ID; a full reviewer study also needs authorized enrollment reference images, multiple supporting frames and independently established ground truth. Those reviewer-study features are a later milestone.

## Important settings and limitations

The default cosine threshold **0.45**, identity gap **0.06**, minimum **3** usable observations, quality gates and tracking thresholds are **provisional engineering settings**. They have not been calibrated to a project FPIR. A similarity score is not a probability. A one-person gallery has no distinct second candidate; no ambiguity margin can be measured in that case.

The UI samples a frame approximately 250 ms after the previous response, at up to 640×480. This is a single-camera, single-operator baseline. Browser sampling, model processing, video capture FPS and completed track decisions are different quantities. Displayed p95 is over the last 120 backend processing measurements; it excludes browser capture/encoding and network time.

Tracks expire after a two-second observation gap. The appearance guard prevents some abrupt mismatches but does not establish robust crowd tracking. Short tracks can generate separate nominations for the same passage. Current low-quality frames cannot reuse earlier embeddings to create a new nomination. Review crops are bounded to 32 items and expire after 120 seconds, with background cleanup within approximately five more seconds. Stop clears them immediately after any in-flight request completes.

The prototype binds to `127.0.0.1`, uses a random per-run API key, rejects cross-origin API requests and requires no cloud account. Do not expose it through a public tunnel or change the bind address for multi-user use. Authentication, role management, retention policies, secure transport and deployment hardening for such use are separate work.

## Stored data

The first run creates `data/` with `gallery.enc`, `audit.enc.jsonl` and a local encryption key. No camera video or raw frames are written by the app. Pending probe crops and decrypted vectors exist temporarily in process memory and the authorized browser.

Fernet provides authenticated encryption at rest. With the default local key beside the encrypted files, protection depends on the user's OS account and disk access controls; it does not protect against someone who obtains the whole folder or compromised process memory. POSIX file permissions are applied where supported. A key can instead be supplied through `FACE_RESEARCH_KEY` as a valid Fernet key. Set it consistently **before the first run** and keep it outside the data directory. Losing the original key makes stored records unreadable. No key rotation is implemented yet.

Deletion removes the active participant template and transient evidence. The encrypted audit retains pseudonymous enrollment/deletion/review events. There is no automatic audit retention or backup deletion policy in this milestone. Do not publish `data/`, keys, face crops or decrypted audit exports. Ordinary cosine search decrypts authorized templates in RAM; it does not operate on ciphertext. Encryption is distinct from federated learning and differential privacy.

Inspect audit records locally, when authorized:

```powershell
.\.venv\Scripts\python.exe -m face_research.cli audit
```

## Validation and evaluation

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Use one CSV row for **every independently annotated person passage**, including passages with failed detection or insufficient evidence. Required columns:

| Column | Meaning |
| --- | --- |
| passage_id | Unique person-passage opportunity, not individual frame ID |
| participant_id | Ground-truth participant cluster ID, including non-enrolled people |
| enrolled | `1` for enrolled, `0` for non-enrolled |
| true_id | Enrolled research ID; empty for non-enrolled |
| predicted_id | Candidate identity; empty when no nomination occurred |
| outcome | `candidate`, `unknown`, `insufficient_evidence` or `failure` |

```powershell
.\.venv\Scripts\python.exe -m face_research.evaluate passages.csv --output results/run.json
```

This utility evaluates frozen final machine outcomes and retains failures in denominators. It is not a full streaming replay or calibration tool. Do not export per-frame UI states directly as independent passage rows, or use reviewer confirmations as ground truth. The live demo does not yet generate independently annotated passage outcomes. Bootstrap intervals can be degenerate with tiny samples or zero errors and do not justify very-low-FPIR claims.

See `docs/IMPLEMENTATION_STATUS.md` for objective mapping, next milestones and measured-check boundaries. Third-party model notices are in `models/`; upstream references are in `docs/SOURCES.md`.
