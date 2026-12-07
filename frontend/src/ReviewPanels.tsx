import React from 'react';
import {compareReports, reviewTasks, type ReviewClaim, type ReviewReport, type ReviewTask} from './reviewTools';

type FetchApi = (url: string, init?: RequestInit) => Promise<Response>;
async function readJson(response: Response) {
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'The request could not be completed.');
  return data;
}

export function ReviewChecklist({report,claims,stale,busy,canReview,onTask}: {
  report:ReviewReport;claims:ReviewClaim[];stale:boolean;busy:boolean;canReview:boolean;onTask:(task:ReviewTask)=>void;
}) {
  const tasks=reviewTasks(report,claims,stale);
  return <article className="panel review-tools"><small>REVIEW ACTIONS</small><h2>What needs attention</h2>
    <p className="hint">{tasks.length ? `${tasks.length} action${tasks.length===1?'':'s'} to inspect. The decision gate still evaluates all evidence and policies.` : 'No outstanding review actions were found. The saved decision remains the result of its recorded checks.'}</p>
    {stale && <p role="status">Evidence changed after this snapshot. Saved policy and conflict findings remain visible until reanalysis.</p>}
    <ol className="action-checklist">{tasks.map(task=><li key={task.id}><div><strong>{task.label}</strong><p>{task.detail}</p></div>
      <button type="button" disabled={busy} onClick={()=>onTask(task)}>{task.id==='reanalyze' && canReview ? 'Create new decision' : canReview ? 'Inspect and resolve' : 'Inspect evidence'}</button></li>)}</ol>
  </article>;
}

type Summary={decision_id:string;decision:string;created_at:string};
export function DecisionComparison({report,api,fetchApi}:{report:ReviewReport;api:string;fetchApi:FetchApi}) {
  const [options,setOptions]=React.useState<Summary[]>([]);
  const [total,setTotal]=React.useState(0);
  const [selected,setSelected]=React.useState('');
  const [other,setOther]=React.useState<ReviewReport|null>(null);
  const [loading,setLoading]=React.useState(false);
  const [error,setError]=React.useState('');
  const [showAll,setShowAll]=React.useState(false);
  const [reload,setReload]=React.useState(0);
  React.useEffect(()=>{
    const controller=new AbortController();
    setOptions([]);setSelected('');setOther(null);setError('');setLoading(true);
    void fetchApi(`${api}/decisions?case_id=${encodeURIComponent(report.case_id || '')}&limit=25`,{signal:controller.signal})
      .then(readJson).then(data=>{
        if(controller.signal.aborted)return;
        setOptions(data.items);setTotal(data.total);
        const index=data.items.findIndex((item:Summary)=>item.decision_id===report.decision_id);
        if(index>=0 && data.items[index+1])setSelected(data.items[index+1].decision_id);
      }).catch(error=>{if(!controller.signal.aborted)setError(error.message);})
      .finally(()=>{if(!controller.signal.aborted)setLoading(false);});
    return()=>controller.abort();
  },[report.case_id,report.decision_id,api,fetchApi,reload]);
  React.useEffect(()=>{
    if(!selected){setOther(null);return;}
    const controller=new AbortController();setOther(null);setError('');
    void fetchApi(`${api}/decisions/${encodeURIComponent(selected)}`,{signal:controller.signal}).then(readJson)
      .then(data=>{if(!controller.signal.aborted){if(data.case_id!==report.case_id)throw new Error('This decision belongs to another case.');setOther(data);}})
      .catch(error=>{if(!controller.signal.aborted)setError(error.message);});
    return()=>controller.abort();
  },[selected,report.case_id,api,fetchApi]);
  async function loadOlder(){
    setLoading(true);setError('');
    try{
      const data=await readJson(await fetchApi(`${api}/decisions?case_id=${encodeURIComponent(report.case_id || '')}&limit=25&offset=${options.length}`));
      setOptions(items=>[...items,...data.items]);setTotal(data.total);
    }catch(error){setError(error instanceof Error?error.message:'Could not load older decisions.');}
    finally{setLoading(false);}
  }
  const rows=other?compareReports(other,report):[];
  return <article className="panel review-tools"><small>SAVED DECISIONS</small><h2>What changed between decisions?</h2>
    <p className="hint">Compare saved reports and their immutable inputs. Left is the selected decision; right is the displayed decision. No evidence or decision is modified.</p>
    <label>Compare against<select value={selected} onChange={event=>setSelected(event.target.value)} disabled={loading}><option value="">Choose a saved decision</option>
      {options.filter(item=>item.decision_id!==report.decision_id).map(item=><option key={item.decision_id} value={item.decision_id}>{new Date(item.created_at).toLocaleString()} · {item.decision} · {item.decision_id.slice(0,8)}</option>)}</select></label>
    {loading && <p role="status">Loading saved decisions…</p>}{error && <p role="alert">{error} <button type="button" disabled={loading} onClick={()=>setReload(value=>value+1)}>Retry loading decisions</button></p>}
    {!loading && total<2 && !error && <p className="muted">Record a second operational decision for this case to compare it with the first.</p>}
    {options.length<total && <button type="button" disabled={loading} onClick={()=>void loadOlder()}>Load older decisions</button>}
    {selected && !other && !error && <p role="status">Loading the selected snapshot…</p>}
    {other && <>
      {(!other.input_snapshot?.payload?.case?.claims || !report.input_snapshot?.payload?.case?.claims) && <p role="status">One report predates saved claim snapshots. Only its recorded report fields can be compared; current claims are not substituted.</p>}
      <label className="inline-control"><input type="checkbox" checked={showAll} onChange={event=>setShowAll(event.target.checked)}/>Show unchanged fields</label>
      <p>{rows.filter(row=>row.changed).length} changed fields. Displayed decision: {report.decision_id.slice(0,8)}.</p>
      <div className="comparison-scroll"><table><thead><tr><th>Recorded field</th><th>Selected · {other.decision_id.slice(0,8)}</th><th>Displayed · {report.decision_id.slice(0,8)}</th></tr></thead>
        <tbody>{rows.filter(row=>showAll||row.changed).map(row=><tr key={row.label} className={row.changed?'changed-row':''}><th scope="row">{row.label}</th><td>{row.before}</td><td>{row.after}</td></tr>)}</tbody></table></div>
      {!rows.some(row=>row.changed) && <p>No differences in the compared fields.</p>}
    </>}
  </article>;
}

