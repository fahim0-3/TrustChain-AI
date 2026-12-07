import test from 'node:test';
import assert from 'node:assert/strict';
import {reviewTasks,compareReports,claimsDiffer} from '../.test-build/reviewTools.js';

const claim={claim_id:'claim-1',field_name:'amount',value:'1250.00',currency:'INR',verification_status:'unverified'};
const baseline={case_id:'case-1',decision_id:'d1',decision:'MANUAL_REVIEW',trust_score:77,reasons:['Needs source verification'],
  missing_evidence:[],contradictions:[],audit:{verdict:'INSUFFICIENT',findings:['Verify source']},
  policy_checks:[{policy:'core',status:'PASS',required_evidence:['amount','vendor']}],
  documents:[{evidence_id:'doc-1',filename:'invoice.pdf',extraction_status:'complete'}],
  score_breakdown:{components:{verification:0,source_reliability:.9},approve_threshold:80},
  input_snapshot:{payload:{case:{claims:[claim]}}},versions:{policy_hash:'hash-1'}};

test('checklist shows all simultaneous blockers with source actions',()=>{
  const report={...baseline,missing_evidence:['vendor'],contradictions:[{claim_a_id:'claim-1',rationale:'Totals disagree'}],
    documents:[{evidence_id:'doc-1',filename:'scan.pdf',extraction_status:'ocr_required'}]};
  const tasks=reviewTasks(report,[claim],false);
  assert.deepEqual(tasks.map(task=>task.id),['document-doc-1','missing-vendor','claim-claim-1','conflict-0']);
  assert.equal(tasks[2].claim.claim_id,'claim-1');
  assert.equal(tasks[3].target,'claim-claim-1');
});
test('updated reviews require analysis, never client-side approval',()=>{
  const tasks=reviewTasks(baseline,[{...claim,verification_status:'verified'}],true);
  assert.deepEqual(tasks.map(task=>task.id),['reanalyze']);
  assert.equal(baseline.decision,'MANUAL_REVIEW');
});
test('rejected optional claims still block review and absent sources lead to attachment',()=>{
  const report={...baseline,missing_evidence:['vendor'],documents:[]};
  const tasks=reviewTasks(report,[{...claim,field_name:'category',verification_status:'rejected'}],false);
  assert.equal(tasks[0].target,'case-attachment');
  assert.match(tasks[1].label,/Correct flagged/);
});
test('comparison uses both saved snapshots including values, review status, policies and sources',()=>{
  const after={...baseline,decision_id:'d2',decision:'APPROVE',trust_score:98,
    input_snapshot:{payload:{case:{claims:[{...claim,value:'1500.00',verification_status:'verified'}]}}},
    versions:{policy_hash:'hash-2'},score_breakdown:{...baseline.score_breakdown,source_reliability_inputs:{issuer:.8}}};
  const rows=compareReports(baseline,after);
  const amount=rows.find(row=>row.label.startsWith('invoice total'));
  assert.equal(amount.before,'1250.00 INR · unverified');
  assert.equal(amount.after,'1500.00 INR · verified');
  assert.equal(amount.changed,true);
  for(const label of ['Policy hash','Source reliability inputs','Decision','Trust score'])assert.ok(rows.find(row=>row.label===label).changed);
  assert.equal(baseline.input_snapshot.payload.case.claims[0].value,'1250.00');
});
test('comparison rejects other cases and does not invent legacy snapshot claims',()=>{
  assert.throws(()=>compareReports(baseline,{...baseline,case_id:'other'}),/same case/);
  const rows=compareReports({...baseline,input_snapshot:undefined},baseline);
  assert.ok(!rows.some(row=>row.label.startsWith('invoice total')));
});
test('added, removed, corrected and re-reviewed claims make the report stale',()=>{
  assert.equal(claimsDiffer([], [claim]),true);
  assert.equal(claimsDiffer([claim],[]),true);
  assert.equal(claimsDiffer([claim],[{...claim,value:'1500.00'}]),true);
  assert.equal(claimsDiffer([claim],[{...claim,verification_status:'verified'}]),true);
  assert.equal(claimsDiffer([claim],[{...claim}]),false);
});
