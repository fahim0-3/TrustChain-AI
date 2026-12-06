# Five-minute judge walkthrough

Use synthetic data throughout. The upload and analysis are real application requests. The scenario and any manually entered feedback outcome are test data, not a real supplier record or external business outcome.

## Before recording

- Start `docker compose up --build` and wait for `/health` to report ready.
- Open `http://localhost:5173` and sign in with the local `demo-reviewer` account configured in `APP_USERS_JSON`.
- Use the synthetic fixture only. Do not show personal, customer, or supplier data.
- Keep the browser at a desktop width and zoom the evidence graph before recording.
- Register a clearly synthetic issuer reference such as `demo-supplier-<unique-run-id>` and select it as the document issuer. This lets the later synthetic attribution demonstrate the issuer reliability path; use a new reference for each recorded run.

## Timed flow

| Time | Presenter action | What to point out |
| --- | --- | --- |
| 0:00–0:25 | Introduce TrustChain AI and the expense-review problem. | The challenge is SNH-AI-05: each decision needs evidence, provenance, conflicts, uncertainty, and a later outcome. |
| 0:25–1:00 | Choose **Clean approval** in the Guided scenario lab, register/select the synthetic issuer if needed, then **Create case & analyze**. | A unique invoice ID is generated. The normal backend upload, extraction, policy, audit, score, persistence, and graph requests run. |
| 1:00–1:35 | Read the initial decision report. | Show the proposal, independent audit, score components, extracted facts, missing evidence, and contradictions. Explain that the score is a heuristic, not a probability. |
| 1:35–2:20 | Compare the amount, vendor, and invoice ID with the **Original document** preview beside their source excerpts. Click **Confirm from source** for each, then **Create new decision from reviewed evidence**. | Reviewer actions enter the hash ledger. The new decision uses verified claims; the first report and snapshot remain in history. |
| 2:20–2:55 | Inspect the evidence graph and timeline. | Trace the source document to claims, verification events, policy checks, decisions, audit, and ledger. Download the JSON trace if time allows. |
| 2:55–3:40 | In this synthetic exercise only, record the predeclared test outcome **REJECT** for the sample APPROVE decision. Add a high-confidence source attribution tied to the cited invoice claim and label the rationale as a test scenario. | The mismatch is deliberately injected to demonstrate outcome feedback and issuer reliability updates. It is not evidence that a real supplier caused an error. |
| 3:40–4:20 | Select the category claim in **Counterfactual replay**, enter `prohibited`, and run replay. | The replay creates a separate result from the saved snapshot. The original decision and evidence remain intact. |
| 4:20–4:35 | Download the decision passport and show the confidence diagnostic and provider/workflow trace. | A portable report exposes provenance; score calibration stays unmeasured until 20 verified outcomes exist. |
| 4:35–4:50 | Open the audit ledger and show integrity. | Claim reviews, outcome, attribution, and replay appear in the append-only hash chain; the UI reports whether verification passed. |
| 4:50–5:00 | Close with measured evaluation limits. | 100/100 synthetic expected labels on `synthetic_v2`; this is not real-world accuracy or a live-LLM benchmark. |

## Presenter checks

- To demonstrate recovery from OCR omissions, upload the synthetic `fr-001.pdf` as a new case. Open its original page beside **Source review**, enter the visually confirmed supplier through **Add missing Supplier**, cite the page and source line, save, then **Confirm from source** with a review note. Create a new decision and compare its snapshot with the earlier manual review. Manager approval remains a separate evidence requirement for this high-value reimbursement; do not invent it to force approval.

- The selected clean approval file is `frontend/public/demo/invoice-valid.txt`; other lab cases cover conflicting payment, missing evidence, and instruction-like untrusted document text.
- The UI creates a unique invoice ID on each sample load to prevent duplicate warnings from previous runs.
- Only mark claims verified after comparing the displayed value and excerpt. The prerecorded automated smoke test attests to the known fixture values only.
- For a correction demonstration, save a changed value with a source-based reason. The review card shows the original extracted value beside the correction; confirm it and create a new decision on the same case.
- The replay category value must be `prohibited` to demonstrate the configured reject rule.
- **Case history** lists older cases beyond the ten shown on the overview and opens their latest operational decision. Counterfactual results do not enter that history or dashboard totals.
- If the app or database is reset, rerun the demo from the beginning. The demo writes real records to the local database and hash ledger.
- Do not call the injected outcome “verified ground truth.” Say “synthetic test outcome” while demonstrating it.
