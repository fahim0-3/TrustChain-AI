export type ReviewClaim = {
  claim_id: string; field_name: string; value: unknown; verification_status: string;
  currency?: string | null; document_id?: string | null; page?: number;
};
export type ReviewReport = {
  decision_id: string; case_id?: string; decision: string; trust_score: number;
  missing_evidence: string[]; contradictions: unknown[]; reasons: string[];
  documents?: {evidence_id: string; filename: string; extraction_status: string}[];
  policy_checks?: {policy: string; status: string; action?: string; required_evidence?: string[];
    invalid_evidence?: string[]; explanation?: string}[];
  audit: {verdict: string; findings: string[]}; workflow_errors?: string[];
  score_breakdown: {components: Record<string, number>; approve_threshold: number;
    source_reliability_inputs?: Record<string, number>; weights?: Record<string, number>};
  versions?: {policy_hash?: string; policy_bundle?: string};
  input_snapshot?: {sha256?: string; payload?: {case?: {claims?: ReviewClaim[]}}};
};
export type ReviewTask = {id: string; label: string; detail: string; target: string; claim?: ReviewClaim; field?: string};
export const fieldLabel = (field: string) => ({vendor:'supplier',invoice_id:'invoice number',amount:'invoice total',
  payment_amount:'payment amount',manager_approval:'manager approval'}[field] || field.replaceAll('_',' '));

export function reviewTasks(report: ReviewReport, claims: ReviewClaim[], stale: boolean): ReviewTask[] {
  const tasks: ReviewTask[] = [];
  for (const document of report.documents || []) {
    if (document.extraction_status !== 'complete') tasks.push({id:`document-${document.evidence_id}`,
      label:`Inspect unreadable source: ${document.filename}`, detail:`Extraction status: ${document.extraction_status.replaceAll('_',' ')}. This document requires manual review. Attach supporting evidence if useful; it does not clear the original extraction block. Use a new case for a readable replacement.`, target:'case-attachment'});
  }
  for (const field of new Set(report.missing_evidence)) {
    if (!claims.some(claim => claim.field_name === field)) tasks.push({id:`missing-${field}`,
      label:`Add missing ${fieldLabel(field)}`, detail:'Use the original source to supply this field, or attach evidence that contains it.', target:report.documents?.length?'source-review':'case-attachment', field});
  }
  const required = new Set((report.policy_checks || []).filter(check => check.status !== 'NOT_APPLICABLE')
    .flatMap(check => check.required_evidence || []));
  for (const claim of claims) {
    if (claim.verification_status === 'rejected' || (required.has(claim.field_name) && claim.verification_status !== 'verified'))
      tasks.push({id:`claim-${claim.claim_id}`, label:`${claim.verification_status === 'rejected' ? 'Correct flagged' : 'Verify'} ${fieldLabel(claim.field_name)}`,
        detail:claim.verification_status === 'rejected' ? 'Correct or replace the unsupported value, then confirm it against its source.' : 'Compare the extracted value with the original document before confirming.', target:`claim-${claim.claim_id}`, claim});
  }
  for (const [index, raw] of report.contradictions.entries()) {
    const conflict = raw as {status?: string; rationale?: string; claim_a_id?: string};
    if (conflict.status !== 'resolved') tasks.push({id:`conflict-${index}`, label:'Reconcile conflicting evidence',
      detail:conflict.rationale || 'Compare the conflicting source records, correct unsupported claims, and run a new analysis.',
      target:conflict.claim_a_id ? `claim-${conflict.claim_a_id}` : 'source-review',
      claim:claims.find(claim => claim.claim_id === conflict.claim_a_id)});
  }
  for (const check of report.policy_checks || []) {
    if (check.action === 'REJECT' || check.action === 'MANUAL_REVIEW' || check.invalid_evidence?.length)
      tasks.push({id:`policy-${check.policy}`, label:`Review policy: ${check.policy}`,
        detail:check.explanation || 'Inspect this policy finding and provide supporting evidence where appropriate.', target:'policy-findings'});
  }
  if (report.workflow_errors?.length) tasks.push({id:'processing',label:'Review processing failures',
    detail:report.workflow_errors.join(', '),target:'policy-findings'});
  if (!stale && report.audit.verdict !== 'AGREE' && !tasks.length)
    tasks.push({id:'audit',label:'Inspect the independent audit',detail:report.audit.findings.join(' '),target:'policy-findings'});
  if (!stale && report.trust_score < report.score_breakdown.approve_threshold && !tasks.length)
    tasks.push({id:'score',label:'Review the low trust score',detail:'Inspect the score components and source track record. Evidence changes require a new decision.',target:'policy-findings'});
  if (stale) tasks.push({id:'reanalyze',label:'Create a new decision from updated evidence',
    detail:'The displayed report is a saved snapshot. Reanalysis applies the current evidence without changing that snapshot.',target:'source-review'});
  return tasks;
}