type Hit={id:string;document_id:string;page_number:number;text:string};
export function EvidenceSearch({caseId,documents,api,fetchApi}:{caseId:string;documents:{id:string;filename:string;mime_type?:string}[];api:string;fetchApi:FetchApi}) {
  const [query,setQuery]=React.useState('');
  const [hits,setHits]=React.useState<Hit[]>([]);
  const [searched,setSearched]=React.useState('');
  const [loading,setLoading]=React.useState(false);
  const [error,setError]=React.useState('');
  const [selected,setSelected]=React.useState<Hit|null>(null);
  const [preview,setPreview]=React.useState<{url?:string;text?:string}>({});
  const [previewError,setPreviewError]=React.useState('');
  const searchController=React.useRef<AbortController|null>(null);
  React.useEffect(()=>()=>searchController.current?.abort(),[]);
  async function search(event:React.FormEvent){
    event.preventDefault();if(!query.trim())return;
    searchController.current?.abort();const controller=new AbortController();searchController.current=controller;
    setLoading(true);setError('');setHits([]);setSearched('');setSelected(null);
    try{
      const data=await readJson(await fetchApi(`${api}/cases/${caseId}/retrieve?mode=lexical&limit=25&q=${encodeURIComponent(query.trim())}`,{signal:controller.signal}));
      if(!controller.signal.aborted){setHits(data.results);setSearched(data.query);}
    }catch(error){if(!controller.signal.aborted)setError(error instanceof Error?error.message:'Search failed.');}
    finally{if(!controller.signal.aborted)setLoading(false);}
  }
  React.useEffect(()=>{
    if(!selected)return;
    const controller=new AbortController();const reader=new FileReader();
    setPreview({});setPreviewError('');
    // The document endpoint renders PDF pages; images and text use original bytes.
    const document=documents.find(item=>item.id===selected.document_id);
    const base=`${api}/cases/${caseId}/documents/${selected.document_id}`;
    const url=document?.mime_type==='application/pdf'?`${base}/pages/${selected.page_number}`:`${base}/original`;
    void fetchApi(url,{signal:controller.signal})
      .then(async response=>{
        if(!response.ok)throw new Error('Original evidence could not be loaded.');
        let blob=await response.blob();
        if(blob.type.includes('pdf')){
          const page=await fetchApi(`${api}/cases/${caseId}/documents/${selected.document_id}/pages/${selected.page_number}`,{signal:controller.signal});
          if(!page.ok)throw new Error('The source page could not be rendered.');blob=await page.blob();
        }
        if(controller.signal.aborted)return;
        if(blob.type.startsWith('image/')){
          reader.onload=()=>{if(!controller.signal.aborted)setPreview({url:String(reader.result)});};
          reader.onerror=()=>{if(!controller.signal.aborted)setPreviewError('The source image could not be displayed.');};
          reader.readAsDataURL(blob);
        }
        else {const text=await blob.text();if(!controller.signal.aborted)setPreview({text});}
      }).catch(error=>{if(!controller.signal.aborted)setPreviewError(error.message);});
    return()=>{controller.abort();if(reader.readyState===FileReader.LOADING)reader.abort();};
  },[selected,caseId,documents,api,fetchApi]);
  const filename=(id:string)=>documents.find(document=>document.id===id)?.filename || 'Source document';
  return <article className="panel review-tools" id="case-evidence"><small>CASE EVIDENCE</small><h2>Find text in this case</h2>
    <p className="hint">Search extracted text using local keyword search. Unreadable pages and text not extracted from documents cannot appear in results.</p>
    <form className="evidence-search-form" onSubmit={event=>void search(event)}><label>Search evidence<input value={query} onChange={event=>setQuery(event.target.value)} maxLength={500} placeholder="Supplier, invoice number, payment reference…"/></label><button disabled={loading||!query.trim()}>{loading?'Searching…':'Search evidence'}</button></form>
    {error && <p role="alert">{error}</p>}{searched && !hits.length && <p role="status">No extracted text matches “{searched}”. Try fewer words or inspect the original document.</p>}
    <div className="evidence-search-grid"><div>{hits.map(hit=><section className="search-hit" key={hit.id}><strong>{filename(hit.document_id)} · page {hit.page_number}</strong><blockquote>{hit.text}</blockquote><button type="button" onClick={()=>setSelected(hit)}>Open original · page {hit.page_number}</button></section>)}</div>
      {selected && <aside className="search-preview"><h3>{filename(selected.document_id)} · page {selected.page_number}</h3>{previewError?<p role="alert">{previewError}</p>:preview.url?<img src={preview.url} alt={`${filename(selected.document_id)}, page ${selected.page_number}`}/>:preview.text!==undefined?<pre>{preview.text}</pre>:<p role="status">Loading original evidence…</p>}</aside>}</div>
  </article>;
}
