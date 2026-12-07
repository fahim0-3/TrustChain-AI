import React from 'react';
import {ShieldCheck,ChevronDown,Plus,UserRound} from 'lucide-react';
import {workspaceUrl,type WorkspaceView,type CaseTab} from './workspaceNavigation';

export function WorkspaceNav({view,user,caseDecision,caseTab,hasCase,busy,onNavigate,onNew,onSignOut}:{
  view:WorkspaceView;user:{username:string;role:string}|null;caseDecision?:string;caseTab:CaseTab;hasCase:boolean;busy:boolean;
  onNavigate:(view:WorkspaceView)=>void;onNew:()=>void;onSignOut:()=>void;
}){
  const root=React.useRef<HTMLElement>(null);
  function closeMenus(){root.current?.querySelectorAll('details[open]').forEach(item=>item.removeAttribute('open'));}
  function openMenu(event:React.SyntheticEvent<HTMLDetailsElement>){
    if(event.currentTarget.open)root.current?.querySelectorAll('details[open]').forEach(item=>{if(item!==event.currentTarget)item.removeAttribute('open');});
  }
  React.useEffect(()=>{
    const outside=(event:PointerEvent)=>{if(!(event.target instanceof Element)||!event.target.closest('.nav-dropdown'))closeMenus();};
    const escape=(event:KeyboardEvent)=>{if(event.key==='Escape'){
      const open=root.current?.querySelector<HTMLDetailsElement>('details[open]');
      open?.querySelector<HTMLElement>('summary')?.focus();closeMenus();
    }};
    document.addEventListener('pointerdown',outside);document.addEventListener('keydown',escape);
    return()=>{document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',escape);};
  },[]);
  const link=(target:WorkspaceView,label:string)=><a href={workspaceUrl(target,caseDecision,caseTab)} aria-current={view===target?'page':undefined} aria-disabled={busy||undefined}
    onClick={event=>{if(busy){event.preventDefault();return;}if(event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;event.preventDefault();closeMenus();onNavigate(target);}}>{label}</a>;
  return <header className="app-header" ref={root}>
    <div className="topbar">
      <a className="brand" href="?view=overview" aria-disabled={busy||undefined} onClick={event=>{if(busy){event.preventDefault();return;}if(event.metaKey||event.ctrlKey)return;event.preventDefault();onNavigate('overview');}}><ShieldCheck aria-hidden="true"/><span>TrustChain<span className="brand-ai"> AI</span></span></a>
      <nav className="primary-nav" aria-label="Main navigation">
        {link('overview','Overview')}{link('history','Cases')}{user?.role!=='submitter'&&link('queue','Review queue')}
        <details className="nav-dropdown" onToggle={openMenu}><summary className={['sources','insights','ledger'].includes(view)?'selected':''}>Workspace <ChevronDown aria-hidden="true" size={15}/></summary><div className="dropdown-panel">
          {hasCase&&link('case','Current case')}
          {link('sources','Issuers')}{link('insights','Quality insights')}{user?.role==='admin'&&link('ledger','Audit ledger')}
        </div></details>
      </nav>
      <div className="topbar-actions"><button type="button" className="primary-button" disabled={busy} onClick={()=>{closeMenus();onNew();}}><Plus size={16} aria-hidden="true"/>New case</button>
        <details className="nav-dropdown account-menu" onToggle={openMenu}><summary aria-label="Account menu"><UserRound size={17} aria-hidden="true"/><ChevronDown size={13} aria-hidden="true"/></summary><div className="dropdown-panel"><strong>{user?.username||'Workspace account'}</strong><small>{user?.role||'Loading account'}</small><button type="button" disabled={busy} onClick={()=>{closeMenus();onSignOut();}}>Sign out</button></div></details>
      </div>
    </div>
  </header>;
}