function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`;
  if (value !== null && typeof value === 'object') return `{${Object.entries(value).sort(([a],[b])=>a.localeCompare(b))
    .map(([key,item])=>`${JSON.stringify(key)}:${canonical(item)}`).join(',')}}`;
  return JSON.stringify(value) ?? 'not recorded';
}
export function claimsDiffer(saved: ReviewClaim[] | undefined, current: ReviewClaim[]): boolean {
  if (!saved) return false;
  const summarize=(claims:ReviewClaim[])=>claims.map(claim=>({id:claim.claim_id,value:claim.value,
    currency:claim.currency??null,status:claim.verification_status})).sort((a,b)=>a.id.localeCompare(b.id));
  return canonical(summarize(saved))!==canonical(summarize(current));
}
export type ComparisonRow = {label: string; before: string; after: string; changed: boolean};
export function compareReports(before: ReviewReport, after: ReviewReport): ComparisonRow[] {
  if (!before.case_id || before.case_id !== after.case_id) throw new Error('Choose two saved decisions from the same case.');
  const rows: ComparisonRow[] = [];
  const add = (label: string, left: unknown, right: unknown, format = (value: unknown) => typeof value === 'string' ? value : canonical(value)) => {
    rows.push({label,before:format(left),after:format(right),changed:canonical(left)!==canonical(right)});
  };
  add('Decision',before.decision,after.decision);
  add('Trust score',before.trust_score,after.trust_score,value=>`${value} / 100`);
  add('Audit verdict',before.audit.verdict,after.audit.verdict);
  add('Audit findings',before.audit.findings,after.audit.findings);
  add('Evidence documents',before.documents,after.documents);
  add('Policy bundle',before.versions?.policy_bundle,after.versions?.policy_bundle);
  add('Policy hash',before.versions?.policy_hash,after.versions?.policy_hash);
  add('Missing evidence',before.missing_evidence,after.missing_evidence);
  add('Conflicts',before.contradictions,after.contradictions);
  add('Policy findings',before.policy_checks,after.policy_checks);
  add('Decision reasons',before.reasons,after.reasons);
  const beforeClaims = before.input_snapshot?.payload?.case?.claims;
  const afterClaims = after.input_snapshot?.payload?.case?.claims;
  if (beforeClaims && afterClaims) {
    const left = new Map(beforeClaims.map(claim=>[claim.claim_id,claim]));
    const right = new Map(afterClaims.map(claim=>[claim.claim_id,claim]));
    const show = (claim: ReviewClaim | undefined) => claim ? `${String(claim.value)}${claim.currency ? ` ${claim.currency}` : ''} · ${claim.verification_status}` : 'Absent from snapshot';
    for (const id of new Set([...left.keys(),...right.keys()])) {
      const a=left.get(id), b=right.get(id);
      const fields = (claim: ReviewClaim | undefined) => claim && {value:claim.value,currency:claim.currency ?? null,status:claim.verification_status};
      rows.push({label:`${fieldLabel((b || a)!.field_name)} · ${id.slice(0,8)}`,before:show(a),after:show(b),changed:canonical(fields(a))!==canonical(fields(b))});
    }
  }
  for (const key of new Set([...Object.keys(before.score_breakdown.components),...Object.keys(after.score_breakdown.components)]))
    add(`Score component: ${key.replaceAll('_',' ')}`,before.score_breakdown.components[key],after.score_breakdown.components[key],
      value=>typeof value === 'number' ? `${Math.round(value*10000)/100} / 100` : 'Not recorded');
  add('Source reliability inputs',before.score_breakdown.source_reliability_inputs,after.score_breakdown.source_reliability_inputs);
  add('Score weights',before.score_breakdown.weights,after.score_breakdown.weights);
  add('Approval threshold',before.score_breakdown.approve_threshold,after.score_breakdown.approve_threshold);
  return rows;
}
