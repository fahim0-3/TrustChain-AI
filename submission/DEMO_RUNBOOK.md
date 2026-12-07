# Five-minute judge walkthrough

Use synthetic data throughout. Uploads, analysis, reviews, feedback, and replay use real API requests and database records. The injected outcome demonstrates learning mechanics; it is not an external business outcome or evidence of real supplier misconduct.

## Prepare and rehearse

- Start `docker compose up --build` and wait for `/health` to report ready.
- Sign in as `demo-admin`, using the development password from `.env.example` or the configured `APP_ADMIN_PASSWORD`. Issuer registration and the ledger require admin permissions; a reviewer cannot complete this walkthrough.
- Run `python submission/demo_smoke.py --learning > /tmp/trustchain-learning-demo.json`. This creates distinct synthetic invoices, two registered issuers, an attributed source failure, an unrelated control, and a replay. It checks saved snapshots and ledger integrity. Each run registers fresh issuers; earlier rows remain in the demo database.
- Keep the JSON output beside the browser. Its baseline/after/control case and decision IDs identify the exact records to open from **Cases** or **Recent decisions**. The checked-in `learning-demo-result.json` is a historical local run, not a response fixture; rerun the command to create records on another database.
- Rehearse the full flow below. Use the saved learning cases for the second half rather than manually filling several forms on stage.
- If a Groq key is available, run `python evaluations/provider_smoke.py` with `LLM_PRIMARY_PROVIDER=auto` and `GROQ_API_KEY` configured. The default Groq model is supported. The script checks its explicitly verified synthetic fixture before making a provider call. A fallback returns exit code 1, missing configuration returns 2, and only a real successful provider response passing audit/gate returns 0. Keep credentials outside the recording.

## Timed flow

| Time | Presenter action | What judges should see |
| --- | --- | --- |
| 0:00–0:20 | Explain the expense-review problem. | A decision must expose its evidence, uncertainty, constraints, and later outcome. |
| 0:20–0:50 | Choose **Clean approval**, then **Create case & analyze**. | The ordinary upload/extraction/analysis API produces MANUAL_REVIEW until required claims are checked. |
| 0:50–1:35 | Compare invoice number, supplier, and amount with the **Original document**; confirm those three claims and create a new decision. | A new APPROVE snapshot; the earlier manual-review decision remains saved. Trust is a score out of 100. |
| 1:35–2:00 | Show one evidence path and the timeline. | Source document → claim → policy check → decision → independent audit. The auditor recomputes checks independently of the proposal but uses the same deterministic policy and contradiction engines. |
| 2:00–2:40 | Open the prepared **Synthetic submission demo** baseline decision and show its recorded synthetic outcome and attribution. | The initial verified-claim score is 98/100. A deliberately injected REJECT outcome plus a cited SOURCE attribution changes the registered issuer's reliability. The overview history identifies the originating decision. |
| 2:40–3:30 | Open **Synthetic learning after attribution**, then **Synthetic learning control**. Use the JSON score breakdowns to compare inputs. | Later same-issuer score 96.36/100 versus 98/100 before attribution; unrelated control stays 98/100. Verification, policy, and other score components stay constant. Both can remain APPROVE: confidence changed without forcing a threshold crossing. |
| 3:30–4:05 | Return to the baseline and run a category replay with `prohibited` (or show the saved replay). | A separate REJECT result; the operational decision and its snapshot remain intact. |
| 4:05–4:35 | Download the passport or JSON trace and open **Audit ledger**. | Portable provenance and a verified hash chain. Hosted-provider metadata reflects actual calls or fallback; missing tokens stay unreported. |
| 4:35–5:00 | State measured results and boundaries. | Cross-case learning and isolation work in a synthetic exercise. OCR quality and real-user impact still require independent validation. Twenty recorded outcomes only unlock descriptive diagnostics; they do not establish calibration. |

## Presenter checks

- Use English invoices. French and Arabic intake is currently unsupported; do not use the old French OCR recovery scenario.
- Only confirm real uploaded claims after inspecting the source. Automated smoke verification attests only to its known synthetic fixture values.
- For a correction demonstration, save a changed value with a source-based reason, verify it, and create a new decision; preserve the earlier snapshot.
- The replay category is `prohibited`, matching the configured reject rule. Replay has no operational feedback or reliability effect.
- **Cases** opens each case's latest operational decision. **Decision history** compares saved snapshots; **Recent decisions** can open an earlier result; the JSON output retains exact IDs even after they leave the overview's recent list.
- No model call is needed for the deterministic demonstration. Explicitly describe a skipped/unavailable provider rather than implying a live call occurred.
- The local report uses text invoices with embeddings disabled. Its time is one host observation, not a production latency or OCR benchmark. Do not present fixture accuracy as real-world accuracy.

## Optional demonstration of the local review tools

1. Analyze an English invoice and show all required source verifications in **What needs attention**. Follow **Inspect and resolve**, confirm the cited claims, then use **Create new decision**. The checklist never approves anything directly.
2. In **What changed between decisions?**, compare the earlier manual review with the new approval. Show saved verification statuses and the 77/100 → 98/100 score change. Toggle unchanged fields if useful.
3. Search a supplier word in **Find text in this case** and open the original matching page. Explain that this is local keyword search over extracted text, not a generated answer.
4. Select a previously uploaded file. Before a new case is created, show the exact duplicate warning and **Open existing case**. For a deliberate test copy, enter a synthetic reason and continue; its reason is saved in the audit event.
5. Attach a new document to the current case and show the stale-decision notice. A new analysis is required; the saved earlier report remains intact.

These are optional replacements for parts of the five-minute walkthrough, not extra steps to fit into the same recording.

## Finding the tools in the cleaned workspace

Start a fixture with **New case → Try a sample case**. Review the result in **Summary** and use **What needs attention** to open the right source action. **Source review** keeps original documents next to extracted facts; optional notes and corrections expand per fact. Save a new decision after changes. **Evidence** contains attachments and keyword search; **Decision history** compares immutable saved inputs. Outcome recording, attribution, and simulation are in **Outcomes & replay**. The graph, provider trace, and timeline are in **Audit & graph**. Download from the case header's **Export** menu. Issuers, insights, and the admin ledger are under **Workspace**.
