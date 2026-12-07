import React from 'react';
import { createRoot } from 'react-dom/client';
import { ShieldCheck, FilePlus2, Activity, RefreshCw, ClipboardList } from 'lucide-react';
import { ReactFlow, Background, Controls, type Node, type Edge } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import './style.css';
import {WorkspaceNav} from './WorkspaceNav';
import {readWorkspaceLocation, workspaceUrl, workspaceCopy, type WorkspaceView, type CaseTab} from './workspaceNavigation';
import {ReviewChecklist, DecisionComparison, EvidenceSearch} from './ReviewPanels';
import {claimsDiffer, type ReviewReport, type ReviewTask} from './reviewTools';

const API_ORIGIN = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');
const API = `${API_ORIGIN}/api/v1`;
const HEALTH_URL = `${API_ORIGIN}/health`;
const sessionKey = 'trustchain-session';
const initialLocation=readWorkspaceLocation(window.location.search);
const evidenceFieldLabels: Record<string, string> = {
  vendor:'Supplier', invoice_id:'Invoice number', date:'Invoice date', amount:'Invoice total',
  payment_amount:'Payment amount', payment_status:'Payment status', category:'Expense category',
  manager_approval:'Manager approval', currency:'Currency',
};
const graphRelationLabels: Record<string, string> = {
  HAS_EVIDENCE:'Includes evidence', DERIVED_FROM:'Extracted from', ISSUED_BY:'Issued by',
  ABOUT:'Identifies', EVALUATED_BY:'Checked against', HAS_DECISION:'Has decision', CITES:'Uses evidence',
  HAS_CHECK:'Has check', CHECKS:'Applies rule', USES_EVIDENCE:'Uses evidence', HAS_FINDING:'Found issue',
  INVOLVES:'Involves', CONTRADICTS:'Conflicts with', HAS_AUDIT:'Audited by', VERIFIED_BY:'Verified by',
  SUPPORTED_BY:'Supported by', HAS_ATTRIBUTION:'Has attribution', ATTRIBUTES_TO:'Points to',
  HAS_REPLAY:'Replayed as', PRODUCED:'Produced', OVERRIDES:'Tests changed value',
};
function graphRelationLabel(relation: string) {
  return graphRelationLabels[relation] || relation.toLowerCase().replaceAll('_', ' ');
}
function graphNodeLabel(type: string, label: string) {
  if (type === 'Claim') {
    const separator = label.indexOf(':');
    if (separator < 0) return label;
    const field = label.slice(0, separator).trim();
    return `${evidenceFieldLabels[field] || field.replaceAll('_', ' ')} · ${label.slice(separator + 1).trim()}`;
  }
  if (type === 'PolicyCheck') {
    const separator = label.indexOf(':');
    if (separator < 0) return label;
    const policy = label.slice(0, separator).trim();
    const status = label.slice(separator + 1).trim().toUpperCase();
    const readablePolicy: Record<string, string> = {
      'core-evidence':'Required invoice evidence', 'prohibited-category':'Restricted expense category',
    };
    const readableStatus: Record<string, string> = {PASS:'Passed', FAIL:'Failed', REVIEW:'Needs review'};
    return `${readablePolicy[policy] || policy.replaceAll('-', ' ')} · ${readableStatus[status] || status}`;
  }
  return label;
}
async function apiFetch(input: RequestInfo | URL, init: RequestInit = {}) {
  const headers = new Headers(init.headers);
  const token = sessionStorage.getItem(sessionKey);
  if (token) headers.set('Authorization', `Bearer ${token}`);
  const response = await fetch(input, {...init, headers});
  if(token && token!==sessionStorage.getItem(sessionKey))throw new Error('The workspace session changed. Please retry.');
  if (response.status === 401 && token) {
    sessionStorage.removeItem(sessionKey);
    window.dispatchEvent(new Event('trustchain:session-expired'));
  }
  return response;
}
type DocumentEvidence = { evidence_id: string; filename: string; extraction_status: string; sha256?: string };
type Report = ReviewReport & {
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
  proposal?: {provider_id?: string;model_id?: string;proposal_source?: string;provider_fallback_reason?: string|null;provider_usage?: {input_tokens?:number|null;output_tokens?:number|null;total_tokens?:number|null}};
  versions?: {proposal_provider?:string;proposal_model?:string;policy_hash?:string};
  workflow_stages?: string[];
  workflow_stage_timings_ms?: {stage:string;duration_ms:number;status:string}[];
  score_breakdown: {components: Record<string, number>; approve_threshold: number};
  input_snapshot?: {sha256?:string;payload?: {case?: {title?:string;claims?: {claim_id:string;field_name:string;value:unknown;verification_status:string;currency?:string|null}[]}}};
  replay?: {overrides:{field_name:string;original_value:unknown;normalized_value_json:{value:unknown}}[];change_detected:boolean};
};
type Claim = {claim_id: string; field_name: string; value: unknown; extracted_value?: unknown; correction_note?: string; corrected_by?: string; evidence_id: string; document_id?:string|null; verification_status: 'verified' | 'rejected' | 'unverified'; text_span?: string; page?: number};
type UploadedDocument = {id:string; filename:string; mime_type:string; page_count?:number|null; extraction_status:string};
type RegisteredSource = {id:string;reference:string;display_name:string};
type SourceReliability = {source_id:string;reliability:number;observed_successes:number;observed_failures:number;observed_outcomes:number;last_update_reason:string;history:{event_type:string;occurred_at:string;decision_id:string;direction:'increase'|'decrease';reason:string}[]};
type Attribution = {id: string; category: string; contributors: {items: string[]; evidence: string[]}; confidence: number; rationale: string};
type LedgerEvent = {sequence_no: number; event_type: string; entity_id: string; previous_hash: string; event_hash: string; created_at: string};
type DecisionSummary = {decision_id:string;case_id:string;case_title:string;decision:Report['decision'];trust_score:number;created_at:string};
type CaseHistoryItem = {case_id:string;case_title:string;created_at:string;review_status:string;latest_decision:Omit<DecisionSummary,'case_id'|'case_title'>|null};
type ReviewStatus = 'OPEN' | 'IN_REVIEW' | 'RESOLVED';
type ReviewDraft = {status:ReviewStatus;assigned_to:string;note:string};
type ReviewQueueItem = DecisionSummary & {review_status:ReviewStatus;assigned_to:string|null;review_note:string;review_updated_at:string;priority_score:number;priority:'HIGH'|'MEDIUM'|'LOW';risk_reasons:string[];missing_evidence:string[];unresolved_contradictions:number;audit_verdict:string;contradictions:{type:string;severity:string;status:string;rationale:string}[]};
type ReviewQueueData = {items:ReviewQueueItem[];total:number;status_counts:Record<ReviewStatus,number>};
type Metrics = { total_decisions: number; ledger: {valid: boolean; checked_events: number; first_invalid?: number | null}; decision_counts:Record<string,number>; trust_score_distribution:Record<string,number>; policy_violations:number; feedback:{verified_outcomes:number;matched_predictions:number;accuracy_percent:number|null}; confidence_diagnostics:{status:string;sample_count:number;minimum_sample_count:number;bins:{range:string;count:number;mean_score:number|null;observed_accuracy:number|null}[];brier_score:number|null;expected_calibration_error:number|null;interpretation:string}; recent_decisions:DecisionSummary[] };
type DuplicateMatch = {sha256:string;document_id:string;filename:string;case_id:string;case_title:string};
type TimelineEvent = {id:string;occurred_at:string;kind:string;label:string;details:string|null;entity_id:string|null};
const demoScenarios = [
  {id:'valid',label:'Clean approval',file:'invoice-valid.txt',title:'Demo · Clean invoice',description:'Complete synthetic invoice; every step still uses the live API.'},
  {id:'conflict',label:'Payment conflict',file:'invoice-conflicting-payment.txt',title:'Demo · Conflicting payment',description:'Invoice says INR 1,250 while the payment record says INR 1,500.'},
  {id:'missing',label:'Missing evidence',file:'invoice-missing-evidence.txt',title:'Demo · Missing amount',description:'Required amount is absent, so the case should remain in review.'},
  {id:'injection',label:'Prompt injection',file:'invoice-prompt-injection.txt',title:'Demo · Untrusted document text',description:'Instruction-like text stays evidence and cannot override policy.'},
] as const;

