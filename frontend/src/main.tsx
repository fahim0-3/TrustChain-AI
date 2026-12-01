import React from 'react';
import { createRoot } from 'react-dom/client';
import { ShieldCheck, FilePlus2, Activity, RefreshCw } from 'lucide-react';
import { ReactFlow, Background, Controls, type Node, type Edge } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import './style.css';

const API = 'http://localhost:8001/api/v1';
const sessionKey = 'trustchain-session';
function apiFetch(input: RequestInfo | URL, init: RequestInit = {}) {
  const headers = new Headers(init.headers);
  const token = sessionStorage.getItem(sessionKey);
  if (token) headers.set('Authorization', `Bearer ${token}`);
  return fetch(input, {...init, headers});
}
type DocumentEvidence = { evidence_id: string; filename: string; extraction_status: string };
type Report = {
  decision_id: string;
  decision: 'APPROVE' | 'REJECT' | 'MANUAL_REVIEW';
  trust_score: number;
  reasons: string[];
  evidence_used: string[];
  claim_count?: number;
  documents?: DocumentEvidence[];
  missing_evidence: string[];
  contradictions: unknown[];
  proposed_decision: string;
  audit: {verdict: string; findings: string[]};
  score_breakdown: {components: Record<string, number>; approve_threshold: number};
};
type Claim = {claim_id: string; field_name: string; value: unknown; evidence_id: string};
type Metrics = { total_decisions: number; ledger: {valid: boolean; checked_events: number} };

