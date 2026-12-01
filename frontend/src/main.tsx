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
type RegisteredSource = {id:string;reference:string;display_name:string};
type Attribution = {id: string; category: string; contributors: {items: string[]; evidence: string[]}; confidence: number; rationale: string};
type LedgerEvent = {sequence_no: number; event_type: string; entity_id: string; previous_hash: string; event_hash: string; created_at: string};
type DecisionSummary = {decision_id:string;case_id:string;case_title:string;decision:Report['decision'];trust_score:number;created_at:string};
type Metrics = { total_decisions: number; ledger: {valid: boolean; checked_events: number; first_invalid?: number | null}; decision_counts:Record<string,number>; trust_score_distribution:Record<string,number>; policy_violations:number; feedback:{verified_outcomes:number;matched_predictions:number;accuracy_percent:number|null}; recent_decisions:DecisionSummary[] };
type TimelineEvent = {id:string;occurred_at:string;kind:string;label:string;details:string|null;entity_id:string|null};

function App() {
  const uploadInput = React.useRef<HTMLInputElement>(null);
  const [session, setSession] = React.useState(sessionStorage.getItem(sessionKey) || '');
  const [password, setPassword] = React.useState('');
  const [activeView, setActiveView] = React.useState<'overview' | 'ledger'>('overview');
  const [loginError, setLoginError] = React.useState('');
  const [title, setTitle] = React.useState('');
  const [caseId, setCaseId] = React.useState('');
  const [files, setFiles] = React.useState<File[]>([]);
  const [sources, setSources] = React.useState<RegisteredSource[]>([]);
  const [documentSource, setDocumentSource] = React.useState('');
  const [paymentSource, setPaymentSource] = React.useState('');
  const [sourceReference, setSourceReference] = React.useState('');
  const [sourceName, setSourceName] = React.useState('');
  const [paymentVendor, setPaymentVendor] = React.useState('');
  const [paymentInvoiceId, setPaymentInvoiceId] = React.useState('');
  const [paymentAmount, setPaymentAmount] = React.useState('');
  const [paymentCurrency, setPaymentCurrency] = React.useState('INR');
  const [paymentStatus, setPaymentStatus] = React.useState('');
  const [progressStage, setProgressStage] = React.useState('');
  const [report, setReport] = React.useState<Report | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [notice, setNotice] = React.useState('');
  const [metrics, setMetrics] = React.useState<Metrics | null>(null);
  const [healthy, setHealthy] = React.useState(false);
  const [graph, setGraph] = React.useState<{nodes: Node[]; edges: Edge[]} | null>(null);
  const [selectedEvidence, setSelectedEvidence] = React.useState('');
  const [claims, setClaims] = React.useState<Claim[]>([]);
  const [verifiedDecision, setVerifiedDecision] = React.useState<Report['decision']>('APPROVE');
  const [outcomeMatches, setOutcomeMatches] = React.useState<boolean | null>(null);
  const [attributionCategory, setAttributionCategory] = React.useState('SOURCE');
  const [attributionContributor, setAttributionContributor] = React.useState('');
  const [attributionConfidence, setAttributionConfidence] = React.useState(0.85);
  const [attributionRationale, setAttributionRationale] = React.useState('');
  const [attributions, setAttributions] = React.useState<Attribution[]>([]);
  const [ledgerEvents, setLedgerEvents] = React.useState<LedgerEvent[]>([]);
  const [ledgerTotal, setLedgerTotal] = React.useState(0);
  const [ledgerIntegrity, setLedgerIntegrity] = React.useState<Metrics['ledger'] | null>(null);
  const [replayClaimId, setReplayClaimId] = React.useState('');
  const [replayValue, setReplayValue] = React.useState('');
  const [timeline, setTimeline] = React.useState<TimelineEvent[]>([]);
  const [graphNodeFilter, setGraphNodeFilter] = React.useState('all');
  const [graphRelationFilter, setGraphRelationFilter] = React.useState('all');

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
  React.useEffect(() => {
    if (!session) return;
    apiFetch(`${API}/sources`).then(async response => {
      if (!response.ok) throw new Error('Could not load registered sources');
      setSources(await response.json());
    }).catch(error => setNotice(error.message));
  }, [session]);

  async function registerSource() {
    setBusy(true);
    try {
      const response = await apiFetch(`${API}/sources`, {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({reference:sourceReference.trim(),display_name:sourceName.trim()}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not register source');
      setSources(previous => [...previous, data]);
      setDocumentSource(data.id);
      setSourceReference(''); setSourceName('');
      setNotice('Source registered. Select it again for future documents from the same issuer.');
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not register source'); }
    finally { setBusy(false); }
  }

  async function loadLedgerPage(offset: number, append = false) {
    try {
      const response = await apiFetch(`${API}/ledger/events?limit=50&offset=${offset}`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not load audit ledger');
      setLedgerEvents(current => append ? [...current, ...data.events] : data.events);
      setLedgerTotal(data.total);
      setLedgerIntegrity(data.integrity);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not load audit ledger.');
    }
  }

  async function refreshGraph(currentCaseId: string) {
    const response = await apiFetch(`${API}/cases/${currentCaseId}/graph`);
    if (!response.ok) return;
    const raw = await response.json();
    const types = new Map<string, number>();
    const ranks: Record<string, number> = {
      Case:0, Document:1, EvidenceSource:1, Chunk:2, Claim:3, Entity:4,
      Policy:4, PolicyCheck:5, Decision:6, Audit:7, Outcome:8, Attribution:8, Replay:9,
    };
    const nodeColors: Record<string,string> = {Case:'#e8f3ee',Document:'#eef5ff',EvidenceSource:'#eef5ff',Chunk:'#f5f7f6',Claim:'#fff8e8',Entity:'#f1edff',Policy:'#e8f3ee',PolicyCheck:'#e8f3ee',Decision:'#e3f5eb',Audit:'#fff4e5',Outcome:'#e3f5eb',Attribution:'#ffeded',Replay:'#edf4ff',Contradiction:'#ffe8e5'};
    const nodes: Node[] = raw.nodes.map((item: {id:string;type:string;label:string;status?:string;text?:string;note?:string;rationale?:string;explanation?:string;findings?:string[];reasons?:string[]}) => {
      const index = types.get(item.type) ?? 0;
      types.set(item.type, index + 1);
      const rank = ranks[item.type] ?? 4;
      const detail = item.text || item.note || item.rationale || item.explanation || item.findings?.join('\n') || item.reasons?.join('\n') || item.label;
      return {id:item.id,position:{x:rank*240,y:index*110},data:{label:item.label,sourceText:detail,nodeType:item.type,status:item.status},style:{width:190,border:'1px solid #b8d0c7',borderRadius:8,padding:8,fontSize:12,background:nodeColors[item.type] || '#fff'}};
    });
    setGraph({nodes,edges:raw.edges.map((edge:{source:string;target:string;type:string},index:number) => ({id:`edge-${index}`,source:edge.source,target:edge.target,label:edge.type,style:edge.type === 'CONTRADICTS' ? {stroke:'#c34235',strokeWidth:2,strokeDasharray:'6 4'} : {stroke:'#7b9d91'}}))});
  }

  async function refreshTimeline(currentCaseId: string) {
    const response = await apiFetch(`${API}/cases/${currentCaseId}/timeline`);
    if (response.ok) setTimeline((await response.json()).events);
  }

  function showLedger() {
    setActiveView('ledger');
    setNotice('');
    void loadLedgerPage(0);
  }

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
    setReport(null);
    setGraph(null);
    setClaims([]);
    setCaseId('');
    setSelectedEvidence('');
    setOutcomeMatches(null);
    setAttributions([]);
    setAttributionRationale('');
    setAttributionContributor('');
    try {
      setProgressStage('Creating case…');
      const created = await apiFetch(`${API}/cases`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: title || 'Expense review' }),
      });
      if (!created.ok) throw new Error('Could not create case');
      const currentCase = await created.json();
      setCaseId(currentCase.id);
      for (const [index, file] of files.entries()) {
        setProgressStage(`Uploading document ${index + 1} of ${files.length}…`);
        const form = new FormData();
        form.append('file', file);
        if (documentSource) form.append('source_id', documentSource);
        const uploaded = await apiFetch(`${API}/cases/${currentCase.id}/documents`, { method: 'POST', body: form });
        if (!uploaded.ok) {
          const error = await uploaded.json();
          throw new Error(error.detail || 'Document upload failed');
        }
      }
      const facts: Record<string, string> = {};
      if (paymentVendor.trim()) facts.vendor = paymentVendor.trim();
      if (paymentInvoiceId.trim()) facts.invoice_id = paymentInvoiceId.trim();
      if (paymentAmount.trim()) facts.payment_amount = paymentAmount.trim();
      if (paymentStatus) facts.payment_status = paymentStatus;
      if (Object.keys(facts).length) {
        setProgressStage('Adding structured payment evidence…');
        const structured = await apiFetch(`${API}/cases/${currentCase.id}/structured-evidence`, {
          method: 'POST', headers: {'Content-Type':'application/json'},
          body: JSON.stringify({facts, source_name:'Structured payment record', currency:paymentCurrency, source_id:paymentSource || null}),
        });
        if (!structured.ok) {
          const error = await structured.json();
          throw new Error(error.detail || 'Could not add structured payment evidence');
        }
      }
      setProgressStage('Analyzing evidence and policy…');
      const analyzed = await apiFetch(`${API}/cases/${currentCase.id}/analyze`, { method: 'POST' });
      if (!analyzed.ok) throw new Error('Analysis failed');
      const analyzedReport = await analyzed.json();
      setReport(analyzedReport);
      setVerifiedDecision(analyzedReport.decision);
      setOutcomeMatches(null);
      setAttributions([]);
      setAttributionRationale('');
      setProgressStage('Loading evidence and audit details…');
      const evidenceResponse = await apiFetch(`${API}/cases/${currentCase.id}/evidence`);
      if (evidenceResponse.ok) {
        const loadedClaims: Claim[] = (await evidenceResponse.json()).claims;
        setClaims(loadedClaims);
        setAttributionContributor(loadedClaims[0]?.evidence_id || '');
      } else {
        setClaims([]);
        setAttributionContributor('');
      }
      await refreshGraph(currentCase.id);
      await refreshTimeline(currentCase.id);
      setFiles([]);
      if (uploadInput.current) uploadInput.current.value = '';
      setPaymentVendor('');
      setPaymentInvoiceId('');
      setPaymentAmount('');
      setPaymentCurrency('INR');
      setPaymentStatus('');
      await refreshStatus();
      setNotice('Analysis completed. Evidence remains linked to its source.');
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not reach the API.');
    } finally {
      setProgressStage('');
      setBusy(false);
    }
  }

  async function submitFeedback() {
    if (!report) return;
    setBusy(true);
    try {
      const response = await apiFetch(`${API}/decisions/${report.decision_id}/feedback`, {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({verified_decision:verifiedDecision, verified_by:'Workspace reviewer', note:'Verified in the TrustChain review workspace.', evidence:report.evidence_used}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not record verified outcome');
      setOutcomeMatches(data.matches_prediction);
      if (caseId) { await refreshGraph(caseId); await refreshTimeline(caseId); }
      setNotice(`Verified outcome recorded. ${data.matches_prediction ? 'It matches' : 'It differs from'} the recorded decision.`);
      await refreshStatus();
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not record feedback.'); }
    finally { setBusy(false); }
  }

  async function submitAttribution(event: React.FormEvent) {
    event.preventDefault();
    if (!report || !attributionContributor || !attributionRationale.trim()) return;
    setBusy(true);
    try {
      const response = await apiFetch(`${API}/decisions/${report.decision_id}/attribution`, {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({category:attributionCategory, contributors:[attributionContributor], confidence:attributionConfidence, rationale:attributionRationale.trim(), evidence:[attributionContributor]}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not record error attribution');
      setAttributionRationale('');
      const saved = await apiFetch(`${API}/decisions/${report.decision_id}/attribution`);
      if (saved.ok) setAttributions(await saved.json());
      if (caseId) { await refreshGraph(caseId); await refreshTimeline(caseId); }
      setNotice(data.reliability_updated ? 'Attribution recorded and source reliability updated.' : 'Attribution recorded. Source reliability was not changed.');
      await refreshStatus();
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not record error attribution.'); }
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
      if (caseId) { await refreshGraph(caseId); await refreshTimeline(caseId); }
      setNotice(`Replay result: ${data.decision}. ${data.replay.change_detected ? 'The decision changed.' : 'The decision stayed the same.'}`);
      await refreshStatus();
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not run replay.'); }
    finally { setBusy(false); }
  }

  async function openDecision(summary: DecisionSummary) {
    setBusy(true);
    try {
      const response = await apiFetch(`${API}/decisions/${summary.decision_id}`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not load decision');
      setReport(data);
      setCaseId(data.case_id);
      setTitle(summary.case_title);
      setOutcomeMatches(null);
      setAttributions([]);
      const [evidenceResponse, feedbackResponse, attributionResponse] = await Promise.all([
        apiFetch(`${API}/cases/${data.case_id}/evidence`),
        apiFetch(`${API}/decisions/${summary.decision_id}/feedback`),
        apiFetch(`${API}/decisions/${summary.decision_id}/attribution`),
      ]);
      if (evidenceResponse.ok) setClaims((await evidenceResponse.json()).claims);
      if (feedbackResponse.ok) {
        const feedback = await feedbackResponse.json();
        if (feedback) {
          setOutcomeMatches(feedback.matches_prediction);
          setVerifiedDecision(feedback.verified_decision);
        }
      }
      if (attributionResponse.ok) setAttributions(await attributionResponse.json());
      await Promise.all([refreshGraph(data.case_id), refreshTimeline(data.case_id)]);
      setNotice(`Loaded ${summary.case_title}.`);
      document.getElementById('new-decision')?.scrollIntoView({behavior:'smooth'});
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not load decision.'); }
    finally { setBusy(false); }
  }

  const pending = report?.documents?.filter(d => d.extraction_status !== 'complete').length ?? 0;
  const graphNodeTypes = [...new Set(graph?.nodes.map(node => String(node.data.nodeType ?? 'Unknown')) ?? [])].sort();
  const graphRelations = [...new Set(graph?.edges.map(edge => String(edge.label)) ?? [])].sort();
  const graphStatuses = [...new Set(graph?.nodes.map(node => String(node.data.status ?? '')).filter(Boolean) ?? [])].sort();
  const visibleGraphNodes = graph?.nodes.filter(node => graphNodeFilter === 'all'
    || graphNodeFilter.startsWith('status:') && node.data.status === graphNodeFilter.slice(7)
    || node.data.nodeType === graphNodeFilter) ?? [];
  const visibleGraphNodeIds = new Set(visibleGraphNodes.map(node => node.id));
  const visibleGraphEdges = graph?.edges.filter(edge =>
    (graphRelationFilter === 'all' || edge.label === graphRelationFilter)
    && visibleGraphNodeIds.has(edge.source) && visibleGraphNodeIds.has(edge.target)) ?? [];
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
      <nav><button type="button" className={`nav-button ${activeView === 'overview' ? 'active' : ''}`} onClick={() => setActiveView('overview')}><Activity/> Overview</button><button type="button" className="nav-button" onClick={() => {setActiveView('overview'); document.getElementById('new-decision')?.scrollIntoView({behavior:'smooth'});}}><FilePlus2/> New decision</button><button type="button" className={`nav-button ${activeView === 'ledger' ? 'active' : ''}`} onClick={showLedger}><RefreshCw/> Audit ledger</button></nav>
      <div className="sidefoot">Evidence first. Decisions you can inspect.</div>
    </aside>
    <section className="content">
      <header><div><small>TRUST & CONTROL / WORKSPACE</small><h1>{activeView === 'overview' ? 'Decision intelligence' : 'Audit ledger'}</h1><p>{activeView === 'overview' ? 'Review expense claims against their evidence and policy.' : 'Inspect the append-only event chain and verify its integrity.'}</p></div><div className="header-actions"><span className="pill"><i/> {healthy ? 'SYSTEM READY' : 'SYSTEM UNAVAILABLE'}</span><button className="secondary-button" onClick={signOut}>Sign out</button></div></header>
      {activeView === 'overview' ? <>
      <div className="metrics">
        <article><small>TOTAL DECISIONS</small><strong>{metrics?.total_decisions ?? '—'}</strong><span>Stored in this workspace</span></article>
        <article><small>TRUST SCORE</small><strong>{report ? `${report.trust_score}%` : '—'}</strong><span>Heuristic, not probability</span></article>
        <article><small>LEDGER INTEGRITY</small><strong className="green">{metrics ? (metrics.ledger.valid ? 'Verified' : 'Invalid') : 'Unavailable'}</strong><span>{metrics?.ledger.checked_events ?? 0} events checked</span></article>
      </div>
      {metrics && <>
        <div className="dashboard-insights">
          <article className="panel"><small>DECISION OUTCOMES</small><h2>Workspace results</h2>{Object.entries(metrics.decision_counts).map(([name,count]) => <div className="metric-row" key={name}><span>{name.replaceAll('_',' ')}</span><strong>{count}</strong><i className={name} style={{width:`${metrics.total_decisions ? Math.max(3, count / metrics.total_decisions * 100) : 0}%`}}/></div>)}</article>
          <article className="panel"><small>TRUST DISTRIBUTION</small><h2>Decision scores</h2>{Object.entries(metrics.trust_score_distribution).map(([name,count]) => <div className="metric-row" key={name}><span>{name.replaceAll('_',' ')}</span><strong>{count}</strong><i style={{width:`${metrics.total_decisions ? Math.max(count ? 3 : 0, count / metrics.total_decisions * 100) : 0}%`}}/></div>)}</article>
          <article className="panel"><small>CONTROL SIGNALS</small><h2>Review quality</h2><div className="signal-number">{metrics.policy_violations}</div><span>Configured policy violations</span><div className="signal-number">{metrics.feedback.accuracy_percent === null ? '—' : `${metrics.feedback.accuracy_percent}%`}</div><span>Verified outcome match · {metrics.feedback.verified_outcomes} outcomes</span></article>
        </div>
        <article className="panel recent-decisions"><div className="panelhead"><div><small>WORKSPACE HISTORY</small><h2>Recent decisions</h2></div></div>{metrics.recent_decisions.length ? <div className="recent-list">{metrics.recent_decisions.map(item => <button className="recent-item" key={item.decision_id} type="button" disabled={busy} onClick={() => void openDecision(item)}><span><strong>{item.case_title}</strong><small>{new Date(item.created_at).toLocaleString()}</small></span><span className={`decision ${item.decision}`}>{item.decision.replace('_',' ')}</span><span>{item.trust_score}%</span></button>)}</div> : <p className="muted">No decisions have been recorded yet.</p>}</article>
      </>}
      <div className="grid">
        <article className="panel" id="new-decision">
          <div className="panelhead"><div><small>START A REVIEW</small><h2>New decision</h2></div><FilePlus2/></div>
          <label>Case name<input value={title} onChange={e => setTitle(e.target.value)} placeholder="e.g. March travel reimbursement"/></label>
          <label>Evidence documents<input ref={uploadInput} type="file" multiple accept=".txt,.csv,.json,.pdf,.png,.jpg,.jpeg" onChange={e => setFiles(Array.from(e.target.files || []))}/></label>
          <label>Document issuer<select value={documentSource} onChange={e => setDocumentSource(e.target.value)}><option value="">Unregistered · this upload only</option>{sources.map(source => <option key={source.id} value={source.id}>{source.display_name} · {source.reference}</option>)}</select></label>
          <p className="hint">Select an issuer you have verified. Its outcome history informs future reviews. This selection applies to all documents in this upload.</p>
          <details className="structured-entry"><summary>Register an issuer</summary><label>Source reference<input value={sourceReference} onChange={e => setSourceReference(e.target.value)} placeholder="e.g. supplier-account-104" maxLength={160}/></label><label>Display name<input value={sourceName} onChange={e => setSourceName(e.target.value)} placeholder="e.g. Acme Services" maxLength={160}/></label><button type="button" disabled={busy || !sourceReference.trim() || !sourceName.trim()} onClick={registerSource}>Register issuer</button></details>
          <label>Payment record source<select value={paymentSource} onChange={e => setPaymentSource(e.target.value)}><option value="">Unregistered · this record only</option>{sources.map(source => <option key={source.id} value={source.id}>{source.display_name} · {source.reference}</option>)}</select></label>
          {files.length > 0 && <p className="hint">{files.length} document{files.length === 1 ? '' : 's'} selected: {files.map(selected => selected.name).join(', ')}</p>}
          <details className="structured-entry"><summary>Add structured payment record <span>(optional)</span></summary><div className="structured-grid"><label>Vendor<input value={paymentVendor} onChange={e => setPaymentVendor(e.target.value)} placeholder="e.g. Acme Services"/></label><label>Invoice ID<input value={paymentInvoiceId} onChange={e => setPaymentInvoiceId(e.target.value)} placeholder="e.g. INV-1042"/></label><label>Payment amount<input inputMode="decimal" value={paymentAmount} onChange={e => setPaymentAmount(e.target.value)} placeholder="e.g. 1250.00"/></label><label>Currency<select value={paymentCurrency} onChange={e => setPaymentCurrency(e.target.value)}><option value="INR">INR · Indian rupee</option><option value="USD">USD · US dollar</option><option value="EUR">EUR · Euro</option><option value="GBP">GBP · Pound sterling</option></select></label><label>Payment status<select value={paymentStatus} onChange={e => setPaymentStatus(e.target.value)}><option value="">Not provided</option><option value="paid">Paid</option><option value="pending">Pending</option><option value="unpaid">Unpaid</option></select></label></div></details>
          <p className="hint">Upload several supported documents and optionally add a structured payment record. Unreadable documents stay in review.</p>
          <button disabled={busy} onClick={create}>{busy ? 'Processing…' : 'Create case & analyze'}</button>
          {progressStage && <p className="progress-status" role="status"><span className="progress-spinner"/>{progressStage}</p>}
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
        <div className="learning-grid"><section><h3>Verified outcome</h3><label>Confirmed result<select value={verifiedDecision} onChange={event => setVerifiedDecision(event.target.value as Report['decision'])}><option value="APPROVE">Approve</option><option value="REJECT">Reject</option><option value="MANUAL_REVIEW">Manual review</option></select></label><button disabled={busy || outcomeMatches !== null} onClick={submitFeedback}>{outcomeMatches === null ? 'Record verified outcome' : 'Outcome recorded'}</button>{outcomeMatches !== null && <p className="hint">{outcomeMatches ? 'Confirmed outcome matches the recorded decision.' : 'Confirmed outcome differs. Record an evidence-based error attribution below.'}</p>}</section>
        <section><h3>Counterfactual replay</h3><label>Claim to correct<select value={replayClaimId} onChange={event => setReplayClaimId(event.target.value)}><option value="">Select a claim</option>{claims.map(claim => <option key={claim.claim_id} value={claim.claim_id}>{claim.field_name}: {String(claim.value)}</option>)}</select></label><label>Corrected value<input value={replayValue} onChange={event => setReplayValue(event.target.value)} placeholder="Enter corrected evidence value"/></label><button disabled={busy || !replayClaimId || !replayValue.trim()} onClick={runReplay}>Run replay</button></section></div>
        {outcomeMatches === false && <section className="attribution-workspace"><h3>Error attribution</h3><p className="hint">Link the decision error to cited evidence. Source reliability changes only for high-confidence source attributions.</p><form onSubmit={submitAttribution} className="attribution-form"><label>Failure category<select value={attributionCategory} onChange={event => setAttributionCategory(event.target.value)}><option value="SOURCE">Source reliability</option><option value="EXTRACTION">Extraction</option><option value="RETRIEVAL">Retrieval</option><option value="CONTRADICTION">Contradiction</option><option value="POLICY">Policy</option><option value="DECISION">Decision logic</option><option value="CALIBRATION">Calibration</option></select></label><label>Contributing claim<select required value={attributionContributor} onChange={event => setAttributionContributor(event.target.value)}><option value="">Select cited evidence</option>{claims.map(claim => <option key={claim.claim_id} value={claim.evidence_id}>{claim.field_name}: {String(claim.value)}</option>)}</select></label><label>Attribution confidence <span className="confidence-value">{Math.round(attributionConfidence * 100)}%</span><input type="range" min="0" max="1" step="0.05" value={attributionConfidence} onChange={event => setAttributionConfidence(Number(event.target.value))}/></label><label>Reason<textarea required minLength={1} maxLength={4000} value={attributionRationale} onChange={event => setAttributionRationale(event.target.value)} placeholder="Explain how the cited evidence contributed to the incorrect decision."/></label><button disabled={busy || !attributionContributor || !attributionRationale.trim()}>Save attribution</button></form>{attributions.length > 0 && <div className="attribution-list"><strong>Recorded attributions</strong>{attributions.map(item => <div key={item.id}><span>{item.category} · {Math.round(item.confidence * 100)}%</span><span>{item.contributors.items.join(', ')}</span><p>{item.rationale}</p></div>)}</div>}</section>}
        {notice && <p className="notice" role="status">{notice}</p>}
      </article>}
      {graph && <article className="panel graph-panel"><div className="panelhead"><div><small>EVIDENCE EXPLORER</small><h2>Source graph</h2></div></div><p className="hint">Select a node to inspect its source, policy finding, or audit detail.</p><div className="graph-tools"><label>Node type or status<select value={graphNodeFilter} onChange={event => setGraphNodeFilter(event.target.value)}><option value="all">All nodes</option>{graphNodeTypes.map(type => <option key={type} value={type}>{type}</option>)}{graphStatuses.map(status => <option key={`status-${status}`} value={`status:${status}`}>Status · {status}</option>)}</select></label><label>Relationship<select value={graphRelationFilter} onChange={event => setGraphRelationFilter(event.target.value)}><option value="all">All relationships</option>{graphRelations.map(relation => <option key={relation}>{relation}</option>)}</select></label></div><div className="graph-legend">{graphNodeTypes.map(type => <span key={type} className={`legend-${type.toLowerCase()}`}>{type}</span>)}<span className="legend-contradiction">Dashed red edge · contradiction</span></div><div className="graph-canvas"><ReactFlow nodes={visibleGraphNodes} edges={visibleGraphEdges} fitView onNodeClick={(_, node) => setSelectedEvidence(String(node.data.sourceText ?? node.data.label ?? ''))}><Background/><Controls/></ReactFlow></div>{selectedEvidence && <p className="source-text">{selectedEvidence}</p>}</article>}
      {timeline.length > 0 && <article className="panel timeline-panel"><div className="panelhead"><div><small>AUDIT TIMELINE</small><h2>Case activity</h2></div></div><ol className="timeline-list">{timeline.map(event => <li key={event.id} className={`timeline-${event.kind}`}><time>{new Date(event.occurred_at).toLocaleString()}</time><strong>{event.label}</strong>{event.details && <span>{event.details}</span>}</li>)}</ol></article>}
      <footer>Prototype · rules are deterministic · uploaded documents are treated as evidence only {caseId && <span>· Case {caseId.slice(0, 8)}</span>}</footer>
      </> : <article className="panel ledger-panel"><div className="panelhead"><div><small>CHAIN INTEGRITY</small><h2>{ledgerIntegrity ? `${ledgerIntegrity.checked_events} events checked` : 'Checking ledger'}</h2></div><span className={`ledger-status ${ledgerIntegrity?.valid ? 'verified' : 'invalid'}`}>{ledgerIntegrity ? (ledgerIntegrity.valid ? 'Verified' : 'Invalid') : 'Loading'}</span></div>{ledgerIntegrity && !ledgerIntegrity.valid && <p className="ledger-warning">Ledger verification failed at event {ledgerIntegrity.first_invalid ?? 'unknown'}.</p>}{notice && <p className="notice" role="status">{notice}</p>}{ledgerEvents.length ? <div className="ledger-list">{ledgerEvents.map(event => <article key={event.sequence_no}><div className="ledger-event-heading"><strong>#{event.sequence_no} · {event.event_type.replaceAll('_', ' ')}</strong><time>{new Date(event.created_at).toLocaleString()}</time></div><dl><dt>Record</dt><dd>{event.entity_id}</dd><dt>Previous hash</dt><dd className="hash">{event.previous_hash}</dd><dt>Event hash</dt><dd className="hash">{event.event_hash}</dd></dl></article>)}</div> : <p className="muted">No ledger events are recorded yet.</p>}{ledgerEvents.length < ledgerTotal && <button className="load-older" type="button" onClick={() => void loadLedgerPage(ledgerEvents.length, true)}>Load older events</button>}</article>}
    </section>
  </main>;
}

createRoot(document.getElementById('root')!).render(<App/>);