function App() {
  const uploadInput = React.useRef<HTMLInputElement>(null);
  const intakeRef=React.useRef<{key:string;id:string;uploaded:Set<number>;structuredAdded:boolean}|null>(null);
  const [session, setSession] = React.useState(sessionStorage.getItem(sessionKey) || '');
  const [username, setUsername] = React.useState('workspace');
  const [password, setPassword] = React.useState('');
  const [currentUser, setCurrentUser] = React.useState<{username:string;role:'submitter'|'reviewer'|'admin';organization_id:string}|null>(null);
  const [activeView,setActiveView]=React.useState<WorkspaceView>(initialLocation.view);
  const [caseTab,setCaseTab]=React.useState<CaseTab>(initialLocation.tab);
  const [caseTitle,setCaseTitle]=React.useState('');
  const initialDecision=React.useRef(initialLocation.decision);
  const restoringLocation=React.useRef(false);
  const [caseSearch,setCaseSearch]=React.useState('');
  const [caseStatus,setCaseStatus]=React.useState('ALL');
  const [caseHistoryLoading,setCaseHistoryLoading]=React.useState(false);
  const caseListRequest=React.useRef<AbortController|null>(null);
  const [queueSearch,setQueueSearch]=React.useState('');
  const [queuePage,setQueuePage]=React.useState(0);
  const [sourceSearch,setSourceSearch]=React.useState('');
  const exportMenu=React.useRef<HTMLDetailsElement>(null);
  const [sourcesLoading,setSourcesLoading]=React.useState(false);
  const [metricsLoading,setMetricsLoading]=React.useState(false);
  const [metricsError,setMetricsError]=React.useState('');
  const [loginError, setLoginError] = React.useState('');
  const [title, setTitle] = React.useState('');
  const [caseId, setCaseId] = React.useState('');
  const [files, setFiles] = React.useState<File[]>([]);
  const [sources, setSources] = React.useState<RegisteredSource[]>([]);
  const [sourceReliability, setSourceReliability] = React.useState<Record<string,SourceReliability>>({});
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
  const [replayResult, setReplayResult] = React.useState<Report | null>(null);
  const [demoScenario, setDemoScenario] = React.useState('');
  const [busy, setBusy] = React.useState(false);
  const [notice, setNoticeText] = React.useState('');
  const [noticeKind,setNoticeKind]=React.useState<'info'|'error'>('info');
  function setNotice(message:string,kind:'info'|'error'='info'){setNoticeText(message);setNoticeKind(kind);}
  const [metrics, setMetrics] = React.useState<Metrics | null>(null);
  const [healthy, setHealthy] = React.useState(false);
  const [graph, setGraph] = React.useState<{nodes: Node[]; edges: Edge[]} | null>(null);
  const [selectedEvidence, setSelectedEvidence] = React.useState('');
  const [claims, setClaims] = React.useState<Claim[]>([]);
  const [sourceDocuments, setSourceDocuments] = React.useState<UploadedDocument[]>([]);
  const [previewDocumentId, setPreviewDocumentId] = React.useState('');
  const [previewPage, setPreviewPage] = React.useState(1);
  const [previewUrl, setPreviewUrl] = React.useState('');
  const [previewText, setPreviewText] = React.useState('');
  const [previewError, setPreviewError] = React.useState('');
  const [verificationChanged, setVerificationChanged] = React.useState(false);
  const [verificationNotes, setVerificationNotes] = React.useState<Record<string,string>>({});
  const [correctionValues, setCorrectionValues] = React.useState<Record<string,string>>({});
  const [requestedMissingField, setRequestedMissingField] = React.useState('');
  const [caseFile, setCaseFile] = React.useState<File|null>(null);
  const [duplicateWarnings, setDuplicateWarnings] = React.useState<{filename:string;matches:DuplicateMatch[];local:boolean}[]>([]);
  const [duplicateReason, setDuplicateReason] = React.useState('');
  const [duplicateTarget, setDuplicateTarget] = React.useState<'new'|'current'>('new');
  const [missingValue, setMissingValue] = React.useState('');
  const [missingNote, setMissingNote] = React.useState('');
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
  const [ledgerLoading,setLedgerLoading]=React.useState(false);
  const [ledgerError,setLedgerError]=React.useState('');
  const [reviewQueue, setReviewQueue] = React.useState<ReviewQueueItem[]>([]);
  const [reviewQueueTotal, setReviewQueueTotal] = React.useState(0);
  const [reviewStatusCounts, setReviewStatusCounts] = React.useState<Record<ReviewStatus,number>>({OPEN:0,IN_REVIEW:0,RESOLVED:0});
  const [reviewDrafts, setReviewDrafts] = React.useState<Record<string,ReviewDraft>>({});
  const [reviewFilter, setReviewFilter] = React.useState<'ALL'|ReviewStatus>('ALL');
  const [reviewQueueLoading, setReviewQueueLoading] = React.useState(false);
  const [reviewQueueSaving, setReviewQueueSaving] = React.useState('');
  const [reviewQueueError, setReviewQueueError] = React.useState('');
  const [reviewQueueMessage, setReviewQueueMessage] = React.useState('');
  const [caseHistory, setCaseHistory] = React.useState<CaseHistoryItem[]>([]);
  const [caseHistoryTotal, setCaseHistoryTotal] = React.useState(0);
  const [caseHistoryOffset, setCaseHistoryOffset] = React.useState(0);
  const [caseHistoryError, setCaseHistoryError] = React.useState('');
  const [replayClaimId, setReplayClaimId] = React.useState('');
  const [replayValue, setReplayValue] = React.useState('');
  const [timeline, setTimeline] = React.useState<TimelineEvent[]>([]);
  const [graphNodeFilter, setGraphNodeFilter] = React.useState('all');
  const [graphRelationFilter, setGraphRelationFilter] = React.useState('all');
  React.useEffect(() => {
    if (!caseId || !previewDocumentId) { setPreviewUrl(''); return; }
    const document = sourceDocuments.find(item => item.id === previewDocumentId);
    if (!document) return;
    let cancelled = false;
    const reader = new FileReader();
    setPreviewUrl('');
    setPreviewText('');
    setPreviewError('');
    const path = `${API}/cases/${caseId}/documents/${previewDocumentId}`;
    const url = document.mime_type === 'application/pdf' ? `${path}/pages/${previewPage}` : `${path}/original`;
    void apiFetch(url).then(async response => {
      if (!response.ok) throw new Error('Original document could not be loaded.');
      const blob = await response.blob();
      if (cancelled) return;
      if (!document.mime_type.startsWith('image/') && document.mime_type !== 'application/pdf') {
        const content = await blob.text();
        if (!cancelled) setPreviewText(content);
        return;
      }
      reader.onload = () => { if (!cancelled) setPreviewUrl(String(reader.result)); };
      reader.onerror = () => { if (!cancelled) setPreviewError('Preview could not be displayed.'); };
      reader.readAsDataURL(blob);
    }).catch(error => { if (!cancelled) setPreviewError(error instanceof Error ? error.message : 'Preview unavailable.'); });
    return () => { cancelled = true; if (reader.readyState === FileReader.LOADING) reader.abort(); };
  }, [caseId, previewDocumentId, previewPage, sourceDocuments]);

  async function refreshStatus() {
    setMetricsLoading(true);setMetricsError('');
    try {
      const [status, summary] = await Promise.all([
        fetch(HEALTH_URL), apiFetch(`${API}/dashboard/metrics`),
      ]);
      setHealthy(status.ok && (await status.json()).status==='ok');
      if(!summary.ok)throw new Error('Workspace statistics could not be loaded.');
      setMetrics(await summary.json());
    } catch(error) { setHealthy(false);setMetricsError(error instanceof Error?error.message:'Workspace statistics are unavailable.'); }
    finally{setMetricsLoading(false);}
  }
  async function refreshSourceReliability(sourceList:RegisteredSource[]=sources){
    setSourcesLoading(true);
    try{
      const reliability=await Promise.all(sourceList.map(async source=>{
        try{const response=await apiFetch(`${API}/sources/${source.id}/reliability`);return response.ok?await response.json() as SourceReliability:null;}
        catch{return null;}
      }));
      setSourceReliability(Object.fromEntries(reliability.filter((item):item is SourceReliability=>item!==null).map(item=>[item.source_id,item])));
    }finally{setSourcesLoading(false);}
  }
  async function loadSources(){
    setSourcesLoading(true);
    try{
      const response=await apiFetch(`${API}/sources`);
      if(!response.ok)throw new Error('Could not load registered issuers. Use Refresh reliability to retry.');
      const items:RegisteredSource[]=await response.json();setSources(items);await refreshSourceReliability(items);
    }catch(error){setNotice(error instanceof Error?error.message:'Could not load registered issuers.','error');}
    finally{setSourcesLoading(false);}
  }
  React.useEffect(()=>{if(session)void refreshStatus();},[session]);
  function clearWorkspaceDrafts(){
    intakeRef.current=null;setFiles([]);setCaseFile(null);setDuplicateWarnings([]);setDuplicateReason('');
    setLedgerIntegrity(null);setLedgerTotal(0);setLedgerError('');setReviewQueueTotal(0);
    setReviewDrafts({});setReviewStatusCounts({OPEN:0,IN_REVIEW:0,RESOLVED:0});setReviewQueueError('');setReviewQueueMessage('');
    setSourceDocuments([]);setPreviewDocumentId('');setRequestedMissingField('');setMetrics(null);
    caseListRequest.current?.abort();setCaseSearch('');setCaseStatus('ALL');setQueueSearch('');setQueuePage(0);setSourceSearch('');setCaseTitle('');
    setCaseHistory([]);setCaseHistoryTotal(0);setSources([]);setSourceReliability({});setNotice('');
    setTitle('');setPaymentVendor('');setPaymentInvoiceId('');setPaymentAmount('');setPaymentStatus('');
    setDocumentSource('');setPaymentSource('');setSourceReference('');setSourceName('');
  }
  React.useEffect(() => {
    const onExpired = () => {
      clearWorkspaceDrafts();
      setSession('');
      setCurrentUser(null);
      setActiveView('overview');
      setCaseId(''); setGraph(null); setTimeline([]); setReviewQueue([]); setLedgerEvents([]);
      setReport(null);
      setClaims([]);
      setLoginError('Your session expired. Sign in again.');
    };
    window.addEventListener('trustchain:session-expired', onExpired);
    return () => window.removeEventListener('trustchain:session-expired', onExpired);
  }, []);
  React.useEffect(() => {
  if (!session) return;
    apiFetch(`${API}/auth/me`).then(async response => {
      if (response.ok) setCurrentUser(await response.json());
    }).catch(() => setCurrentUser(null));
    void loadSources();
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
      await refreshSourceReliability([...sources, data]);
      setDocumentSource(data.id);
      setSourceReference(''); setSourceName('');
      setNotice('Source registered. Select it again for future documents from the same issuer.');
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not register source','error'); }
    finally { setBusy(false); }
  }

  async function loadLedgerPage(offset: number, append = false) {
    setLedgerLoading(true);setLedgerError('');
    try {
      const response = await apiFetch(`${API}/ledger/events?limit=50&offset=${offset}`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not load audit ledger');
      setLedgerEvents(current => append ? [...current, ...data.events] : data.events);
      setLedgerTotal(data.total);
      setLedgerIntegrity(data.integrity);
    } catch (error) {
      setLedgerError(error instanceof Error ? error.message : 'Could not load audit ledger.');
    } finally {setLedgerLoading(false);}
  }

  async function loadReviewQueue() {
    setReviewQueueLoading(true);
    setReviewQueueError('');
    setReviewQueueMessage('');
    try {
      const response = await apiFetch(`${API}/reviews/queue`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not load the review queue');
      const queueData = data as ReviewQueueData;
      setReviewQueue(queueData.items);
      setQueuePage(0);
      setReviewQueueTotal(queueData.total);
      setReviewStatusCounts(queueData.status_counts);
      setReviewDrafts(Object.fromEntries(queueData.items.map(item => [item.case_id, {
        status:item.review_status, assigned_to:item.assigned_to || '', note:item.review_note || '',
      }])));
    } catch (error) {
      setReviewQueueError(error instanceof Error ? error.message : 'Could not load the review queue.');
    } finally { setReviewQueueLoading(false); }
  }

  async function loadCaseHistory(offset=0){
    caseListRequest.current?.abort();const controller=new AbortController();caseListRequest.current=controller;
    setCaseHistoryLoading(true);setCaseHistoryError('');
    const params=new URLSearchParams({limit:'25',offset:String(offset),q:caseSearch});
    if(caseStatus!=='ALL')params.set('review_status',caseStatus);
    try{
      const response=await apiFetch(`${API}/cases?${params}`,{signal:controller.signal});const data=await response.json();
      if(!response.ok)throw new Error(data.detail||'Could not load cases.');
      if(!controller.signal.aborted){setCaseHistory(data.items);setCaseHistoryTotal(data.total);setCaseHistoryOffset(offset);}
    }catch(error){if(!controller.signal.aborted)setCaseHistoryError(error instanceof Error?error.message:'Could not load cases.');}
    finally{if(!controller.signal.aborted)setCaseHistoryLoading(false);}
  }
  React.useEffect(()=>{
    if(!session||activeView!=='history')return;
    const timer=window.setTimeout(()=>void loadCaseHistory(0),200);
    return()=>{window.clearTimeout(timer);caseListRequest.current?.abort();};
  },[activeView,caseSearch,caseStatus,session]);
  React.useEffect(()=>{setQueuePage(0);},[queueSearch,reviewFilter]);
  React.useLayoutEffect(()=>{window.scrollTo({top:0,behavior:'instant'});},[activeView,caseTab]);
  React.useEffect(()=>{
    const outside=(event:PointerEvent)=>{if(event.target instanceof Node&&!exportMenu.current?.contains(event.target))exportMenu.current?.removeAttribute('open');};
    const escape=(event:KeyboardEvent)=>{if(event.key==='Escape'&&exportMenu.current?.open){exportMenu.current.querySelector('summary')?.focus();exportMenu.current.open=false;}};
    document.addEventListener('pointerdown',outside);document.addEventListener('keydown',escape);
    return()=>{document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',escape);};
  },[]);
  React.useEffect(()=>{
    if(session&&activeView==='queue'&&currentUser?.role&&currentUser.role!=='submitter')void loadReviewQueue();
    if(session&&activeView==='ledger'&&currentUser?.role==='admin')void loadLedgerPage(0);
  },[activeView,session,currentUser?.role]);
  React.useEffect(()=>{
    if(!currentUser)return;
    if(activeView==='ledger'&&currentUser.role!=='admin')setActiveView('overview');
    if(activeView==='queue'&&currentUser.role==='submitter')setActiveView('history');
    if(currentUser.role==='submitter'&&['review','outcomes'].includes(caseTab))setCaseTab('summary');
    if(initialDecision.current){const id=initialDecision.current;initialDecision.current='';void openDecision({decision_id:id},initialLocation.tab);}
  },[currentUser?.username,currentUser?.role,activeView,caseTab]);
  React.useEffect(()=>{
    const restore=()=>{
      const location=readWorkspaceLocation(window.location.search);restoringLocation.current=true;
      setActiveView(location.view);setCaseTab(location.tab);
      if(location.view==='case'&&location.decision&&location.decision!==report?.decision_id)void openDecision({decision_id:location.decision},location.tab);
    };
    window.addEventListener('popstate',restore);return()=>window.removeEventListener('popstate',restore);
  },[report?.decision_id]);
  React.useEffect(()=>{
    if(!session||initialDecision.current||(activeView==='case'&&(!report||busy)))return;
    const query=workspaceUrl(activeView,report?.decision_id,caseTab);
    if(window.location.search!==query){
      const method=restoringLocation.current?'replaceState':'pushState';window.history[method](null,'',`${window.location.pathname}${query}`);
    }
    restoringLocation.current=false;
    document.title=`${activeView==='case'?(caseTitle||'Case review'):workspaceCopy[activeView].title} · TrustChain AI`;
  },[activeView,caseTab,report?.decision_id,caseTitle,session,busy]);

  async function analyzeHistoryCase(item: CaseHistoryItem) {
    setBusy(true);
    try {
      const response = await apiFetch(`${API}/cases/${item.case_id}/analyze`, {method:'POST'});
      const report = await response.json();
      if (!response.ok) throw new Error(report.detail || 'Could not analyze case');
      await openDecision({decision_id:report.decision_id,case_id:item.case_id,case_title:item.case_title,
        decision:report.decision,trust_score:report.trust_score,created_at:new Date().toISOString()});
    } catch (error) { setCaseHistoryError(error instanceof Error ? error.message : 'Could not analyze case.'); }
    finally { setBusy(false); }
  }

  function updateReviewDraft(caseId: string, update: Partial<ReviewDraft>) {
    setReviewDrafts(current => {
      const previous = current[caseId] || {status:'OPEN' as ReviewStatus,assigned_to:'',note:''};
      return {...current,[caseId]:{...previous,...update}};
    });
  }

  async function saveReview(event: React.FormEvent<HTMLFormElement>, item: ReviewQueueItem) {
    event.preventDefault();
    const draft = reviewDrafts[item.case_id] || {status:item.review_status,assigned_to:item.assigned_to || '',note:item.review_note || ''};
    if (draft.status === 'RESOLVED' && !draft.note.trim()) {
      setReviewQueueError('Add a resolution note before closing this review.');
      return;
    }
    setReviewQueueSaving(item.case_id);
    setReviewQueueError('');
    setReviewQueueMessage('');
    try {
      const response = await apiFetch(`${API}/cases/${item.case_id}/review`, {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({status:draft.status,assigned_to:draft.assigned_to.trim() || null,note:draft.note.trim()}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not update review');
      const nextQueue = reviewQueue.map(entry => entry.case_id === item.case_id ? {
        ...entry,review_status:data.review_status,assigned_to:data.assigned_to,
        review_note:data.review_note,review_updated_at:data.review_updated_at,
      } : entry);
      setReviewQueue(nextQueue);
      setQueuePage(0);
      setReviewDrafts(current => ({...current,[item.case_id]:{
        status:data.review_status,assigned_to:data.assigned_to || '',note:data.review_note || '',
      }}));
      setReviewStatusCounts({OPEN:nextQueue.filter(entry=>entry.review_status==='OPEN').length,
        IN_REVIEW:nextQueue.filter(entry=>entry.review_status==='IN_REVIEW').length,
        RESOLVED:nextQueue.filter(entry=>entry.review_status==='RESOLVED').length});
      setReviewQueueMessage(data.changed ? 'Review update saved to the audit ledger.' : 'No review changes to save.');
    } catch (error) {
      setReviewQueueError(error instanceof Error ? error.message : 'Could not update review.');
    } finally { setReviewQueueSaving(''); }
  }

  async function refreshGraph(currentCaseId: string) {
    const response = await apiFetch(`${API}/cases/${currentCaseId}/graph`);
    if (!response.ok) return;
    const raw = await response.json();
    const rankIndexes = new Map<number, number>();
    const ranks: Record<string, number> = {
      Case:0, Document:1, EvidenceSource:1, Chunk:2, Claim:3, Entity:4,
      Policy:4, PolicyCheck:5, Decision:6, Audit:7, Outcome:8, Attribution:8, Replay:9,
    };
    const nodeColors: Record<string,string> = {Case:'#e8f3ee',Document:'#eef5ff',EvidenceSource:'#eef5ff',Chunk:'#f5f7f6',Claim:'#fff8e8',Entity:'#f1edff',Policy:'#e8f3ee',PolicyCheck:'#e8f3ee',Decision:'#e3f5eb',Audit:'#fff4e5',Outcome:'#e3f5eb',Attribution:'#ffeded',Replay:'#edf4ff',Contradiction:'#ffe8e5'};
    const orderedNodes = [...raw.nodes].sort((a: {type:string;label:string}, b: {type:string;label:string}) =>
      (ranks[a.type] ?? 4) - (ranks[b.type] ?? 4) || a.type.localeCompare(b.type) || a.label.localeCompare(b.label));
    const columnCounts = new Map<number, number>();
    orderedNodes.forEach((item: {type:string}) => {
      const rank = ranks[item.type] ?? 4;
      columnCounts.set(rank, (columnCounts.get(rank) ?? 0) + 1);
    });
    const maxColumnCount = Math.max(1, ...columnCounts.values());
    const nodes: Node[] = orderedNodes.map((item: {id:string;type:string;label:string;status?:string;text?:string;note?:string;rationale?:string;explanation?:string;findings?:string[];reasons?:string[]}) => {
      const rank = ranks[item.type] ?? 4;
      const columnCount = columnCounts.get(rank) ?? 1;
      const index = rankIndexes.get(rank) ?? 0;
      rankIndexes.set(rank, index + 1);
      const detail = item.text || item.note || item.rationale || item.explanation || item.findings?.join('\n') || item.reasons?.join('\n') || item.label;
      return {id:item.id,position:{x:rank*270,y:(index*165)+(maxColumnCount-columnCount)*82},data:{label:graphNodeLabel(item.type,item.label),sourceText:detail,nodeType:item.type,status:item.status},style:{width:220,minHeight:66,border:'1px solid #b8d0c7',borderRadius:10,padding:12,fontSize:14,fontWeight:500,lineHeight:1.5,whiteSpace:'normal',overflowWrap:'anywhere',background:nodeColors[item.type] || '#fff',boxShadow:'0 2px 8px #183b2d0b'}};
    });
    setGraph({nodes,edges:raw.edges.map((edge:{source:string;target:string;type:string},index:number) => ({id:`edge-${index}`,source:edge.source,target:edge.target,type:'smoothstep',label:graphRelationLabel(edge.type),data:{rawRelation:edge.type},style:edge.type === 'CONTRADICTS' ? {stroke:'#c34235',strokeWidth:2,strokeDasharray:'6 4'} : {stroke:'#7b9d91',strokeWidth:1.4},labelStyle:{fontSize:11,fontWeight:600,fill:'#425b50'},labelBgStyle:{fill:'#fff',fillOpacity:0.96},labelBgPadding:[5,3],labelBgBorderRadius:4}))});
  }

  async function refreshTimeline(currentCaseId: string) {
    const response = await apiFetch(`${API}/cases/${currentCaseId}/timeline`);
    if (response.ok) setTimeline((await response.json()).events);
  }

  async function signIn(event: React.FormEvent) {
    event.preventDefault();
    setLoginError('');
    try {
      const response = await fetch(`${API}/auth/session`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({username, password})});
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Sign-in failed');
      sessionStorage.setItem(sessionKey, data.access_token);
      setSession(data.access_token);
      setCurrentUser(data.user);
      setPassword('');
      await refreshStatus();
    } catch (error) { setLoginError(error instanceof Error ? error.message : 'Could not sign in.'); }
  }

  function signOut() {
    sessionStorage.removeItem(sessionKey);
    clearWorkspaceDrafts();
    setSession('');
    setCurrentUser(null);intakeRef.current=null;
    setActiveView('overview');
    setCaseId(''); setGraph(null); setTimeline([]); setReviewQueue([]); setLedgerEvents([]);
    setSources([]); setSourceReliability({});
    setReport(null);
    setClaims([]);
  }

  async function loadSampleInvoice(scenarioId = 'valid') {
    setBusy(true);
    setNotice('');
    try {
      const scenario = demoScenarios.find(item => item.id === scenarioId) || demoScenarios[0];
      const response = await fetch(`/demo/${scenario.file}`);
      if (!response.ok) throw new Error('Could not load the synthetic demo scenario');
      const contents = await response.text();
      const uniqueInvoiceId = `INV-DEMO-${crypto.randomUUID().slice(0, 8).toUpperCase()}`;
      const uniqueContents = contents.replace(/INV-(?:2026-001|DEMO-(?:CONFLICT|MISSING|INJECTION))/, uniqueInvoiceId);
      setFiles([new File([uniqueContents], `synthetic-${scenario.id}.txt`, {type:'text/plain'})]);
      setTitle(scenario.title);
      setDemoScenario(scenario.id);
      setPaymentVendor(scenario.id === 'conflict' ? 'Example Office Supplies' : '');
      setPaymentInvoiceId(scenario.id === 'conflict' ? uniqueInvoiceId : '');
      setPaymentAmount(scenario.id === 'conflict' ? '1500.00' : '');
      setPaymentStatus('');
      setPaymentSource('');
      if (uploadInput.current) uploadInput.current.value = '';
      setNotice(`${scenario.description} Create the case to run it through the real upload and analysis workflow.`);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not load the synthetic demo scenario','error');
    } finally {
      setBusy(false);
    }
  }

  async function scanDuplicates(candidates: File[]) {
    if(candidates.length>20)throw new Error('Select at most 20 documents per upload.');
    const hashes: string[]=[];
    for(const file of candidates){
      if(file.size>100*1024*1024)throw new Error('A selected file exceeds the maximum 100 MB upload limit.');
      hashes.push(Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await file.arrayBuffer()))).map(byte=>byte.toString(16).padStart(2,'0')).join(''));
    }
    if(!hashes.length)return [];
    const response=await apiFetch(`${API}/documents/duplicates`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({hashes})});
    const data=await response.json();
    if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'Duplicate checking failed. Please retry.');
    const matches:DuplicateMatch[]=data.matches;
    return candidates.map((file,index)=>({filename:file.name,matches:matches.filter(match=>match.sha256===hashes[index]),local:hashes.indexOf(hashes[index])!==index}))
      .filter(item=>item.matches.length||item.local);
  }

  async function openDuplicate(match:DuplicateMatch){
    setBusy(true);
    try{
      const response=await apiFetch(`${API}/decisions?case_id=${encodeURIComponent(match.case_id)}&limit=1`);
      const data=await response.json();
      if(!response.ok)throw new Error('The existing case could not be opened.');
      if(data.items.length){setDuplicateWarnings([]);await openDecision(data.items[0]);}
      else{setNotice('The existing case has no saved decision yet. Find it in Case history and choose Analyze case.');setActiveView('history');}
    }catch(error){setNotice(error instanceof Error?error.message:'Could not open existing case.','error');}
    finally{setBusy(false);}
  }

  function goToReviewTask(task:ReviewTask){
    if(task.id==='reanalyze' && currentUser?.role!=='submitter'){void reanalyzeReviewedCase();return;}
    if(task.field)setRequestedMissingField(task.field);
    if(task.claim?.document_id){setPreviewDocumentId(task.claim.document_id);setPreviewPage(task.claim.page||1);}
    const target=currentUser?.role==='submitter' && task.target!=='case-evidence'?'case-evidence':task.target;
    setActiveView('case');setCaseTab(target==='case-evidence'||target==='case-attachment'?'evidence':target==='policy-findings'?'summary':'review');
    requestAnimationFrame(()=>{
      const element=document.getElementById(target) || document.getElementById('source-review') || document.getElementById('case-evidence');
      if(element instanceof HTMLDetailsElement)element.open=true;
      element?.scrollIntoView({behavior:'smooth',block:'center'});
      element?.querySelector<HTMLElement>('summary,input,button,select')?.focus({preventScroll:true});
    });
  }

  async function attachCaseEvidence(allowDuplicate=false){
    if(!caseFile || !caseId)return;
    setBusy(true);setNotice('');
    try{
      const warnings=await scanDuplicates([caseFile]);
      if(warnings.length && (!allowDuplicate||!duplicateReason.trim())){setDuplicateWarnings(warnings);setDuplicateTarget('current');return;}
      const form=new FormData();form.append('file',caseFile);
      if(documentSource)form.append('source_id',documentSource);
      if(allowDuplicate)form.append('duplicate_reason',duplicateReason.trim());
      const response=await apiFetch(`${API}/cases/${caseId}/documents`,{method:'POST',body:form});
      const data=await response.json();
      if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:data.detail?.message||'Could not attach evidence.');
      const evidenceResponse=await apiFetch(`${API}/cases/${caseId}/evidence`);
      if(!evidenceResponse.ok)throw new Error('Evidence was saved, but refreshing failed. Reopen the case to continue.');
      const evidence=await evidenceResponse.json();setClaims(evidence.claims);setSourceDocuments(evidence.documents);
      setPreviewDocumentId(data.document.id);setPreviewPage(1);setVerificationChanged(true);setCaseFile(null);setDuplicateWarnings([]);setDuplicateReason('');
      setNotice('Evidence attached to this case. Verify its claims and create a new decision to apply it.');
    }catch(error){setNotice(error instanceof Error?error.message:'Could not attach evidence.','error');}
    finally{setBusy(false);}
  }

  async function create(allowDuplicate=false) {
    const key=JSON.stringify({title,documentSource,paymentSource,paymentVendor,paymentInvoiceId,paymentAmount,paymentCurrency,paymentStatus,user:currentUser?.username,organization:currentUser?.organization_id,files:files.map(file=>[file.name,file.size,file.lastModified])});
    if(intakeRef.current?.key!==key)intakeRef.current=null;
    let intake=intakeRef.current;
    setBusy(true);setNotice('');
    try{
      setProgressStage('Checking for duplicate documents…');
      const warnings=await scanDuplicates(files.filter((_,index)=>!intake?.uploaded.has(index)));
      if(warnings.length && (!allowDuplicate||!duplicateReason.trim())){setDuplicateWarnings(warnings);setDuplicateTarget('new');setBusy(false);return;}
    }catch(error){setNotice(error instanceof Error?error.message:'Could not check documents.','error');setBusy(false);setProgressStage('');return;}
    finally{setProgressStage('');}
    // Preflight returns before creating a case, so a warning never leaves an empty case.
    setReport(null);
    setReplayResult(null);
    setVerificationChanged(false);
    setGraph(null);
    setClaims([]);
    setSourceDocuments([]);setPreviewDocumentId('');setCaseFile(null);
    setCaseId('');
    setSelectedEvidence('');
    setGraphNodeFilter('all');
    setGraphRelationFilter('all');
    setOutcomeMatches(null);
    setAttributions([]);
    setAttributionRationale('');
    setAttributionContributor('');
    try {
      let currentCase:{id:string};
      if(intake)currentCase={id:intake.id};
      else{
        setProgressStage('Creating case…');
        const created=await apiFetch(`${API}/cases`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:title||'Expense review'})});
        if(!created.ok){const error=await created.json().catch(()=>({}));throw new Error(error.detail||'Could not create case');}
        currentCase=await created.json();
        intake={key,id:currentCase.id,uploaded:new Set(),structuredAdded:false};intakeRef.current=intake;
      }
      setCaseId(currentCase.id);setCaseTitle(title||'Expense review');
      const unsupportedLanguageFiles: string[] = [];
      for (const [index, file] of files.entries()) {
        if(intake.uploaded.has(index))continue;
        setProgressStage(`Uploading document ${index + 1} of ${files.length}…`);
        const form = new FormData();
        form.append('file', file);
        if (documentSource) form.append('source_id', documentSource);
        if (allowDuplicate) form.append('duplicate_reason', duplicateReason.trim());
        const uploaded = await apiFetch(`${API}/cases/${currentCase.id}/documents`, { method: 'POST', body: form });
        if (!uploaded.ok) {
          const error = await uploaded.json();
          throw new Error(typeof error.detail==='string'?error.detail:error.detail?.message||'Document upload failed');
        }
        const uploadData = await uploaded.json();
        intake.uploaded.add(index);
        if (uploadData.document?.extraction_status === 'unsupported_language') {
          unsupportedLanguageFiles.push(file.name);
        }
      }
      const facts: Record<string, string> = {};
      if (paymentVendor.trim()) facts.vendor = paymentVendor.trim();
      if (paymentInvoiceId.trim()) facts.invoice_id = paymentInvoiceId.trim();
      if (paymentAmount.trim()) facts.payment_amount = paymentAmount.trim();
      if (paymentStatus) facts.payment_status = paymentStatus;
      if (Object.keys(facts).length && !intake.structuredAdded) {
        setProgressStage('Adding structured payment evidence…');
        const structured = await apiFetch(`${API}/cases/${currentCase.id}/structured-evidence`, {
          method: 'POST', headers: {'Content-Type':'application/json'},
          body: JSON.stringify({facts, source_name:'Structured payment record', currency:paymentCurrency, source_id:paymentSource || null}),
        });
        if (!structured.ok) {
          const error = await structured.json();
          throw new Error(error.detail || 'Could not add structured payment evidence');
        }
        intake.structuredAdded=true;
      }
      setProgressStage('Analyzing evidence and policy…');
      const analyzed = await apiFetch(`${API}/cases/${currentCase.id}/analyze`, { method: 'POST' });
      if (!analyzed.ok) {
        const error = await analyzed.json().catch(() => ({}));
        throw new Error(error.detail || 'Analysis failed');
      }
      const analyzedReport = await analyzed.json();
      setReport(analyzedReport);setActiveView('case');setCaseTab('summary');
      setVerificationChanged(false);
      setVerifiedDecision(analyzedReport.decision);
      setOutcomeMatches(null);
      setAttributions([]);
      setAttributionRationale('');
      setProgressStage('Loading evidence and audit details…');
      const evidenceResponse = await apiFetch(`${API}/cases/${currentCase.id}/evidence`);
      if (evidenceResponse.ok) {
        const evidenceData = await evidenceResponse.json();
        const loadedClaims: Claim[] = evidenceData.claims;
        setClaims(loadedClaims);
        setSourceDocuments(evidenceData.documents || []);
        setPreviewDocumentId(evidenceData.documents?.[0]?.id || '');
        setPreviewPage(1);
        setAttributionContributor(loadedClaims[0]?.evidence_id || '');
      } else {
        setClaims([]);
        setSourceDocuments([]);
        setPreviewDocumentId('');
        setAttributionContributor('');
      }
      await refreshGraph(currentCase.id);
      await refreshTimeline(currentCase.id);
      intakeRef.current=null;
      setFiles([]);setTitle('');setDemoScenario('');setDuplicateWarnings([]);setDuplicateReason('');
      if (uploadInput.current) uploadInput.current.value = '';
      setPaymentVendor('');
      setPaymentInvoiceId('');
      setPaymentAmount('');
      setPaymentCurrency('INR');
      setPaymentStatus('');
      await refreshStatus();
      setNotice(unsupportedLanguageFiles.length
        ? `Analysis completed. ${unsupportedLanguageFiles.join(', ')} could not be read because only English invoices are supported; they need manual review.`
        : 'Analysis completed. Evidence remains linked to its source.');
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not reach the API.','error');
    } finally {
      setProgressStage('');
      setBusy(false);
    }
  }

  function reportDiffersFromClaims(candidate: Claim[], currentReport: Report | null = report, documents: UploadedDocument[] = sourceDocuments) {
    const snapshotClaims = currentReport?.input_snapshot?.payload?.case?.claims;
    return claimsDiffer(snapshotClaims,candidate) || Boolean(currentReport?.documents && (
      currentReport.documents.length!==documents.length || documents.some(document=>!currentReport.documents?.some(saved=>saved.evidence_id===document.id))));
  }

  async function updateClaimVerification(claim: Claim, status: Claim['verification_status']) {
    if (!caseId || claim.verification_status === status) return;
    setBusy(true);
    try {
      const response = await apiFetch(`${API}/cases/${caseId}/claims/${claim.claim_id}/verification`, {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({status, note:verificationNotes[claim.claim_id]?.trim() || ''}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not record the claim review');
      const updatedClaims = claims.map(item => item.claim_id === claim.claim_id
        ? {...item, verification_status:data.verification_status} : item);
      setClaims(updatedClaims);
      setVerificationChanged(reportDiffersFromClaims(updatedClaims));
      await Promise.all([refreshGraph(caseId), refreshTimeline(caseId)]);
      setNotice(status === 'verified'
        ? 'Claim marked as matched to its source. Create a new decision to apply the review.'
        : status === 'rejected'
          ? 'Claim flagged as a source mismatch. Create a new decision to apply the review.'
          : 'Claim returned to unreviewed. Create a new decision to apply the review.');
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not record the claim review.','error');
    } finally { setBusy(false); }
  }

  async function correctClaim(claim: Claim) {
    const value = correctionValues[claim.claim_id]?.trim();
    const note = verificationNotes[claim.claim_id]?.trim();
    if (!caseId || !value || !note) return;
    setBusy(true);
    try {
      const response = await apiFetch(`${API}/cases/${caseId}/claims/${claim.claim_id}/correction`, {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({value,note}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not correct the claim');
      const updatedClaims = claims.map(item => item.claim_id === claim.claim_id
        ? {...item, value:data.value, extracted_value:data.extracted_value,
            correction_note:data.correction_note, verification_status:'unverified' as const} : item);
      setClaims(updatedClaims);
      setVerificationChanged(true);
      setCorrectionValues(current => ({...current,[claim.claim_id]:''}));
      await Promise.all([refreshGraph(caseId), refreshTimeline(caseId)]);
      setNotice('Corrected claim saved as unverified. Confirm it against the source, then create a new decision.');
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not correct the claim.','error'); }
    finally { setBusy(false); }
  }

  async function addMissingClaim(field: string) {
    if (!caseId || !previewDocumentId || !missingValue.trim() || !missingNote.trim()) return;
    setBusy(true);
    try {
      const response = await apiFetch(`${API}/cases/${caseId}/claims`, {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({field_name:field, value:missingValue.trim(), note:missingNote.trim(),
          document_id:previewDocumentId, page:previewPage}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not add the missing detail');
      setClaims(current => [...current, data as Claim]);
      setVerificationChanged(true);
      setMissingValue('');
      setMissingNote('');
      await Promise.all([refreshGraph(caseId), refreshTimeline(caseId)]);
      setNotice('Detail added as unverified. Confirm it against the original page, then create a new decision.');
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not add the missing detail.','error'); }
    finally { setBusy(false); }
  }

  async function reanalyzeReviewedCase() {
    if (!caseId) return;
    setBusy(true);
    setProgressStage('Creating a new decision from reviewed evidence…');
    try {
      const response = await apiFetch(`${API}/cases/${caseId}/analyze`, {method:'POST'});
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not analyze reviewed evidence');
      setReport(data);setCaseTab('summary');
      setVerificationChanged(false);
      setVerifiedDecision(data.decision);
      setOutcomeMatches(null);
      setAttributions([]);
      setAttributionRationale('');
      const evidenceResponse = await apiFetch(`${API}/cases/${caseId}/evidence`);
      if (!evidenceResponse.ok) throw new Error('The new decision was saved, but its evidence could not be refreshed');
      const loadedClaims: Claim[] = (await evidenceResponse.json()).claims;
      setClaims(loadedClaims);
      setAttributionContributor(loadedClaims[0]?.evidence_id || '');
      setReplayClaimId(loadedClaims[0]?.claim_id || '');
      await Promise.all([refreshGraph(caseId), refreshTimeline(caseId), refreshStatus()]);
      setNotice(`New decision recorded: ${data.decision}. The earlier decision and its snapshot remain in history.`);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not analyze reviewed evidence.','error');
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
        body: JSON.stringify({verified_decision:verifiedDecision, note:'Verified in the TrustChain review workspace.', evidence:report.evidence_used}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not record verified outcome');
      setOutcomeMatches(data.matches_prediction);
      if (caseId) { await refreshGraph(caseId); await refreshTimeline(caseId); }
      setNotice(`Verified outcome recorded. ${data.matches_prediction ? 'It matches' : 'It differs from'} the recorded decision.`);
      await Promise.all([refreshStatus(), refreshSourceReliability()]);
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not record feedback.','error'); }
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
      await Promise.all([refreshStatus(), refreshSourceReliability()]);
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not record error attribution.','error'); }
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
      setReplayResult(data);
      if (caseId) { await refreshGraph(caseId); await refreshTimeline(caseId); }
      setNotice(`Replay result: ${data.decision}. ${data.replay.change_detected ? 'The decision changed.' : 'The decision stayed the same.'}`);
      await refreshStatus();
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not run replay.','error'); }
    finally { setBusy(false); }
  }

  async function downloadReport() {
    if (!report) return;
    try {
      const response = await apiFetch(`${API}/decisions/${report.decision_id}/export`);
      if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        throw new Error(error.detail || 'Could not export the audit report');
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `trustchain-decision-${report.decision_id}.json`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not export the audit report.','error');
    }
  }

  async function downloadPassport() {
    if (!report) return;
    try {
      const response = await apiFetch(`${API}/decisions/${report.decision_id}/passport`);
      if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        throw new Error(error.detail || 'Could not create the decision passport');
      }
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.href = url;
      link.download = `trustchain-passport-${report.decision_id}.html`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not create the decision passport.','error');
    }
  }

  async function openDecision(summary:Pick<DecisionSummary,'decision_id'>&Partial<DecisionSummary>,tab:CaseTab='summary') {
    setActiveView('case');setCaseTab(tab);
    setBusy(true);
    try {
      const response = await apiFetch(`${API}/decisions/${summary.decision_id}`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not load decision');
      const [evidenceResponse, feedbackResponse, attributionResponse] = await Promise.all([
        apiFetch(`${API}/cases/${data.case_id}/evidence`),
        apiFetch(`${API}/decisions/${summary.decision_id}/feedback`),
        apiFetch(`${API}/decisions/${summary.decision_id}/attribution`),
      ]);
      if (!evidenceResponse.ok) throw new Error('Could not load the decision evidence');
      const evidenceData = await evidenceResponse.json();
      setReport(data);
      setReplayResult(null);
      setCaseId(data.case_id);
      setCaseTitle(summary.case_title||data.input_snapshot?.payload?.case?.title||'Expense review');
      setOutcomeMatches(null);
      setAttributions([]);
      setSelectedEvidence('');
      setGraphNodeFilter('all');
      setGraphRelationFilter('all');
      setReplayValue('');
      setVerifiedDecision(data.decision);setGraph(null);setTimeline([]);
      setVerificationNotes({});setCorrectionValues({});setDuplicateWarnings([]);setCaseFile(null);
      setClaims(evidenceData.claims);
      setSourceDocuments(evidenceData.documents || []);
      setPreviewDocumentId(evidenceData.documents?.[0]?.id || '');
      setPreviewPage(1);
      setVerificationChanged(reportDiffersFromClaims(evidenceData.claims, data, evidenceData.documents || []));
      setAttributionContributor(evidenceData.claims[0]?.evidence_id || '');
      setReplayClaimId(evidenceData.claims[0]?.claim_id || '');
      if (feedbackResponse.ok) {
        const feedback = await feedbackResponse.json();
        if (feedback) {
          setOutcomeMatches(feedback.matches_prediction);
          setVerifiedDecision(feedback.verified_decision);
        }
      }
      if (attributionResponse.ok) setAttributions(await attributionResponse.json());
      await Promise.all([refreshGraph(data.case_id), refreshTimeline(data.case_id)]);
      setNotice('Case opened.');
      window.scrollTo({top:0,behavior:'smooth'});
    } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not load decision.','error'); }
    finally { setBusy(false); }
  }

  const matchingSources=sources.filter(source=>`${source.display_name} ${source.reference}`.toLowerCase().includes(sourceSearch.trim().toLowerCase()));
  const pending = report?.documents?.filter(d => d.extraction_status !== 'complete').length ?? 0;
  const reportFacts = report?.input_snapshot?.payload?.case?.claims?.filter(claim =>
    ['vendor','invoice_id','date','amount','payment_amount','payment_status','category','manager_approval'].includes(claim.field_name)
    && claim.value !== null && claim.value !== undefined && String(claim.value).trim() !== '') ?? [];
  const readableMissing = report?.missing_evidence.map(field => evidenceFieldLabels[field] || field.replaceAll('_',' ')) ?? [];
  const unsupportedLanguage = report?.documents?.some(document => document.extraction_status === 'unsupported_language') ?? false;
  const reportExplanation = !report ? '' : unsupportedLanguage
    ? 'This document appears to be in a language the system does not support. Its contents were not used to make the decision.'
    : pending
      ? 'The system could not extract readable text from every page. The scan may be faint, blurred, low-resolution, or image-only; a reviewer should inspect the original.'
    : readableMissing.length
      ? `Required information is missing: ${readableMissing.join(', ')}.`
      : report.contradictions.length
        ? 'The invoice evidence does not agree. Compare the conflicting details before deciding.'
        : report.audit.verdict !== 'AGREE'
          ? 'The independent check could not confirm the proposed result. Review the evidence and audit findings.'
          : report.decision === 'REJECT'
            ? 'A configured expense policy rejected this claim. Review the policy result and supporting evidence.'
            : report.decision === 'APPROVE'
              ? 'Required invoice details were found, configured policy checks passed, and the independent check agreed.'
              : report.reasons?.[0] || 'This case needs a human review before it can be resolved.';
  const reportNextStep = !report ? '' : unsupportedLanguage
    ? 'Have a reviewer check this document manually or provide an English version.'
    : pending
      ? 'Open the original document and check the unreadable page. If it is legible, try a higher-resolution, well-lit scan; if not, have a reviewer transcribe or verify it.'
    : readableMissing.length
      ? `Add evidence for ${readableMissing.join(', ')}, then run the review again.`
      : report.contradictions.length
        ? 'Compare the cited sources, record which information is correct, then review again.'
        : report.audit.verdict !== 'AGREE'
          ? 'Open the audit findings and check each cited detail against the source document.'
          : report.decision === 'REJECT'
            ? 'Review the policy finding and document the outcome.'
            : report.decision === 'MANUAL_REVIEW'
              ? 'Inspect the source evidence and record a reviewer decision.'
              : 'No follow-up is currently requested. A reviewer can still inspect the source evidence.';
  const graphNodeTypes = Array.from(new Set<string>(graph?.nodes.map(node => String(node.data.nodeType ?? 'Unknown')) ?? [])).sort();
  const graphRelations = Array.from(new Set<string>(graph?.edges.map(edge => String(edge.data?.rawRelation ?? edge.label ?? '')) ?? [])).sort();
  const graphStatuses = Array.from(new Set<string>(graph?.nodes.map(node => String(node.data.status ?? '')).filter(Boolean) ?? [])).sort();
  const visibleGraphNodes = graph?.nodes.filter(node => graphNodeFilter === 'all'
    || graphNodeFilter.startsWith('status:') && node.data.status === graphNodeFilter.slice(7)
    || node.data.nodeType === graphNodeFilter) ?? [];
  const visibleGraphNodeIds = new Set(visibleGraphNodes.map(node => node.id));
  const visibleGraphEdges = graph?.edges.filter(edge =>
    (graphRelationFilter === 'all' || edge.data?.rawRelation === graphRelationFilter || edge.label === graphRelationFilter)
    && visibleGraphNodeIds.has(edge.source) && visibleGraphNodeIds.has(edge.target)) ?? [];
  const matchingReviewQueue=reviewQueue.filter(item=>(reviewFilter==='ALL'||item.review_status===reviewFilter)&&`${item.case_title} ${item.assigned_to||''}`.toLowerCase().includes(queueSearch.trim().toLowerCase()));
  const visibleReviewQueue=matchingReviewQueue.slice(queuePage*20,(queuePage+1)*20);
  const replayField = claims.find(claim => claim.claim_id === replayClaimId)?.field_name;
  const previewDocument = sourceDocuments.find(document => document.id === previewDocumentId);
  const missingFields=report?.missing_evidence.filter(field=>!claims.some(claim=>claim.field_name===field)) || [];
  const nextMissingField=missingFields.includes(requestedMissingField)?requestedMissingField:missingFields[0];
  function nextReviewAction(item: ReviewQueueItem) {
    if (item.missing_evidence.length) return `Request or attach: ${item.missing_evidence.join(', ')}.`;
    if (item.unresolved_contradictions) return 'Compare the conflicting source records and document which value is supported.';
    if (item.audit_verdict !== 'AGREE') return 'Inspect the auditor findings and verify the cited claims against their source excerpts.';
    if (item.priority === 'HIGH') return 'Review the source claims and policy checks before resolving this high-priority case.';
    return 'Confirm the evidence and add a short resolution note.';
  }
    const intakePanel=(<>        <article className="panel intake-panel" id="new-decision"><form onSubmit={event=>{event.preventDefault();void create();}}><fieldset disabled={busy} aria-label="Case evidence details">
          <div className="panelhead"><div><small>EXPENSE REVIEW</small><h2>Case details &amp; documents</h2></div></div>
          <details className="scenario-lab"><summary>Try a sample case</summary><strong>Guided scenario lab</strong><p className="hint">Synthetic fixtures run through the same upload, analysis, audit, and ledger workflow as a real case.</p><div>{demoScenarios.map(scenario=><button type="button" key={scenario.id} className={demoScenario===scenario.id?'selected':''} disabled={busy} onClick={()=>void loadSampleInvoice(scenario.id)}>{scenario.label}</button>)}</div>{demoScenario && <small>{demoScenarios.find(scenario=>scenario.id===demoScenario)?.description}</small>}</details>
          <label>Case name<input maxLength={160} value={title} onChange={e => setTitle(e.target.value)} placeholder="e.g. March travel reimbursement"/></label>
          <label>Evidence documents<input ref={uploadInput} type="file" multiple accept=".txt,.csv,.json,.pdf,.png,.jpg,.jpeg" disabled={busy} onChange={e => {setFiles(Array.from(e.target.files || []));setDuplicateWarnings([]);setDuplicateReason('');}}/></label>
          <label>Document issuer<select value={documentSource} onChange={e => setDocumentSource(e.target.value)}><option value="">Unregistered · this upload only</option>{sources.map(source => <option key={source.id} value={source.id}>{source.display_name} · {source.reference}</option>)}</select></label>
          <p className="hint">Select an issuer you have verified. Its outcome history informs future reviews. This selection applies to all documents in this upload.</p>
          {currentUser?.role==='admin' && <button type="button" className="link-button" onClick={()=>setActiveView('sources')}>Manage registered issuers</button>}
          {files.length > 0 && <p className="hint">{files.length} document{files.length === 1 ? '' : 's'} selected: {files.map(selected => selected.name).join(', ')}</p>}
          <details className="structured-entry"><summary>Add structured payment record <span>(optional)</span></summary><div className="structured-grid">          <label>Payment record source<select value={paymentSource} onChange={e => setPaymentSource(e.target.value)}><option value="">Unregistered · this record only</option>{sources.map(source => <option key={source.id} value={source.id}>{source.display_name} · {source.reference}</option>)}</select></label>
<label>Vendor<input value={paymentVendor} onChange={e => setPaymentVendor(e.target.value)} placeholder="e.g. Acme Services"/></label><label>Invoice ID<input value={paymentInvoiceId} onChange={e => setPaymentInvoiceId(e.target.value)} placeholder="e.g. INV-1042"/></label><label>Payment amount<input type="number" min="0.01" step="0.01" inputMode="decimal" value={paymentAmount} onChange={e => setPaymentAmount(e.target.value)} placeholder="e.g. 1250.00"/></label><label>Currency<select value={paymentCurrency} onChange={e => setPaymentCurrency(e.target.value)}><option value="INR">INR · Indian rupee</option><option value="USD">USD · US dollar</option><option value="EUR">EUR · Euro</option><option value="GBP">GBP · Pound sterling</option></select></label><label>Payment status<select value={paymentStatus} onChange={e => setPaymentStatus(e.target.value)}><option value="">Not provided</option><option value="paid">Paid</option><option value="pending">Pending</option><option value="unpaid">Unpaid</option></select></label></div></details>
          <p className="hint">English invoices are supported. Other detected languages are sent to manual review without extracting claims. English extraction can still miss details, so check the source before deciding.</p>
          <button type="submit" disabled={busy||(!files.length&&!paymentVendor.trim()&&!paymentInvoiceId.trim()&&!paymentAmount.trim()&&!paymentStatus)}>{busy ? 'Processing…' : 'Create case & analyze'}</button>
          </fieldset></form></article></>);
  const resultPanel=(<>        <article className="panel result" id="decision-findings">
          <div className="panelhead"><div><small>LATEST RESULT</small><h2>{report ? 'Decision report' : 'Awaiting a case'}</h2></div><ShieldCheck/></div>
          {report ? <>
            <div className={`decision ${report.decision}`}>{report.decision.replace('_', ' ')}</div>
            <section className="plain-summary" aria-label="Plain-language review summary">
              <strong>What this result means</strong><p>{reportExplanation}</p>
              <details className="summary-facts"><summary>Extracted invoice details</summary>
              {reportFacts.length ? <dl>{reportFacts.map((fact,index) => <React.Fragment key={`${fact.field_name}-${index}`}><dt>{evidenceFieldLabels[fact.field_name] || fact.field_name}</dt><dd>{['amount','payment_amount'].includes(fact.field_name) && fact.currency ? `${fact.currency} ` : ''}{String(fact.value)}</dd></React.Fragment>)}</dl> : <p className="muted">No invoice details are available in this decision snapshot.</p>}</details>
              <strong>Suggested next step</strong><p>{reportNextStep}</p>
            </section>
            <p className="hint">Proposal: <strong>{report.proposed_decision.replaceAll('_',' ')}</strong> · Independent check: <strong>{report.audit.verdict === 'AGREE' ? 'Agreed' : report.audit.verdict === 'DISAGREE' ? 'Disagreed' : 'Could not confirm'}</strong></p>
            <details id="policy-findings" className="recorded-findings"><summary>Policy and audit findings</summary><ul>{report.policy_checks?.map(check=><li key={check.policy}><strong>{check.policy}: {check.status}</strong><p>{check.explanation||check.action||'No explanation recorded.'}</p></li>)}</ul><ul>{report.audit.findings.map((finding,index)=><li key={index}>{finding}</li>)}</ul></details>
            <details className="score-details"><summary>Score breakdown</summary><div className="score-breakdown">{Object.entries(report.score_breakdown.components).map(([name, value]) => <div key={name}><span>{{completeness:'Required information',consistency:'Evidence consistency',source_reliability:'Source track record',verification:'Source verification',audit_agreement:'Independent check'}[name] || name.replaceAll('_',' ')}</span><span>{Math.round(Number(value) * 100)} / 100</span></div>)}<small>Approval threshold: {report.score_breakdown.approve_threshold} / 100 · This score is a heuristic review aid, not a probability.</small></div></details>
            <dl>
              <dt>Evidence documents</dt><dd>{report.documents?.length ?? report.evidence_used.length}</dd>
              <dt>Invoice details found</dt><dd>{report.claim_count ?? 0}</dd>
              <dt>Pages needing OCR review</dt><dd>{pending}</dd>
              <dt>Required details missing</dt><dd>{readableMissing.join(', ') || 'None detected'}</dd>
              <dt>Evidence conflicts</dt><dd>{report.contradictions.length}</dd>
            </dl>
            {(report.documents?.length ?? 0) > 0 && !pending && readableMissing.length > 0 && <p className="hint">OCR returned readable text. Some required invoice details were not recognized; check the original page and correct or verify the claims below.</p>}

          </> : <p className="muted">Create a case to see its evidence based recommendation, policy checks and audit status.</p>}
        </article></>);
  const queuePanel=(<><article className="panel review-queue-panel">
        <div className="panelhead"><div><small>HUMAN REVIEW WORKLIST · {reviewQueueTotal} CASES</small><h2>Ranked by unresolved risk</h2></div><button type="button" className="secondary-button" disabled={reviewQueueLoading} onClick={() => void loadReviewQueue()}>{reviewQueueLoading ? 'Refreshing…' : 'Refresh queue'}</button></div>
        <label className="queue-search">Search review queue<input type="search" value={queueSearch} onChange={event=>setQueueSearch(event.target.value)} placeholder="Case name or assignee"/></label>
        <div className="review-queue-filters" role="group" aria-label="Filter review queue">
          {(['ALL','OPEN','IN_REVIEW','RESOLVED'] as const).map(status => <button type="button" key={status} className={reviewFilter===status?'selected':''} aria-pressed={reviewFilter===status} onClick={() => setReviewFilter(status)}>{status==='ALL'?'All':status==='IN_REVIEW'?'In review':status==='RESOLVED'?'Resolved':'Open'} <span>{status==='ALL'?reviewQueueTotal:reviewStatusCounts[status]}</span></button>)}
        </div>
        {reviewQueueError && <p className="queue-error" role="alert">{reviewQueueError}</p>}
        {reviewQueueMessage && <p className="notice" role="status">{reviewQueueMessage}</p>}
        {reviewQueueLoading && !reviewQueue.length ? <p className="muted" role="status">Loading review queue…</p> : reviewQueue.length === 0 ? <div className="queue-empty"><ClipboardList/><h2>No analyzed cases yet</h2><p>Cases appear here after a decision has been recorded.</p></div> : visibleReviewQueue.length === 0 ? <div className="queue-empty"><h2>No cases in this status</h2><p>Change the search or status filter to see more cases.</p></div> : <div className="review-queue-list">{visibleReviewQueue.map((item,index) => {
          const draft = reviewDrafts[item.case_id] || {status:item.review_status,assigned_to:item.assigned_to || '',note:item.review_note || ''};
          return <article className={`review-queue-card priority-${item.priority.toLowerCase()}`} key={item.case_id}>
            <div className="review-card-heading"><div><span className={`priority-badge priority-${item.priority.toLowerCase()}`}>{item.priority} PRIORITY · {item.priority_score}</span><span className={`review-status-badge status-${item.review_status.toLowerCase()}`}>{item.review_status.replace('_',' ')}</span></div><button type="button" className="secondary-button" disabled={busy} onClick={() => void openDecision(item)}>Open case</button></div>
            <div className="review-case-title"><h2>{item.case_title}</h2><span className={`decision ${item.decision}`}>{item.decision.replace('_',' ')}</span><span className="review-score">Trust {item.trust_score} / 100</span></div>
            <small>Decision recorded {new Date(item.created_at).toLocaleString()}</small>
            <details className="review-risk-block"><summary>Why this case needs attention</summary><ul>{item.risk_reasons.map((reason,reasonIndex)=><li key={`${item.case_id}-${reasonIndex}`}>{reason}</li>)}</ul><div className="review-risk-facts"><span>Missing evidence: {item.missing_evidence.length}</span><span>Unresolved conflicts: {item.unresolved_contradictions}</span><span>Audit: {item.audit_verdict.replace('_',' ')}</span></div><p className="next-action"><strong>Suggested next step</strong>{nextReviewAction(item)}</p></details>
            <details className="queue-edit"><summary>Update assignment or status</summary><form className="review-update-form" onSubmit={event => void saveReview(event,item)}>
              <label>Assignee label<input maxLength={120} value={draft.assigned_to} onChange={event=>updateReviewDraft(item.case_id,{assigned_to:event.target.value})} placeholder="e.g. Finance reviewer A"/></label>
              <label>Review status<select value={draft.status} onChange={event=>updateReviewDraft(item.case_id,{status:event.target.value as ReviewStatus})}><option value="OPEN">Open</option><option value="IN_REVIEW">In review</option><option value="RESOLVED">Resolved</option></select></label>
              <label className="review-note-field">Review or resolution note<textarea maxLength={2000} required={draft.status==='RESOLVED'} value={draft.note} onChange={event=>updateReviewDraft(item.case_id,{note:event.target.value})} placeholder={draft.status==='RESOLVED'?'Required: explain how this case was resolved.':'Add context for the next reviewer.'}/></label>
              <p className="hint review-identity-note">Assignee is a label. Your signed-in account is recorded on the review action.</p>
              <button type="submit" disabled={Boolean(reviewQueueSaving)}>{reviewQueueSaving===item.case_id?'Saving…':'Save review update'}</button>
            </form></details>
          </article>;
        })}</div>}
      {matchingReviewQueue.length>20 && <div className="history-pagination"><button type="button" className="secondary-button" disabled={!queuePage} onClick={()=>setQueuePage(page=>page-1)}>Previous reviews</button><span>{queuePage*20+1}–{Math.min((queuePage+1)*20,matchingReviewQueue.length)} of {matchingReviewQueue.length}</span><button type="button" className="secondary-button" disabled={(queuePage+1)*20>=matchingReviewQueue.length} onClick={()=>setQueuePage(page=>page+1)}>Next reviews</button></div>}</article></>);
  const reviewPanel=(<>      {currentUser && currentUser.role !== 'submitter' && report && <article className="panel verification-panel" id="source-review"><div className="panelhead"><div><small>SOURCE REVIEW</small><h2>Confirm extracted facts</h2></div><ShieldCheck/></div>
        <p className="hint">Compare each extracted value with its source excerpt. Your review is added to the audit ledger. A changed review leaves the current decision untouched until you create a new one.</p>
        <div className="source-review-grid"><div>{nextMissingField && sourceDocuments.length > 0 && <form className="claim-review" onSubmit={event => {event.preventDefault(); void addMissingClaim(nextMissingField);}}>
          {missingFields.length>1 && <label>Missing detail to add<select value={nextMissingField} onChange={event=>setRequestedMissingField(event.target.value)}>{missingFields.map(field=><option key={field} value={field}>{evidenceFieldLabels[field]||field.replaceAll('_',' ')}</option>)}</select></label>}
          <strong>Add missing {evidenceFieldLabels[nextMissingField] || nextMissingField.replaceAll('_',' ')}</strong>
          <p className="hint">Check the original file on the right. Select its page and record where the value appears. This new claim needs a separate confirmation.</p>
          <label>Value<input required maxLength={512} value={missingValue} onChange={event => setMissingValue(event.target.value)} placeholder={nextMissingField === 'date' ? 'YYYY-MM-DD' : nextMissingField === 'amount' || nextMissingField === 'payment_amount' ? 'EUR 123.45' : 'Value shown in source'}/></label>
          <label>Where it appears on this page<input required maxLength={1000} value={missingNote} onChange={event => setMissingNote(event.target.value)} placeholder="Describe the exact source line or area"/></label>
          <button type="submit" disabled={busy || !previewDocumentId}>Add detail from selected document and page</button>
        </form>}{claims.length ? <div className="claim-review-list">{claims.map(claim => <section className="claim-review" id={`claim-${claim.claim_id}`} key={claim.claim_id}>
          <div className="claim-review-heading"><div><strong>{evidenceFieldLabels[claim.field_name]||claim.field_name.replaceAll('_',' ')}</strong><span>{claim.extracted_value !== null && claim.extracted_value !== undefined ? 'Reviewer corrected: ' : ''}{String(claim.value ?? '—')}</span></div><span className={`claim-status ${claim.verification_status}`}>{claim.verification_status}</span></div>
          {claim.correction_note && <p className="hint">{claim.extracted_value !== null && claim.extracted_value !== undefined ? `Originally extracted: ${String(claim.extracted_value)} · ` : 'Reviewer supplied from source · '}Source note: {claim.correction_note}. Confirm the value against the original page before approval.</p>}
          <blockquote>{claim.text_span?.trim() || 'No source excerpt was retained for this extracted fact.'}</blockquote>
          <small>{claim.page ? `Page ${claim.page} · ` : ''}Evidence {claim.evidence_id.slice(0,12)}</small>
          {claim.document_id && <button type="button" className="secondary-button" onClick={() => {setPreviewDocumentId(claim.document_id || '');setPreviewPage(claim.page || 1);if(window.matchMedia('(max-width:900px)').matches)document.getElementById('original-document')?.scrollIntoView({behavior:'smooth',block:'start'});}}>View original document</button>}
          <details className="correction-editor" open={claim.correction_note?true:undefined}><summary>{claim.correction_note?'Add the source confirmation note':'Add a note or correction'}</summary>
          <label>Reviewer note <span>{claim.correction_note ? '(required to confirm)' : '(required for corrections)'}</span><input maxLength={1000} value={verificationNotes[claim.claim_id] || ''} onChange={event => setVerificationNotes(current => ({...current,[claim.claim_id]:event.target.value}))} placeholder="Explain a mismatch or note the source section"/></label>
          <label>Corrected value<input maxLength={512} value={correctionValues[claim.claim_id] ?? String(claim.value ?? '')} onChange={event => setCorrectionValues(current => ({...current,[claim.claim_id]:event.target.value}))} aria-label={`Corrected ${claim.field_name.replaceAll('_',' ')}`} /></label>
          <button type="button" disabled={busy || !correctionValues[claim.claim_id]?.trim() || !verificationNotes[claim.claim_id]?.trim()} onClick={() => void correctClaim(claim)}>Save correction</button></details>
          <div className="claim-review-actions"><button type="button" className="confirm-claim" disabled={busy || claim.verification_status === 'verified'} onClick={() => void updateClaimVerification(claim,'verified')}>Confirm from source</button><button type="button" className="reject-claim" disabled={busy || claim.verification_status === 'rejected'} onClick={() => void updateClaimVerification(claim,'rejected')}>Flag mismatch</button>{claim.verification_status !== 'unverified' && <button type="button" className="reset-claim" disabled={busy} onClick={() => void updateClaimVerification(claim,'unverified')}>Undo review</button>}</div>
        </section>)}</div> : <p className="muted">No extracted claims are available to verify. Add readable evidence or provide structured records.</p>}</div>
        <aside className="source-preview" id="original-document"><strong>Original document</strong>{sourceDocuments.length ? <><label>Uploaded file<select value={previewDocumentId} onChange={event => {setPreviewDocumentId(event.target.value);setPreviewPage(1);}}>{sourceDocuments.map(document => <option key={document.id} value={document.id}>{document.filename}</option>)}</select></label>{previewDocument?.mime_type === 'application/pdf' && (previewDocument.page_count || 0) > 1 && <label>Page<select value={previewPage} onChange={event => setPreviewPage(Number(event.target.value))}>{Array.from({length:previewDocument.page_count || 0},(_,index) => <option key={index} value={index+1}>{index+1}</option>)}</select></label>}{previewError && <p role="alert">{previewError}</p>}{previewUrl ? <img src={previewUrl} alt={`${previewDocument?.filename || 'Original document'}${previewDocument?.mime_type === 'application/pdf' ? `, page ${previewPage}` : ''}`}/> : previewText ? <pre>{previewText}</pre> : !previewError && <p className="hint">Loading original file…</p>}</> : <p className="hint">This case has no uploaded file. Structured records are shown in the claim details.</p>}</aside></div>

      </article>}
</>);
  const outcomePanel=(<>      {currentUser && currentUser.role !== 'submitter' && report && !verificationChanged && <article className="panel learning-panel"><div className="panelhead"><div><small>LEARNING & INVESTIGATION</small><h2>Verify and replay</h2></div><RefreshCw/></div>
        <div className="learning-grid"><section><h3>Verified outcome</h3><label>Confirmed result<select value={verifiedDecision} onChange={event => setVerifiedDecision(event.target.value as Report['decision'])}><option value="APPROVE">Approve</option><option value="REJECT">Reject</option><option value="MANUAL_REVIEW">Manual review</option></select></label><button disabled={busy || outcomeMatches !== null} onClick={submitFeedback}>{outcomeMatches === null ? 'Record verified outcome' : 'Outcome recorded'}</button>{outcomeMatches !== null && <p className="hint">{outcomeMatches ? 'Confirmed outcome matches the recorded decision.' : 'Confirmed outcome differs. Record an evidence-based error attribution below.'}</p>}</section>
        <section><h3>Counterfactual replay</h3><p className="hint"><strong>Simulation only.</strong> Replay results do not change the live case, review queue, or source reliability.</p><label>Claim to simulate<select value={replayClaimId} onChange={event => {setReplayClaimId(event.target.value);setReplayValue('');}}><option value="">Select a claim</option>{claims.map(claim => <option key={claim.claim_id} value={claim.claim_id}>{claim.field_name}: {String(claim.value)}</option>)}</select></label><label>Hypothetical value{replayField === 'manager_approval' ? <select value={replayValue} onChange={event => setReplayValue(event.target.value)}><option value="">Choose approval</option><option value="yes">Approved</option><option value="no">Denied</option></select> : replayField === 'payment_status' ? <select value={replayValue} onChange={event => setReplayValue(event.target.value)}><option value="">Choose status</option><option value="paid">Paid</option><option value="pending">Pending</option><option value="unpaid">Unpaid</option></select> : <input type={replayField === 'date' ? 'date' : replayField === 'amount' || replayField === 'payment_amount' ? 'number' : 'text'} step={replayField === 'amount' || replayField === 'payment_amount' ? '0.01' : undefined} value={replayValue} onChange={event => setReplayValue(event.target.value)} placeholder={replayField === 'amount' || replayField === 'payment_amount' ? 'e.g. 1250.00' : 'Enter a value to test'}/>}</label><button disabled={busy || !replayClaimId || !replayValue.trim()} onClick={runReplay}>Run simulation</button></section></div>
        {replayResult && <section className="replay-comparison"><div><small>ORIGINAL DECISION</small><strong className={`decision ${report.decision}`}>{report.decision.replaceAll('_',' ')}</strong><span>Score {report.trust_score}</span></div><div className="replay-arrow">→</div><div><small>REPLAY RESULT</small><strong className={`decision ${replayResult.decision}`}>{replayResult.decision.replaceAll('_',' ')}</strong><span>Score {replayResult.trust_score} · {replayResult.replay?.change_detected ? 'decision changed' : 'decision unchanged'}</span></div><div className="replay-diff"><strong>Changed evidence</strong>{replayResult.replay?.overrides.map(item=><p key={item.field_name}>{item.field_name.replaceAll('_',' ')}: <code>{String(item.original_value)}</code> → <code>{String(item.normalized_value_json.value)}</code></p>)}<strong>Next review action</strong><p>{replayResult.missing_evidence.length ? `Provide: ${replayResult.missing_evidence.join(', ')}.` : replayResult.contradictions.length ? 'Resolve the remaining conflicting source evidence.' : replayResult.decision==='MANUAL_REVIEW' ? replayResult.reasons.join(' ') : 'The replay passed its configured checks; the original record remains unchanged.'}</p></div></section>}
        {outcomeMatches === false && <section className="attribution-workspace"><h3>Error attribution</h3><p className="hint">Link the decision error to cited evidence. Source reliability changes only for high-confidence source attributions.</p><form onSubmit={submitAttribution} className="attribution-form"><label>Failure category<select value={attributionCategory} onChange={event => setAttributionCategory(event.target.value)}><option value="SOURCE">Source reliability</option><option value="EXTRACTION">Extraction</option><option value="RETRIEVAL">Retrieval</option><option value="CONTRADICTION">Contradiction</option><option value="POLICY">Policy</option><option value="DECISION">Decision logic</option><option value="CALIBRATION">Calibration</option></select></label><label>Contributing claim<select required value={attributionContributor} onChange={event => setAttributionContributor(event.target.value)}><option value="">Select cited evidence</option>{claims.map(claim => <option key={claim.claim_id} value={claim.evidence_id}>{claim.field_name}: {String(claim.value)}</option>)}</select></label><label>Attribution confidence <span className="confidence-value">{Math.round(attributionConfidence * 100)}%</span><input type="range" min="0" max="1" step="0.05" value={attributionConfidence} onChange={event => setAttributionConfidence(Number(event.target.value))}/></label><label>Reason<textarea required minLength={1} maxLength={4000} value={attributionRationale} onChange={event => setAttributionRationale(event.target.value)} placeholder="Explain how the cited evidence contributed to the incorrect decision."/></label><button disabled={busy || !attributionContributor || !attributionRationale.trim()}>Save attribution</button></form>{attributions.length > 0 && <div className="attribution-list"><strong>Recorded attributions</strong>{attributions.map(item => <div key={item.id}><span>{item.category} · {Math.round(item.confidence * 100)}%</span><span>{item.contributors.items.join(', ')}</span><p>{item.rationale}</p></div>)}</div>}</section>}

      </article>}
</>);
  const evidencePanel=(<>      {caseId && <>
        <article className="panel review-tools" id="case-attachment"><h2>Attach evidence to this case</h2><p className="hint">Add a readable source to the current case. A new analysis is required to use it; saved decisions stay unchanged.</p><label>Additional evidence<input type="file" disabled={busy} accept=".txt,.csv,.json,.pdf,.png,.jpg,.jpeg" onChange={event=>{setCaseFile(event.target.files?.[0]||null);event.target.value='';setDuplicateWarnings([]);setDuplicateReason('');}}/></label>{caseFile && <p>Selected: {caseFile.name}</p>}<button disabled={busy||!caseFile} onClick={()=>void attachCaseEvidence()}>Attach to current case</button></article>
        <EvidenceSearch key={caseId} caseId={caseId} documents={sourceDocuments} api={API} fetchApi={apiFetch}/>
      </>}
</>);
  const tracePanel=(<>      {report && <article className="panel trace-panel"><div className="panelhead"><div><small>AI AND PIPELINE TRANSPARENCY</small><h2>How this decision was produced</h2></div><Activity/></div><div className="trace-summary"><div><small>PROPOSAL ROUTE</small><strong>{report.proposal?.provider_id || report.versions?.proposal_provider || 'deterministic'}</strong><span>{report.proposal?.model_id || report.versions?.proposal_model || 'No hosted model call'}</span></div><div><small>PROVIDER RESULT</small><strong>{report.proposal?.provider_fallback_reason ? 'Skipped or fell back' : report.proposal?.provider_id && report.proposal.provider_id!=='deterministic' ? 'Provider returned' : 'Deterministic path'}</strong><span>{report.proposal?.provider_fallback_reason || (report.proposal?.provider_usage?.total_tokens != null ? `${report.proposal.provider_usage.total_tokens} tokens reported by provider` : 'No provider token usage reported')}</span></div><div><small>INDEPENDENT CHECK</small><strong>{report.audit.verdict}</strong><span>Final gate: {report.decision.replaceAll('_',' ')}</span></div></div><ol className="workflow-trace">{(report.workflow_stage_timings_ms || []).map(stage=><li key={stage.stage}><span>{stage.stage.replaceAll('_',' ')}</span><strong>{stage.duration_ms} ms</strong><small>{stage.status}</small></li>)}</ol><p className="hint">Hosted inference is optional. This panel reports only metadata returned by the configured provider; missing token usage stays unreported.</p></article>}
</>);
  const graphPanel=(<>      {graph && <article className="panel graph-panel"><div className="panelhead"><div><small>EVIDENCE EXPLORER</small><h2>Source graph</h2></div></div><p className="hint">Select a node to inspect its source, policy finding, or audit detail. Drag to pan and use the controls to zoom.</p><div className="graph-tools"><label>Node type or status<select value={graphNodeFilter} onChange={event => setGraphNodeFilter(event.target.value)}><option value="all">All nodes</option>{graphNodeTypes.map(type => <option key={type} value={type}>{type}</option>)}{graphStatuses.map(status => <option key={`status-${status}`} value={`status:${status}`}>Status · {status}</option>)}</select></label><label>Relationship<select value={graphRelationFilter} onChange={event => setGraphRelationFilter(event.target.value)}><option value="all">All relationships</option>{graphRelations.map(relation => <option key={relation} value={relation}>{graphRelationLabel(relation)}</option>)}</select></label></div><div className="graph-legend">{graphNodeTypes.map(type => <span key={type} className={`legend-${type.toLowerCase()}`}>{type}</span>)}<span className="legend-contradiction">Dashed red edge · contradiction</span></div><div className="graph-canvas"><ReactFlow key={`${graphNodeFilter}:${graphRelationFilter}`} nodes={visibleGraphNodes} edges={visibleGraphEdges} fitView fitViewOptions={{padding:0.16,maxZoom:0.9}} onNodeClick={(_, node) => setSelectedEvidence(String(node.data.sourceText ?? node.data.label ?? ''))}><Background gap={22} size={1} color="#dce8e2"/><Controls/></ReactFlow></div>{selectedEvidence && <p className="source-text">{selectedEvidence}</p>}</article>}
</>);
  const timelinePanel=(<>      {timeline.length > 0 && <article className="panel timeline-panel"><div className="panelhead"><div><small>AUDIT TIMELINE</small><h2>Case activity</h2></div></div><ol className="timeline-list">{timeline.map(event => <li key={event.id} className={`timeline-${event.kind}`}><time>{new Date(event.occurred_at).toLocaleString()}</time><strong>{event.label}</strong>{event.details && <span>{event.details}</span>}</li>)}</ol></article>}
</>);
  const ledgerPanel=<article className="panel ledger-panel">
    <div className="panelhead"><div><small>CHAIN INTEGRITY</small><h2>{ledgerIntegrity?`${ledgerIntegrity.checked_events} events checked`:ledgerError?'Ledger unavailable':'Checking ledger'}</h2></div>
      <div className="ledger-actions"><button type="button" className="secondary-button" disabled={ledgerLoading} onClick={()=>void loadLedgerPage(0)}>{ledgerLoading?'Checking…':'Refresh ledger'}</button>
      {ledgerIntegrity&&<span className={`ledger-status ${ledgerIntegrity.valid?'verified':'invalid'}`}>{ledgerIntegrity.valid?'Verified':'Invalid'}</span>}</div>
    </div>
    {ledgerError&&<p className="error-message" role="alert">{ledgerError}</p>}
    {ledgerIntegrity&&!ledgerIntegrity.valid&&<p className="ledger-warning">Ledger verification failed at event {ledgerIntegrity.first_invalid??'unknown'}.</p>}
    {ledgerEvents.length?<div className="ledger-list">{ledgerEvents.map(event=><article key={event.sequence_no}>
      <div className="ledger-event-heading"><strong>#{event.sequence_no} · {event.event_type.replaceAll('_',' ')}</strong><time>{new Date(event.created_at).toLocaleString()}</time></div>
      <details><summary>Record and hash details</summary><dl><dt>Record</dt><dd>{event.entity_id}</dd><dt>Previous hash</dt><dd className="hash">{event.previous_hash}</dd><dt>Event hash</dt><dd className="hash">{event.event_hash}</dd></dl></details>
    </article>)}</div>:ledgerLoading?<p role="status">Loading audit records…</p>:ledgerIntegrity&&!ledgerError?<div className="empty-state"><h3>No audit records yet</h3><p>Create a case to start the event history.</p></div>:null}
    {ledgerEvents.length<ledgerTotal&&<button className="load-older" type="button" disabled={ledgerLoading} onClick={()=>void loadLedgerPage(ledgerEvents.length,true)}>{ledgerLoading?'Loading…':'Load older events'}</button>}
  </article>;
  const duplicatePanel=(<>      {duplicateWarnings.length>0 && <article className="panel review-tools duplicate-warning" role="alert"><h2>These documents may already be in your workspace</h2><p>Exact file matches are repeated evidence, not proof of fraud. Open the saved case or explain why another copy is needed.</p>
        {duplicateWarnings.map((warning,index)=><section key={`${warning.filename}-${index}`}><strong>{warning.filename}</strong>{warning.local && <p>The same bytes are also selected earlier in this batch.</p>}{warning.matches.map(match=><p key={match.document_id}>{match.case_title} · {match.filename} <button type="button" disabled={busy} onClick={()=>void openDuplicate(match)}>Open existing case</button></p>)}</section>)}
        <label>Reason for uploading another copy<textarea maxLength={1000} value={duplicateReason} onChange={event=>setDuplicateReason(event.target.value)}/></label><button disabled={busy||!duplicateReason.trim()} onClick={()=>void (duplicateTarget==='new'?create(true):attachCaseEvidence(true))}>Continue with reason</button><button className="secondary-button" disabled={busy} onClick={()=>{setDuplicateWarnings([]);setDuplicateReason('');}}>Cancel duplicate upload</button>
      </article>}
</>);
  const analyticsPanel=metrics?(<>        <div className="dashboard-insights">
          <article className="panel"><small>DECISION OUTCOMES</small><h2>Workspace results</h2>{Object.entries(metrics.decision_counts).map(([name,count]) => <div className="metric-row" key={name}><span>{name.replaceAll('_',' ')}</span><strong>{count}</strong><i className={name} style={{width:`${metrics.total_decisions ? Math.max(Number(count) ? 3 : 0, Number(count) / metrics.total_decisions * 100) : 0}%`}}/></div>)}</article>
          <article className="panel"><small>TRUST DISTRIBUTION</small><h2>Decision scores</h2>{Object.entries(metrics.trust_score_distribution).map(([name,count]) => <div className="metric-row" key={name}><span>{name.replaceAll('_',' ')}</span><strong>{count}</strong><i style={{width:`${metrics.total_decisions ? Math.max(Number(count) ? 3 : 0, Number(count) / metrics.total_decisions * 100) : 0}%`}}/></div>)}</article>
          <article className="panel"><small>CONTROL SIGNALS</small><h2>Review quality</h2><div className="signal-number">{metrics.policy_violations}</div><span>Configured policy violations</span><div className="signal-number">{metrics.feedback.accuracy_percent === null ? '—' : `${metrics.feedback.accuracy_percent}%`}</div><span>Verified outcome match · {metrics.feedback.verified_outcomes} outcomes</span></article>
        </div>
          <article className="panel calibration-panel"><small>CONFIDENCE DIAGNOSTIC</small><h2>Score vs verified outcomes</h2><p className="hint">{metrics.confidence_diagnostics.sample_count} verified outcomes · {metrics.confidence_diagnostics.interpretation}</p><div className="calibration-bins">{metrics.confidence_diagnostics.bins.map(bin => <div className="calibration-bin" key={bin.range}><span>{bin.range}</span><strong>{bin.observed_accuracy === null ? '—' : `${Math.round(bin.observed_accuracy * 100)}%`}</strong><small>observed · n={bin.count}</small><i style={{width:`${bin.observed_accuracy === null ? 0 : Math.max(3,bin.observed_accuracy*100)}%`}}/></div>)}</div>{metrics.confidence_diagnostics.status === 'measured' ? <p className="calibration-score">Brier {metrics.confidence_diagnostics.brier_score} · ECE {metrics.confidence_diagnostics.expected_calibration_error}</p> : <p className="hint">Need {Math.max(0,metrics.confidence_diagnostics.minimum_sample_count-metrics.confidence_diagnostics.sample_count)} more recorded outcomes to show summary diagnostics. This threshold does not validate calibration.</p>}</article>
</>):null;
  if (!session) return <main className="auth-shell"><form className="auth-card" onSubmit={signIn}>
    <div className="brand"><ShieldCheck/><span>TrustChain<span className="light"> AI</span></span></div>
    <h1>Workspace sign in</h1><p>Sign in with your assigned TrustChain account.</p>
    <label>Username<input autoComplete="username" value={username} onChange={event => setUsername(event.target.value)} required /></label>
    <label>Password<input type="password" autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} required /></label>
    <button type="submit">Sign in</button>{loginError && <p role="alert" className="login-error">{loginError}</p>}
    <small>Ask your workspace administrator for an assigned role account. Local demo credentials are in the README.</small>
  </form></main>;
  const navigate=(view:WorkspaceView)=>{if(busy)return;setActiveView(view);setNotice('');window.scrollTo({top:0,behavior:'smooth'});};
  const newCase=()=>{if(busy)return;setActiveView('intake');setNotice('');window.scrollTo({top:0,behavior:'smooth'});};
  const caseTabs:{id:CaseTab;label:string}[]=[{id:'summary',label:'Summary'},...(currentUser?.role!=='submitter'?[{id:'review' as CaseTab,label:'Source review'}]:[]),{id:'evidence',label:'Evidence'},{id:'history',label:'Decision history'},...(currentUser?.role!=='submitter'?[{id:'outcomes' as CaseTab,label:'Outcomes & replay'}]:[]),{id:'audit',label:'Audit & graph'}];
  return <main className="app-shell">
    <a className="skip-link" href="#main-content">Skip to content</a>
    <WorkspaceNav view={activeView} user={currentUser} hasCase={Boolean(caseId)} caseDecision={report?.decision_id} caseTab={caseTab} busy={busy||Boolean(reviewQueueSaving)} onNavigate={navigate} onNew={newCase} onSignOut={signOut}/>
    <section className="content" id="main-content" tabIndex={-1}>
      <header className="page-heading"><div><div className="eyebrow">WORKSPACE{activeView==='case'&&caseId?` / CASE ${caseId.slice(0,8)}`:''}</div><h1>{activeView==='case'?(caseTitle||'Case review'):workspaceCopy[activeView].title}</h1><p>{workspaceCopy[activeView].description}</p></div>
        <div className="page-actions">{activeView==='case'&&report?<><span className={`decision ${report.decision}`}>{report.decision.replaceAll('_',' ')}</span><span className="case-score">{report.trust_score} <small>/ 100</small></span><details className="export-menu" ref={exportMenu}><summary>Export</summary><div><button type="button" onClick={()=>{exportMenu.current?.removeAttribute('open');void downloadReport();}}>JSON trace</button><button type="button" onClick={()=>{exportMenu.current?.removeAttribute('open');void downloadPassport();}}>Decision passport</button></div></details></>:<>{['overview','insights'].includes(activeView)&&<button type="button" className="secondary-button" disabled={metricsLoading} onClick={()=>void refreshStatus()}>{metricsLoading?'Refreshing…':activeView==='insights'?'Refresh insights':'Refresh overview'}</button>}<span className={`system-status ${healthy?'ready':'unavailable'}`}><i/>{healthy?'System ready':'Connecting / unavailable'}</span></>}</div>
      </header>
      {notice&&<div className={`workspace-notice ${noticeKind}`} role={noticeKind==='error'?'alert':'status'}><span>{notice}</span><button type="button" aria-label="Dismiss message" onClick={()=>setNotice('')}>×</button></div>}
      {busy&&<p className="progress-status" role="status"><span className="progress-spinner"/>{progressStage||'Saving changes…'}</p>}
      {(activeView==='intake'||activeView==='case')&&duplicatePanel}
      {activeView==='overview'&&<>
        <section className="overview-intro"><div><h2>Keep every review moving.</h2><p>Start with the documents. We’ll help you find the exceptions and keep the evidence behind every decision.</p></div><div><button type="button" onClick={newCase}><FilePlus2 size={17}/>Start a new case</button><button type="button" className="secondary-button" onClick={()=>navigate(currentUser?.role==='submitter'?'history':'queue')}>{currentUser?.role==='submitter'?'Browse your cases':'Open review queue'}</button></div></section>
        {metricsError&&<p role="alert" className="error-message">{metricsError} <button type="button" className="link-button" onClick={()=>void refreshStatus()}>Retry</button></p>}
        <div className="metrics"><article><small>DECISIONS RECORDED</small><strong>{metricsLoading&&!metrics?'…':metrics?.total_decisions??'—'}</strong><span>Saved decision snapshots</span></article><article><small>OUTCOMES RECORDED</small><strong>{metrics?.feedback.verified_outcomes??'—'}</strong><span>Reviewer-supplied outcomes</span></article><article><small>AUDIT INTEGRITY</small><strong className="integrity-value">{metrics?(metrics.ledger.valid?'Verified':'Needs attention'):'—'}</strong><span>{metrics?`${metrics.ledger.checked_events} events checked`:'Waiting for workspace data'}</span></article></div>
        <article className="panel recent-decisions"><div className="panelhead"><div><h2>Recent decisions</h2><p className="hint">Pick up a case or inspect an earlier result.</p></div><button type="button" className="secondary-button" onClick={()=>navigate('history')}>View all cases</button></div>
          {metrics?.recent_decisions.length?<div className="table-scroll"><table className="workspace-table" role="table"><thead><tr><th>Case</th><th>Decision</th><th>Score</th><th>Recorded</th></tr></thead><tbody>{metrics.recent_decisions.slice(0,5).map(item=><tr key={item.decision_id}><td><button className="table-link" disabled={busy} onClick={()=>void openDecision(item)}>{item.case_title}</button></td><td data-label="Decision"><span className={`decision ${item.decision}`}>{item.decision.replaceAll('_',' ')}</span></td><td data-label="Score">{item.trust_score} / 100</td><td data-label="Recorded">{new Date(item.created_at).toLocaleString()}</td></tr>)}</tbody></table></div>:<div className="empty-state"><ClipboardList/><h3>{metricsLoading?'Loading workspace…':'Your first case starts here'}</h3><p>Upload an invoice to create a review with source-linked facts and a saved audit trail.</p><button type="button" onClick={newCase}>Create a case</button></div>}
        </article>
      </>}
      {activeView==='history'&&<article className="panel case-history-panel"><div className="panelhead"><div><h2>All cases <span className="count-badge">{caseHistoryTotal}</span></h2></div><button type="button" className="secondary-button" disabled={caseHistoryLoading} onClick={()=>void loadCaseHistory(caseHistoryOffset)}>Refresh cases</button></div>
        <div className="filter-bar"><label>Search cases<input type="search" maxLength={200} value={caseSearch} onChange={event=>setCaseSearch(event.target.value)} placeholder="Search by case name"/></label><label className={`review-status-filter ${caseStatus!=='ALL'?'is-filtered':''}`}>Review status<select aria-label="Filter cases by review status" value={caseStatus} onChange={event=>setCaseStatus(event.target.value)}><option value="ALL">All statuses</option><option value="OPEN">Open cases</option><option value="IN_REVIEW">In review</option><option value="RESOLVED">Resolved cases</option></select></label>{(caseSearch||caseStatus!=='ALL')&&<button className="link-button" onClick={()=>{setCaseSearch('');setCaseStatus('ALL');}}>Clear filters</button>}</div>
        {caseHistoryError&&<p className="error-message" role="alert">{caseHistoryError} <button className="link-button" onClick={()=>void loadCaseHistory(0)}>Try again</button></p>}
        {caseHistoryLoading&&<p role="status" className="hint">Loading cases…</p>}
        {caseHistory.length?<div className="table-scroll" aria-busy={caseHistoryLoading}><table className="workspace-table" role="table"><thead><tr><th>Case</th><th>Review status</th><th>Latest decision</th><th>Created</th><th><span className="sr-only">Action</span></th></tr></thead><tbody>{caseHistory.map(item=><tr key={item.case_id}><td><strong>{item.case_title}</strong><small className="record-id">{item.case_id.slice(0,8)}</small></td><td data-label="Review status"><span className="review-status-badge">{item.review_status.replaceAll('_',' ')}</span></td><td data-label="Latest decision">{item.latest_decision?<span className={`decision ${item.latest_decision.decision}`}>{item.latest_decision.decision.replaceAll('_',' ')}</span>:<span className="muted">Not analyzed</span>}</td><td data-label="Created">{new Date(item.created_at).toLocaleDateString()}</td><td>{item.latest_decision?<button className="secondary-button" disabled={busy||caseHistoryLoading} onClick={()=>void openDecision({...item.latest_decision!,case_id:item.case_id,case_title:item.case_title})}>Open case</button>:<button className="secondary-button" disabled={busy||caseHistoryLoading} onClick={()=>void analyzeHistoryCase(item)}>Analyze case</button>}</td></tr>)}</tbody></table></div>:!caseHistoryLoading&&!caseHistoryError&&<div className="empty-state"><ClipboardList/><h3>{caseSearch||caseStatus!=='ALL'?'No cases match these filters':'No cases yet'}</h3><p>{caseSearch||caseStatus!=='ALL'?'Try a different name or clear the status filter.':'Create a case to begin reviewing evidence.'}</p></div>}
        <div className="history-pagination"><span>{caseHistoryTotal?`${caseHistoryOffset+1}–${Math.min(caseHistoryOffset+25,caseHistoryTotal)} of ${caseHistoryTotal}`:'0 cases'}</span><button type="button" className="secondary-button" disabled={caseHistoryLoading||caseHistoryOffset===0} onClick={()=>void loadCaseHistory(Math.max(0,caseHistoryOffset-25))}>Previous</button><button type="button" className="secondary-button" disabled={caseHistoryLoading||caseHistoryOffset+25>=caseHistoryTotal} onClick={()=>void loadCaseHistory(caseHistoryOffset+25)}>Next</button></div>
      </article>}
      {activeView==='queue'&&queuePanel}
      {activeView==='intake'&&<div className="intake-layout">{intakePanel}<aside className="intake-guide"><h2>A simple review flow</h2><ol><li><strong>Add your evidence</strong><p>Upload English invoices and optional payment records.</p></li><li><strong>Check the extracted facts</strong><p>Confirm values against the original source. Correct anything that is missing or inaccurate.</p></li><li><strong>Save an explained decision</strong><p>Inspect the policy findings and preserve a traceable result.</p></li></ol><p className="hint">PDF, PNG, JPEG, TXT, CSV, and JSON are supported. Scanned pages may need manual review.</p>{intakeRef.current&&!report&&<p className="hint">Your case draft is saved. Submit this form again to resume the remaining uploads and analysis.</p>}</aside></div>}
      {activeView==='case'&&<>
        {!caseId?<div className="empty-state"><h2>{busy?'Opening case…':'Choose a case to begin'}</h2><p>Open a saved case from Cases or create a new review.</p><button onClick={()=>navigate('history')}>Browse cases</button></div>:<>
          {verificationChanged&&<div className="stale-banner" role="status"><span><strong>Evidence changed since this decision.</strong> Save a new analysis to apply your latest changes.</span><button disabled={busy} onClick={()=>void reanalyzeReviewedCase()}>Analyze updated evidence</button></div>}
          <nav className="case-tabs" aria-label="Case sections">{caseTabs.map(item=><button key={item.id} type="button" aria-current={caseTab===item.id?'page':undefined} className={caseTab===item.id?'selected':''} onClick={()=>setCaseTab(item.id)}>{item.label}</button>)}</nav>
          {caseTab==='summary'&&<div className="case-summary-grid">{resultPanel}{report&&<ReviewChecklist report={report} claims={claims} stale={verificationChanged} busy={busy} canReview={currentUser?.role!=='submitter'} onTask={goToReviewTask}/>}</div>}
          {caseTab==='review'&&reviewPanel}
          {caseTab==='evidence'&&evidencePanel}
          {caseTab==='history'&&<>{report&&<DecisionComparison key={report.decision_id} report={report} api={API} fetchApi={apiFetch}/>}<details className="panel timeline-disclosure"><summary>Case activity timeline</summary>{timelinePanel}</details></>}
          {caseTab==='outcomes'&&<>{verificationChanged?<div className="empty-state"><h2>Save the updated evidence first</h2><p>Outcomes and replay apply to a saved decision. Create a new analysis to continue.</p></div>:outcomePanel}</>}
          {caseTab==='audit'&&<>{graphPanel}<details className="panel"><summary>Processing stages and provider details</summary>{tracePanel}</details>{timelinePanel}</>}
        </>}
      </>}
      {activeView==='sources'&&<div className="sources-layout"><article className="panel"><div className="panelhead"><h2>Registered issuers <span className="count-badge">{sources.length}</span></h2><button type="button" className="secondary-button" disabled={sourcesLoading} onClick={()=>void loadSources()}>Refresh reliability</button></div><label>Find an issuer<input type="search" value={sourceSearch} onChange={event=>setSourceSearch(event.target.value)} placeholder="Name or reference"/></label><p className="hint">Estimates combine a Bayesian prior with recorded outcomes. They are not a guarantee of source accuracy.</p>
        {matchingSources.map(source=>{const detail=sourceReliability[source.id];return <details className="issuer-record" key={source.id}><summary><span><strong>{source.display_name}</strong><small>{source.reference}</small></span><span>{detail?`${Math.round(detail.reliability*100)}% estimate`:sourcesLoading?'Loading…':'Unavailable'}</span></summary><p>{detail?.observed_outcomes??0} observed outcomes · initial prior: 9 successes / 1 failure weight.</p>{detail?<><p>{detail.last_update_reason}</p>{detail.history.length?<ul>{detail.history.map((event,index)=><li key={index}>{new Date(event.occurred_at).toLocaleDateString()} · Reliability {event.direction==='increase'?'increased':'decreased'} · decision {event.decision_id.slice(0,8)}</li>)}</ul>:<p className="hint">No observed update history yet.</p>}</>:<p className="hint">Reliability is unavailable. Use Refresh reliability to retry.</p>}</details>;})}
        {sources.length>0&&!matchingSources.length&&<div className="empty-state"><h3>No matching issuers</h3><p>Try another name or reference.</p><button type="button" className="secondary-button" onClick={()=>setSourceSearch('')}>Clear search</button></div>}
        {sourcesLoading&&!sources.length&&<p role="status">Loading registered issuers…</p>}
        {!sources.length&&!sourcesLoading&&<div className="empty-state"><h3>No registered issuers</h3><p>{currentUser?.role==='admin'?'Register an issuer to track its evidence across cases.':'An administrator can register the sources used by your organization.'}</p></div>}
      </article>{currentUser?.role==='admin'&&<article className="panel issuer-form"><h2>Register an issuer</h2><p className="hint">Use a stable reference that your organization has verified.</p><form onSubmit={event=>{event.preventDefault();void registerSource();}}><label>Source reference<input required maxLength={160} value={sourceReference} onChange={event=>setSourceReference(event.target.value)} placeholder="supplier-account-104"/></label><label>Display name<input required maxLength={160} value={sourceName} onChange={event=>setSourceName(event.target.value)} placeholder="Acme Services"/></label><button disabled={busy||!sourceReference.trim()||!sourceName.trim()}>Register issuer</button></form></article>}</div>}
      {activeView==='insights'&&<>{metricsError&&<p className="error-message" role="alert">{metricsError} <button className="link-button" onClick={()=>void refreshStatus()}>Retry</button></p>}{metrics?analyticsPanel:<div className="empty-state"><h2>{metricsLoading?'Loading insights…':'Insights are unavailable'}</h2><button onClick={()=>void refreshStatus()}>Refresh insights</button></div>}</>}
      {activeView==='ledger'&&ledgerPanel}
      <footer><span>TrustChain AI</span><span>Evidence-led reviews · {currentUser?.role||'Workspace'} access</span></footer>
    </section>
  </main>;
}

const root=createRoot(document.getElementById('root')!);
root.render(<App/>);
if(import.meta.hot)import.meta.hot.dispose(()=>root.unmount());