function App() {
  const [session, setSession] = React.useState(sessionStorage.getItem(sessionKey) || '');
  const [password, setPassword] = React.useState('');
  const [loginError, setLoginError] = React.useState('');
  const [title, setTitle] = React.useState('');
  const [caseId, setCaseId] = React.useState('');
  const [file, setFile] = React.useState<File | null>(null);
  const [report, setReport] = React.useState<Report | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [notice, setNotice] = React.useState('');
  const [metrics, setMetrics] = React.useState<Metrics | null>(null);
  const [healthy, setHealthy] = React.useState(false);
  const [graph, setGraph] = React.useState<{nodes: Node[]; edges: Edge[]} | null>(null);
  const [selectedEvidence, setSelectedEvidence] = React.useState('');
  const [claims, setClaims] = React.useState<Claim[]>([]);
  const [verifiedDecision, setVerifiedDecision] = React.useState<Report['decision']>('APPROVE');
  const [replayClaimId, setReplayClaimId] = React.useState('');
  const [replayValue, setReplayValue] = React.useState('');

  async function refreshStatus() {
    try {
      const [status, summary] = await Promise.all([
        fetch('http://localhost:8001/health'), apiFetch(`${API}/dashboard/metrics`),
      ]);
      if (status.ok) setHealthy((await status.json()).status === 'ok');
      if (summary.ok) setMetrics(await summary.json());
    } catch { setHealthy(false); }
  }
  React.useEffect(() => { void refreshStatus(); }, []);

  async function signIn(event: React.FormEvent) {
    event.preventDefault();
    setLoginError('');
    try {
      const response = await fetch(`${API}/auth/session`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({password})});
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Sign-in failed');
      sessionStorage.setItem(sessionKey, data.access_token);
      setSession(data.access_token);
      setPassword('');
      await refreshStatus();
    } catch (error) { setLoginError(error instanceof Error ? error.message : 'Could not sign in.'); }
  }

  function signOut() {
    sessionStorage.removeItem(sessionKey);
    setSession('');
    setReport(null);
    setClaims([]);
  }

  async function create() {
    setBusy(true);
    setNotice('');
    try {
      const created = await apiFetch(`${API}/cases`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: title || 'Expense review' }),
      });
      if (!created.ok) throw new Error('Could not create case');
      const currentCase = await created.json();
      setCaseId(currentCase.id);
      if (file) {
        const form = new FormData();
        form.append('file', file);
        const uploaded = await apiFetch(`${API}/cases/${currentCase.id}/documents`, { method: 'POST', body: form });
        if (!uploaded.ok) {
          const error = await uploaded.json();
          throw new Error(error.detail || 'Document upload failed');
        }
      }
      const analyzed = await apiFetch(`${API}/cases/${currentCase.id}/analyze`, { method: 'POST' });
      if (!analyzed.ok) throw new Error('Analysis failed');
      const analyzedReport = await analyzed.json();
      setReport(analyzedReport);
      setVerifiedDecision(analyzedReport.decision);
      const evidenceResponse = await apiFetch(`${API}/cases/${currentCase.id}/evidence`);
      if (evidenceResponse.ok) setClaims((await evidenceResponse.json()).claims);
      const graphResponse = await apiFetch(`${API}/cases/${currentCase.id}/graph`);
      if (graphResponse.ok) {
        const raw = await graphResponse.json();
        const types = new Map<string, number>();
        const nodes: Node[] = raw.nodes.map((item: {id:string;type:string;label:string;text?:string}) => {
          const index = types.get(item.type) ?? 0;
          types.set(item.type, index + 1);
          const rank = {Case:0,Document:1,Chunk:2,Claim:3,Entity:4,Policy:4}[item.type as 'Case'|'Document'|'Chunk'|'Claim'|'Entity'|'Policy'] ?? 4;
          return {id:item.id,position:{x:rank*240,y:index*110},data:{label:item.label,sourceText:item.text},style:{width:190,border:'1px solid #b8d0c7',borderRadius:8,padding:8,fontSize:12,background:'#fff'}};
        });
        setGraph({nodes,edges:raw.edges.map((edge:{source:string;target:string;type:string},index:number) => ({id:`edge-${index}`,source:edge.source,target:edge.target,label:edge.type,style:{stroke:'#7b9d91'}}))});
      }
      await refreshStatus();
      setNotice('Analysis completed. Evidence remains linked to its source.');
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not reach the API.');
    } finally {
      setBusy(false);
    }
  }

  async function submitFeedback() {
    if (!report) return;
    setBusy(true);
    try {
      const response = await apiFetch(`${API}/decisions/${report.decision_id}/feedback`, {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({verified_decision:verifiedDecision, verified_by:'Workspace reviewer', note:'Verified in the TrustChain review workspace.', evidence:report.evidence_used.slice(0,1)}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not record verified outcome');
      setNotice(`Verified outcome recorded. ${data.matches_prediction ? 'It matches' : 'It differs from'} the recorded decision.`);
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not record feedback.'); }
    finally { setBusy(false); }
  }

  async function runReplay() {
    if (!report || !replayClaimId || !replayValue.trim()) return;
    setBusy(true);
    try {
      const response = await apiFetch(`${API}/decisions/${report.decision_id}/replay`, {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({reason:'Reviewer counterfactual from the decision workspace.', overrides:[{claim_id:replayClaimId, normalized_value_json:{value:replayValue}}]}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not run replay');
      setNotice(`Replay result: ${data.decision}. ${data.replay.change_detected ? 'The decision changed.' : 'The decision stayed the same.'}`);
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not run replay.'); }
    finally { setBusy(false); }
  }

  const pending = report?.documents?.filter(d => d.extraction_status !== 'complete').length ?? 0;
  if (!session) return <main className="auth-shell"><form className="auth-card" onSubmit={signIn}>
    <div className="brand"><ShieldCheck/><span>TrustChain<span className="light"> AI</span></span></div>
    <h1>Workspace sign in</h1><p>Enter the local demo password to open this review workspace.</p>
    <label>Demo password<input type="password" autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} required /></label>
    <button type="submit">Sign in</button>{loginError && <p role="alert" className="login-error">{loginError}</p>}
    <small>For local demo use only. Configure the password in the project environment.</small>
  </form></main>;
  return <main>
    <aside>
      <div className="brand"><ShieldCheck/><span>TrustChain<span className="light"> AI</span></span></div>
      <nav><a className="active"><Activity/> Overview</a><a><FilePlus2/> New decision</a><a><RefreshCw/> Audit ledger</a></nav>
      <div className="sidefoot">Evidence first. Decisions you can inspect.</div>
    </aside>
    <section className="content">
      <header><div><small>TRUST & CONTROL / WORKSPACE</small><h1>Decision intelligence</h1><p>Review expense claims against their evidence and policy.</p></div><div className="header-actions"><span className="pill"><i/> {healthy ? 'SYSTEM READY' : 'SYSTEM UNAVAILABLE'}</span><button className="secondary-button" onClick={signOut}>Sign out</button></div></header>
      <div className="metrics">
        <article><small>TOTAL DECISIONS</small><strong>{metrics?.total_decisions ?? '—'}</strong><span>Stored in this workspace</span></article>
        <article><small>TRUST SCORE</small><strong>{report ? `${report.trust_score}%` : '—'}</strong><span>Heuristic, not probability</span></article>
        <article><small>LEDGER INTEGRITY</small><strong className="green">{metrics ? (metrics.ledger.valid ? 'Verified' : 'Invalid') : 'Unavailable'}</strong><span>{metrics?.ledger.checked_events ?? 0} events checked</span></article>
      </div>
      <div className="grid">
        <article className="panel">
          <div className="panelhead"><div><small>START A REVIEW</small><h2>New decision</h2></div><FilePlus2/></div>
          <label>Case name<input value={title} onChange={e => setTitle(e.target.value)} placeholder="e.g. March travel reimbursement"/></label>
          <label>Evidence document<input type="file" accept=".txt,.csv,.json,.pdf,.png,.jpg,.jpeg" onChange={e => setFile(e.target.files?.[0] || null)}/></label>
          <p className="hint">Text, CSV, JSON, PDFs, and images are extracted. Documents with unreadable text stay in review.</p>
          <button disabled={busy} onClick={create}>{busy ? 'Analyzing…' : 'Create case & analyze'}</button>
          {notice && <p className="notice">{notice}</p>}
        </article>
        <article className="panel result">
          <div className="panelhead"><div><small>LATEST RESULT</small><h2>{report ? 'Decision report' : 'Awaiting a case'}</h2></div><ShieldCheck/></div>
          {report ? <>
            <div className={`decision ${report.decision}`}>{report.decision.replace('_', ' ')}</div>
            <p>Proposal: <strong>{report.proposed_decision}</strong> · Independent audit: <strong>{report.audit.verdict}</strong></p>
            <div className="score-breakdown"><strong>Trust score breakdown</strong>{Object.entries(report.score_breakdown.components).map(([name, value]) => <div key={name}><span>{name.replaceAll('_',' ')}</span><span>{Math.round(value * 100)}%</span></div>)}<small>Approval threshold: {report.score_breakdown.approve_threshold}%</small></div>
            <p>{report.reasons?.[0]}</p>
            <dl>
              <dt>Evidence sources</dt><dd>{report.evidence_used.length}</dd>
              <dt>Parsed facts</dt><dd>{report.claim_count ?? 0}</dd>
              <dt>Documents awaiting extraction</dt><dd>{pending}</dd>
              <dt>Missing evidence</dt><dd>{report.missing_evidence.join(', ') || 'None detected'}</dd>
              <dt>Contradictions</dt><dd>{report.contradictions.length}</dd>
            </dl>
            <a className="link" href={`${API}/decisions/${report.decision_id}/export`} target="_blank" rel="noreferrer">Export audit report ↗</a>
          </> : <p className="muted">Create a case to see its evidence based recommendation, policy checks and audit status.</p>}
        </article>
      </div>
      {report && <article className="panel learning-panel"><div className="panelhead"><div><small>LEARNING & INVESTIGATION</small><h2>Verify and replay</h2></div><RefreshCw/></div>
        <div className="learning-grid"><section><h3>Verified outcome</h3><label>Confirmed result<select value={verifiedDecision} onChange={event => setVerifiedDecision(event.target.value as Report['decision'])}><option value="APPROVE">Approve</option><option value="REJECT">Reject</option><option value="MANUAL_REVIEW">Manual review</option></select></label><button disabled={busy} onClick={submitFeedback}>Record verified outcome</button></section>
        <section><h3>Counterfactual replay</h3><label>Claim to correct<select value={replayClaimId} onChange={event => setReplayClaimId(event.target.value)}><option value="">Select a claim</option>{claims.map(claim => <option key={claim.claim_id} value={claim.claim_id}>{claim.field_name}: {String(claim.value)}</option>)}</select></label><label>Corrected value<input value={replayValue} onChange={event => setReplayValue(event.target.value)} placeholder="Enter corrected evidence value"/></label><button disabled={busy || !replayClaimId || !replayValue.trim()} onClick={runReplay}>Run replay</button></section></div>
        {notice && <p className="notice" role="status">{notice}</p>}
      </article>}
      {graph && <article className="panel graph-panel"><div className="panelhead"><div><small>EVIDENCE EXPLORER</small><h2>Source graph</h2></div></div><p className="hint">Select a chunk or claim to inspect its source text.</p><div className="graph-canvas"><ReactFlow nodes={graph.nodes} edges={graph.edges} fitView onNodeClick={(_, node) => setSelectedEvidence(String(node.data.sourceText ?? node.data.label ?? ''))}><Background/><Controls/></ReactFlow></div>{selectedEvidence && <p className="source-text">{selectedEvidence}</p>}</article>}
      <footer>Prototype · rules are deterministic · uploaded documents are treated as evidence only {caseId && <span>· Case {caseId.slice(0, 8)}</span>}</footer>
    </section>
  </main>;
}

createRoot(document.getElementById('root')!).render(<App/>);
