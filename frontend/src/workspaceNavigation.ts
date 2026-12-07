export type WorkspaceView='overview'|'history'|'queue'|'intake'|'case'|'sources'|'insights'|'ledger';
export type CaseTab='summary'|'review'|'evidence'|'history'|'outcomes'|'audit';
const views:WorkspaceView[]=['overview','history','queue','intake','case','sources','insights','ledger'];
const tabs:CaseTab[]=['summary','review','evidence','history','outcomes','audit'];
export function readWorkspaceLocation(search:string){
  const params=new URLSearchParams(search);
  const requested=params.get('view') as WorkspaceView;
  const tab=params.get('tab') as CaseTab;
  const decision=params.get('decision')||'';
  const validDecision=/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i.test(decision)?decision:'';
  const view:WorkspaceView=views.includes(requested)?requested:'overview';
  return {view:view==='case'&&!validDecision?'history' as WorkspaceView:view,tab:tabs.includes(tab)?tab:'summary' as CaseTab,decision:view==='case'?validDecision:''};
}
export function workspaceUrl(view:WorkspaceView,decision='',tab:CaseTab='summary'){
  const params=new URLSearchParams({view});
  if(view==='case'&&decision){params.set('decision',decision);params.set('tab',tab);}
  return `?${params}`;
}
export const workspaceCopy:Record<WorkspaceView,{title:string;description:string}>={
  overview:{title:'Workspace overview',description:'A clear view of your decisions and the work that needs attention.'},
  history:{title:'Cases',description:'Find an expense review and continue where you left off.'},
  queue:{title:'Review queue',description:'Resolve exceptions in priority order, with the evidence close at hand.'},
  intake:{title:'New case',description:'Add the expense documents. We’ll extract the facts and show what needs review.'},
  case:{title:'Case workspace',description:'Review the evidence, resolve exceptions, and record a traceable decision.'},
  sources:{title:'Issuers',description:'Manage registered sources and inspect their observed track records.'},
  insights:{title:'Quality insights',description:'Understand recorded decisions and outcomes, with their measurement limits visible.'},
  ledger:{title:'Audit ledger',description:'Inspect recorded events and verify the integrity of the event chain.'},
};
