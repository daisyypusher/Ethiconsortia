const $=id=>document.getElementById(id);let me=null,applications=[],selected=null,accounts=[],applicationOpenRequest=0,selectedApplicationExpanded=true;
async function api(path,options={}){const r=await fetch("/api/manager"+path,{credentials:"same-origin",headers:{"content-type":"application/json",...(options.headers||{})},...options});if(r.status===401){location.replace("/manager-login.html");throw Error("Sign in required.")}const d=r.status===204?null:await r.json().catch(()=>({}));if(!r.ok)throw Error(d?.detail||"Request failed.");return d}
function view(name){if(name==="deleted-applications"&&me?.manager_role!=="leader")return;document.querySelectorAll(".view").forEach(v=>v.hidden=v.id!==name+"-view");document.querySelectorAll(".nav-item").forEach(b=>b.classList.toggle("active",b.dataset.view===name));if(name==="applications")loadApplications();if(name==="deleted-applications"&&me.manager_role==="leader")loadDeletedApplications();if(name==="database-requests")loadDatabaseRequests();if(name==="audit")loadAudit();if(name==="accounts"&&me.manager_role==="leader")loadAccounts()}
function esc(v){return String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))}
function statusLabel(v){return String(v??"").replaceAll("_"," ").replace(/\b\w/g,c=>c.toUpperCase())}
function statusIcon(v){return ({pending:"◷",reviewing:"◌",approved:"✓",declined:"×",all:"≡"})[v]||"•"}
function statusPillContent(v,label){return '<span class="status-pill-icon" aria-hidden="true">'+statusIcon(v)+'</span><span>'+esc(label)+'</span>'}
function status(v){return '<span class="status-pill '+esc(v)+'">'+statusPillContent(v,statusLabel(v))+'</span>'}
function closeApplication(message="Select an application to review its details."){
  applicationOpenRequest++;
  selected=null;
  selectedApplicationExpanded=true;
  const detail=$("application-detail");
  detail.innerHTML='<p class="muted">'+esc(message)+'</p>';
  $("application-list")?.querySelectorAll("[data-id]").forEach(button=>button.classList.remove("selected"));
}
function updateApplicationHeading(){
  const value=$("application-filter").value;
  const labels={ "":"All statuses",pending:"Pending",reviewing:"Reviewing",approved:"Approved",declined:"Declined" };
  const label=labels[value]||"All statuses";
  $("application-list-heading").innerHTML='<h2>'+esc(value?label+" applications":"All applications")+'</h2>';
}
function enhanceApplicationFilter(){
  const select=$("application-filter"),root=$("application-filter-picker");
  if(!select||!root||select.dataset.enhanced==="true")return;
  select.dataset.enhanced="true";
  select.classList.add("manager-native-select");
  select.tabIndex=-1;
  select.setAttribute("aria-hidden","true");
  const trigger=document.createElement("button");
  trigger.type="button";trigger.id="application-filter-trigger";
  trigger.className="manager-picker-trigger";
  trigger.setAttribute("aria-haspopup","listbox");
  trigger.setAttribute("aria-expanded","false");
  const value=document.createElement("span");
  value.className="status-pill all";
  const chevron=document.createElement("span");
  chevron.className="manager-picker-chevron";chevron.setAttribute("aria-hidden","true");
  trigger.append(value,chevron);
  const menu=document.createElement("div");
  menu.className="manager-picker-menu";menu.hidden=true;
  menu.setAttribute("role","listbox");menu.setAttribute("aria-label","Application status");
  const options=document.createElement("div");options.className="manager-picker-options";
  const buttons=[];
  [...select.options].forEach(option=>{
    const button=document.createElement("button");
    button.type="button";button.className="manager-picker-option";
    button.setAttribute("role","option");button.dataset.value=option.value;
    button.setAttribute("aria-label",option.textContent);
    const pill=document.createElement("span");
    pill.className="status-pill "+(option.value||"all");
    pill.innerHTML=statusPillContent(option.value||"all",option.value?statusLabel(option.value):"All");
    button.append(pill);
    button.addEventListener("click",()=>{
      select.value=option.value;
      select.dispatchEvent(new Event("change",{bubbles:true}));
      sync();closeMenu();trigger.focus();
    });
    buttons.push(button);options.append(button);
  });
  menu.append(options);root.append(trigger,menu);
  function sync(){
    const option=select.selectedOptions[0];
    value.className="status-pill "+(select.value||"all");
    value.innerHTML=statusPillContent(select.value||"all",select.value?statusLabel(select.value):"All");
    trigger.setAttribute("aria-label","Application status: "+(option?.textContent||"All statuses"));
    trigger.classList.toggle("has-value",Boolean(select.value));
    buttons.forEach(button=>button.setAttribute("aria-selected",String(button.dataset.value===select.value)));
    updateApplicationHeading();
  }
  function closeMenu(){menu.hidden=true;trigger.setAttribute("aria-expanded","false")}
  trigger.addEventListener("click",()=>{
    const opening=menu.hidden;menu.hidden=!opening;
    trigger.setAttribute("aria-expanded",String(opening));
    if(opening)buttons.find(button=>button.dataset.value===select.value)?.focus();
  });
  menu.addEventListener("keydown",event=>{
    if(event.key==="Escape"){event.preventDefault();closeMenu();trigger.focus()}
    if(event.key==="ArrowDown"||event.key==="ArrowUp"){
      event.preventDefault();
      const index=buttons.indexOf(document.activeElement);
      buttons[(index+(event.key==="ArrowDown"?1:-1)+buttons.length)%buttons.length]?.focus();
    }
  });
  document.addEventListener("pointerdown",event=>{if(!root.contains(event.target))closeMenu()});
  select.addEventListener("change",sync);
  sync();
}
async function init(){try{
me=await api("/auth/me");
$("identity").textContent=me.full_name+" · "+(me.manager_role==="leader"?"Leader":"Manager");
if(me.manager_role==="leader"){$("accounts-nav").hidden=false;$("deleted-applications-nav").hidden=false;}
const d=await api("/dashboard");
$("stats").innerHTML=[["Pending",d.school_applications.pending],["Reviewing",d.school_applications.reviewing],["Approved",d.school_applications.approved],["Active Managers",d.active_managers]].map(x=>'<div class="stat"><strong>'+x[1]+'</strong><span>'+x[0]+'</span></div>').join("");
$("leadership-copy").textContent=me.manager_role==="leader"?"You are the platform Leader. You can invite Managers, appoint a backup Leader, and transfer leadership.":"You have standard Manager access. You can review school applications and view platform audit history.";
const s=await api("/leadership/recovery");
if(me.manager_role!=="leader" && d.has_backup)$("recovery-actions").hidden=false;
if(s.request){
  $("recovery-actions").hidden=false;
  $("request-recovery").hidden=true;
  const deadline=new Date(s.request.effective_at);
  if(me.manager_role==="leader"){
    $("cancel-recovery").hidden=false;
    $("complete-recovery").hidden=true;
    $("leadership-copy").textContent="Your designated backup requested leadership succession. You can cancel it before "+deadline.toLocaleString()+".";
  }else if(s.request.backup_manager_id===me.manager_id){
    $("complete-recovery").hidden=deadline.getTime()>Date.now();
    $("leadership-copy").textContent=deadline.getTime()>Date.now()
      ?"Leadership recovery is pending until "+deadline.toLocaleString()+". The current Leader can cancel during this period."
      :"The recovery waiting period has ended. You can now complete leadership succession.";
  }
}
}catch(e){$("status")?.replaceChildren(document.createTextNode(e.message))}}
document.querySelectorAll(".nav-item").forEach(b=>b.onclick=()=>view(b.dataset.view));
$("signout").onclick=async()=>{await api("/auth/logout",{method:"POST"}).catch(()=>{});location.replace("/manager-login.html")};
async function loadApplications(){
  const q=$("application-search").value.trim(),s=$("application-filter").value;
  const params=new URLSearchParams();if(s)params.set("status",s);if(q)params.set("q",q);
  const query=params.toString(),data=await api("/schools"+(query?"?"+query:""));
  applications=data.items;
  if(selected!==null&&!applications.some(item=>item.registration_id===selected))closeApplication("The selected application is no longer in this status view.");
  const list=$("application-list");
  list.innerHTML=applications.map(a=>'<button class="record '+(selected===a.registration_id?"selected":"")+'" data-id="'+a.registration_id+'"><span><strong>'+esc(a.school_name)+'</strong><small>'+esc(a.city)+", "+esc(a.country)+'</small></span>'+status(a.status)+'</button>').join("")||'<p class="muted">No applications found.</p>';
  list.querySelectorAll("[data-id]").forEach(button=>button.onclick=()=>openApplication(Number(button.dataset.id)));
  updateApplicationHeading();
}
async function openApplication(id){
  selected=id;
  selectedApplicationExpanded=true;
  const request=++applicationOpenRequest;
  $("application-detail").innerHTML='<p class="muted">Loading application…</p>';
  const a=await api("/schools/"+id);
  if(request!==applicationOpenRequest)return;
  const d=$("application-detail");
  let integrationMarkup="";
  if(a.status==="approved"){
    try{
      const i=await api("/schools/"+id+"/integration");
      const integrationType=i.connection_method==="api"?"REST / JSON API":i.database_engine;
      const connectionTarget=i.connection_method==="api"?i.host:i.host+":"+i.port;
      integrationMarkup=i.configured
        ?'<h3>Identity integration</h3><p class="integration-connection-target">'+esc(i.status)+' · '+esc(integrationType)+' · '+esc(connectionTarget)+'</p><p class="muted">Connection test: '+esc(i.last_test_status)+' · Record mapping: '+(i.mapping_complete?"complete":"incomplete")+'</p>'+(i.status==="pending_review"?'<button class="primary" id="activate-integration">Activate identity verification</button>':'')
        :'<h3>Identity integration</h3><p class="muted">Waiting for the school to configure its connection.</p>';
      if(me?.manager_role==="leader" && a.status==="approved"){
        integrationMarkup+=(i.support_revoked
          ?'<button class="primary" id="reinstate-school">Reinstate school</button>'
          :'<button class="quiet danger" id="revoke-school">Revoke school</button>');
      }
    }catch(e){integrationMarkup='<p class="muted">Integration status is temporarily unavailable.</p>'}
    if(me?.manager_role==="leader" && a.status==="approved" && !integrationMarkup.includes('id="revoke-school"') && !integrationMarkup.includes('id="reinstate-school"')){
      try{
        const state=await api("/schools/"+id+"/integration");
        integrationMarkup+=(state.support_revoked
          ?'<button class="primary" id="reinstate-school">Reinstate school</button>'
          :'<button class="quiet danger" id="revoke-school">Revoke school</button>');
      }catch(e){}
    }
    integrationMarkup+='<button class="quiet" id="resend-integration-link">Resend school setup link</button>';
  }
  if(request!==applicationOpenRequest)return;
  const institutionType=a.school_type_other?a.school_type+" — "+a.school_type_other:a.school_type;
  const detailMarkup='<p class="eyebrow">APPLICATION #'+a.registration_id+'</p><h2>'+esc(a.school_name)+'</h2>'+status(a.status)+'<div class="detail-grid">'+[["School type",institutionType],["Location",[a.city,a.region,a.country].filter(Boolean).join(", ")],["Website",a.website],["Contact",a.contact_name+" · "+a.contact_role],["Email",a.contact_email],["Phone",a.contact_phone],["Database",a.database_type+" "+a.database_version],["Submitted",new Date(a.created_at).toLocaleString()]].map(x=>'<div><small>'+esc(x[0])+'</small><strong>'+esc(x[1]||"—")+'</strong></div>').join("")+'</div><h3>Integration notes</h3><p>'+esc(a.integration_notes||"No notes provided.")+'</p>'+(a.decline_reason?'<h3>Decline reason</h3><p>'+esc(a.decline_reason)+'</p>':'')+integrationMarkup+(me?.manager_role==="leader"?'<div class="actions"><button type="button" class="quiet danger" id="delete-application">Delete application</button></div>':'')+(a.status!=="approved"?'<div class="actions"><button class="quiet" data-status="reviewing">Mark reviewing</button><button class="primary" data-status="approved">Approve</button><button class="quiet danger" data-status="declined">Decline</button></div>':'')+'<p class="status" id="decision-status"></p>';
  d.innerHTML='<div class="application-detail-heading"><div><p class="eyebrow">SELECTED APPLICATION</p><h2>'+esc(a.school_name)+'</h2></div><button type="button" class="detail-collapse-toggle" id="application-collapse-toggle" aria-expanded="true"><span>Collapse details</span><span class="detail-collapse-chevron" aria-hidden="true"></span></button></div><div id="application-detail-content">'+detailMarkup+'</div>';
  const collapseButton=$("application-collapse-toggle");
  collapseButton.onclick=()=>{
    selectedApplicationExpanded=!selectedApplicationExpanded;
    $("application-detail-content").hidden=!selectedApplicationExpanded;
    collapseButton.setAttribute("aria-expanded",String(selectedApplicationExpanded));
    collapseButton.querySelector("span").textContent=selectedApplicationExpanded?"Collapse details":"Expand details";
  };
  const deleteButton=$("delete-application");
  if(deleteButton)deleteButton.onclick=()=>{
    const dialog=$("delete-application-dialog");
    $("delete-application-name").textContent=a.school_name;
    $("delete-application-error").textContent="";
    dialog.dataset.registrationId=String(id);
    dialog.showModal();
  };
  d.querySelectorAll("[data-status]").forEach(b=>b.onclick=()=>decide(id,b.dataset.status));
  const activate=$("activate-integration");
  if(activate)activate.onclick=async()=>{if(!confirm("Activate identity verification for this school? Only the mapped student and employee fields will be queried."))return;activate.disabled=true;try{await api("/schools/"+id+"/integration/activate",{method:"POST"});await openApplication(id)}catch(e){$("decision-status").textContent=e.message;activate.disabled=false}};
  const revoke=$("revoke-school");
  if(revoke)revoke.onclick=async()=>{
    if(!confirm("Revoke support for "+a.school_name+"? New signups will no longer be able to select it. Existing users must change institution before using the app; their authored content and history will be preserved."))return;
    revoke.disabled=true;
    try{await api("/schools/"+id+"/revoke",{method:"POST"});await openApplication(id)}
    catch(e){$("decision-status").textContent=e.message;revoke.disabled=false}
  };
  const reinstate=$("reinstate-school");
  if(reinstate)reinstate.onclick=async()=>{
    if(!confirm("Reinstate "+a.school_name+"? Its approved application and integration must pass a live connection-health check."))return;
    reinstate.disabled=true;
    try{await api("/schools/"+id+"/reinstate",{method:"POST"});await openApplication(id)}
    catch(e){$("decision-status").textContent=e.message;reinstate.disabled=false}
  };
  const resend=$("resend-integration-link");
  if(resend)resend.onclick=async()=>{resend.disabled=true;try{await api("/schools/"+id+"/integration-access/resend",{method:"POST"});$("decision-status").textContent="A new setup link was emailed. The previous link is no longer valid."}catch(e){$("decision-status").textContent=e.message;resend.disabled=false}};
  d.querySelectorAll("button").forEach(b=>b.blur());
}
async function decide(id,status){let reason="";if(status==="declined"){reason=prompt("Enter the reason for declining this school application:")||"";if(!reason.trim())return}try{await api("/schools/"+id+"/decision",{method:"PATCH",body:JSON.stringify({status,decline_reason:reason})});await loadApplications();await openApplication(id)}catch(e){$("decision-status").textContent=e.message}}
$("delete-application-cancel").onclick=()=> $("delete-application-dialog").close();
$("delete-application-confirm").onclick=async()=>{
  const dialog=$("delete-application-dialog");
  const id=Number(dialog.dataset.registrationId);
  const button=$("delete-application-confirm");
  button.disabled=true;
  $("delete-application-error").textContent="";
  try{
    await api("/schools/"+id,{method:"DELETE"});
    dialog.close();
    if(selected===id)closeApplication("This application was moved to deleted records. Its history and linked school setup remain retained.");
    await loadApplications();
  }catch(e){
    $("delete-application-error").textContent=e.message;
  }finally{
    button.disabled=false;
  }
};
$("application-filter").onchange=()=>{closeApplication("Choose a school from the updated status results.");loadApplications()};$("application-search").oninput=()=>{clearTimeout(window._searchTimer);window._searchTimer=setTimeout(loadApplications,250)};

async function loadDeletedApplications(){
  if(me?.manager_role!=="leader")return;
  const q=$("deleted-application-search").value.trim();
  const params=new URLSearchParams();if(q)params.set("q",q);
  const query=params.toString();
  const data=await api("/schools/deleted"+(query?"?"+query:""));
  const list=$("deleted-application-list");
  list.innerHTML=data.items.map(a=>'<article class="record deleted-application-record"><span><strong>'+esc(a.school_name)+'</strong><small>'+esc(statusLabel(a.status))+' · Deleted '+new Date(a.deleted_at).toLocaleString()+' · By '+esc(a.deleted_by_name||"Former Manager")+(a.school_id!==null?" · School identity retained":" · Not approved")+'</small></span><span class="actions"><button type="button" class="quiet" data-restore="'+a.registration_id+'">Restore</button><button type="button" class="quiet danger" data-permanent="'+a.registration_id+'" data-name="'+esc(a.school_name)+'">Delete permanently</button></span></article>').join("")||'<p class="muted">No deleted applications found.</p>';
  list.querySelectorAll("[data-restore]").forEach(b=>b.onclick=()=>restoreDeletedApplication(Number(b.dataset.restore)));
  list.querySelectorAll("[data-permanent]").forEach(b=>b.onclick=()=>openPermanentDeleteDialog(Number(b.dataset.permanent),b.dataset.name));
}
async function restoreDeletedApplication(id){
  if(!confirm("Restore this school application? Its previous setup link remains revoked; the Leader can issue a new link if needed."))return;
  try{
    await api("/schools/"+id+"/restore",{method:"POST"});
    await loadDeletedApplications();
    await loadApplications();
  }catch(e){alert(e.message)}
}
function openPermanentDeleteDialog(id,name){
  const dialog=$("permanent-delete-application-dialog");
  $("permanent-delete-application-name").textContent=name;
  $("permanent-delete-application-error").textContent="";
  $("permanent-delete-confirmation").value="";
  $("permanent-delete-application-confirm").disabled=true;
  dialog.dataset.registrationId=String(id);
  dialog.showModal();
}
$("deleted-application-search").oninput=()=>{clearTimeout(window._deletedSearchTimer);window._deletedSearchTimer=setTimeout(loadDeletedApplications,250)};
$("permanent-delete-confirmation").oninput=()=>{$("permanent-delete-application-confirm").disabled=$("permanent-delete-confirmation").value!=="DELETE"};
$("permanent-delete-application-cancel").onclick=()=> $("permanent-delete-application-dialog").close();
$("permanent-delete-application-confirm").onclick=async()=>{
  const dialog=$("permanent-delete-application-dialog");
  const id=Number(dialog.dataset.registrationId);
  const button=$("permanent-delete-application-confirm");
  if($("permanent-delete-confirmation").value!=="DELETE")return;
  button.disabled=true;
  $("permanent-delete-application-error").textContent="";
  try{
    await api("/schools/"+id+"/permanent",{method:"DELETE"});
    dialog.close();
    await loadDeletedApplications();
    await loadApplications();
  }catch(e){
    $("permanent-delete-application-error").textContent=e.message;
    button.disabled=false;
  }
};

async function loadDatabaseRequests(){
  const q=$("database-request-search").value.trim();
  const s=$("database-request-filter").value;
  const params=new URLSearchParams();
  if(s)params.set("status",s);
  if(q)params.set("q",q);
  const query=params.toString();
  const data=await api("/database-integration-requests"+(query?"?"+query:""));
  const list=$("database-request-list");
  list.innerHTML=data.items.map(r=>'<button class="record '+(selected===("db-"+r.request_id)?"selected":"")+'" data-id="'+r.request_id+'"><span><strong>'+esc(r.school_name)+'</strong><small>'+esc(r.engine_name)+(r.engine_version?" · "+esc(r.engine_version):"")+'</small></span>'+status(r.review_status)+'</button>').join("")||'<p class="muted">No database integration requests found.</p>';
  list.querySelectorAll("[data-id]").forEach(b=>b.onclick=()=>openDatabaseRequest(Number(b.dataset.id)));
}
async function openDatabaseRequest(id){
  selected="db-"+id;
  const r=await api("/database-integration-requests/"+id);
  const assessment=r.assessment_result||{};
  const details=Array.isArray(assessment.security_considerations)
    ?'<ul>'+assessment.security_considerations.map(item=>'<li>'+esc(item)+'</li>').join("")+'</ul>':"";
  const docs=r.documentation_url
    ?'<p><strong>Documentation:</strong> <a href="'+esc(r.documentation_url)+'" target="_blank" rel="noopener noreferrer">'+esc(r.documentation_url)+'</a></p>':"";
  const actions=[
    ["under_review","Mark under review","quiet"],
    ["needs_information","Request information","quiet"],
    ["approved_for_evaluation","Approve for evaluation","primary"],
    ["declined","Decline request","quiet danger"],
    ["implementation_planned","Plan implementation","quiet"],
    ["implemented","Mark implemented","quiet"]
  ];
  $("database-request-detail").innerHTML=
    '<p class="eyebrow">DATABASE REQUEST #'+r.request_id+' · SCHOOL APPLICATION #'+r.registration_id+'</p>'+
    '<h2>'+esc(r.engine_name)+(r.engine_version?" "+esc(r.engine_version):"")+'</h2>'+
    status(r.review_status)+
    '<div class="detail-grid">'+[
      ["School",r.school_name],["Institution type",r.school_type_other?r.school_type+" — "+r.school_type_other:r.school_type],
      ["Location",[r.city,r.region,r.country].filter(Boolean).join(", ")],
      ["Representative",r.contact_name+" · "+r.contact_role],
      ["Email",r.contact_email],["Phone",r.contact_phone],
      ["Hosting",String(r.hosting_model||"unknown").replaceAll("_"," ")],
      ["API available",r.api_available],["Submitted",new Date(r.created_at).toLocaleString()]
    ].map(x=>'<div><small>'+esc(x[0])+'</small><strong>'+esc(x[1]||"—")+'</strong></div>').join("")+'</div>'+
    '<h3>Automatic preliminary assessment</h3>'+
    '<p><strong>'+esc(assessment.engine_category||"Assessment")+'</strong></p>'+
    '<p>'+esc(assessment.summary||"No assessment summary available.")+'</p>'+
    '<p><strong>Suggested path:</strong> '+esc(String(assessment.recommended_path||"manual_review_required").replaceAll("_"," "))+'</p>'+
    '<p><strong>Direct connector available:</strong> '+(assessment.direct_connector_available?"Yes":"No")+'</p>'+
    '<p><strong>Manual review required:</strong> '+(assessment.manual_review_required?"Yes":"No")+'</p>'+
    (details?'<h3>Security considerations</h3>'+details:"")+
    '<h3>School technical notes</h3><p>'+esc(r.technical_notes||"No additional notes.")+'</p>'+
    docs+
    '<h3>Reviewer notes</h3><textarea id="database-reviewer-notes" rows="4" maxlength="3000" placeholder="Explain the decision or what the school should provide next.">'+esc(r.reviewer_notes||"")+'</textarea>'+
    '<div class="actions">'+actions.map(a=>'<button class="'+a[2]+'" data-db-status="'+a[0]+'">'+a[1]+'</button>').join("")+'</div>'+
    '<p class="status" id="database-decision-status"></p>';
  $("database-request-detail").querySelectorAll("[data-db-status]").forEach(b=>b.onclick=()=>decideDatabaseRequest(id,b.dataset.dbStatus));
}
async function decideDatabaseRequest(id,nextStatus){
  const notes=$("database-reviewer-notes").value.trim();
  if(["needs_information","declined"].includes(nextStatus)&&!notes){
    $("database-decision-status").textContent="Add reviewer notes before requesting information or declining.";
    return;
  }
  const button=$("database-request-detail").querySelector('[data-db-status="'+nextStatus+'"]');
  button.disabled=true;
  try{
    await api("/database-integration-requests/"+id+"/decision",{
      method:"PATCH",body:JSON.stringify({status:nextStatus,reviewer_notes:notes})
    });
    await loadDatabaseRequests();
    await openDatabaseRequest(id);
  }catch(e){
    $("database-decision-status").textContent=e.message;
    button.disabled=false;
  }
}
$("database-request-filter").onchange=loadDatabaseRequests;
$("database-request-search").oninput=()=>{clearTimeout(window._dbSearchTimer);window._dbSearchTimer=setTimeout(loadDatabaseRequests,250)};

async function loadAudit(){const d=await api("/audit");$("audit-list").innerHTML=d.items.map(a=>'<div class="record"><span><strong>'+esc(a.actor_name)+'</strong><small>'+esc(a.action)+' · '+esc(a.entity_type)+' '+esc(a.entity_id||"")+'</small></span><small>'+new Date(a.created_at).toLocaleString()+'</small></div>').join("")||'<p class="muted">No audit events yet.</p>'}
async function loadAccounts(){const d=await api("/accounts");accounts=d.items;$("manager-list").innerHTML=accounts.map(a=>'<div class="record"><span><strong>'+esc(a.full_name)+(a.manager_role==="leader"?" · Leader":a.is_backup?" · Backup Leader":"")+'</strong><small>'+esc(a.email)+' · @'+esc(a.username)+' · '+esc(a.status)+'</small></span><span class="actions"><button class="quiet" data-backup="'+a.manager_id+'">Set backup</button>'+(a.manager_role!=="leader"?'<button class="quiet" data-transfer="'+a.manager_id+'">Transfer Leader</button>':'')+(a.manager_role!=="leader"&&a.status==="active"?'<button class="quiet danger" data-deactivate="'+a.manager_id+'">Deactivate</button>':'')+'</span></div>').join("");$("invitation-list").innerHTML=d.invitations.map(i=>'<div class="record"><span><strong>'+esc(i.full_name)+'</strong><small>'+esc(i.email)+' · expires '+new Date(i.expires_at).toLocaleString()+'</small></span><span class="actions"><button class="quiet" data-resend="'+i.invitation_id+'">Resend</button><button class="quiet danger" data-revoke="'+i.invitation_id+'">Revoke</button></span></div>').join("")||'<p class="muted">No pending invitations.</p>';$("manager-list").querySelectorAll("[data-backup]").forEach(b=>b.onclick=()=>setBackup(Number(b.dataset.backup)));$("manager-list").querySelectorAll("[data-transfer]").forEach(b=>b.onclick=()=>transfer(Number(b.dataset.transfer)));$("manager-list").querySelectorAll("[data-deactivate]").forEach(b=>b.onclick=()=>managerStatus(Number(b.dataset.deactivate),"deactivated"));$("invitation-list").querySelectorAll("[data-resend]").forEach(b=>b.onclick=()=>resend(Number(b.dataset.resend)));$("invitation-list").querySelectorAll("[data-revoke]").forEach(b=>b.onclick=()=>revoke(Number(b.dataset.revoke)))}
$("invite-form").onsubmit=async e=>{e.preventDefault();$("invite-status").textContent="Sending invitation…";try{await api("/invitations",{method:"POST",body:JSON.stringify({full_name:$("invite-name").value.trim(),email:$("invite-email").value.trim()})});$("invite-status").textContent="Invitation sent. It expires in 24 hours.";$("invite-form").reset();loadAccounts()}catch(e){$("invite-status").textContent=e.message}};
async function setBackup(id){try{await api("/leadership/backup",{method:"PUT",body:JSON.stringify({manager_id:id})});loadAccounts()}catch(e){alert(e.message)}}
async function transfer(id){if(!confirm("Transfer the Leader position to this Manager? Your account will become a standard Manager."))return;try{await api("/leadership/transfer",{method:"POST",body:JSON.stringify({manager_id:id})});location.reload()}catch(e){alert(e.message)}}
async function managerStatus(id,status){if(!confirm("Deactivate this Manager account? Their active sessions will be revoked."))return;try{await api("/accounts/"+id+"/status",{method:"PATCH",body:JSON.stringify({status})});loadAccounts()}catch(e){alert(e.message)}}
async function resend(id){try{await api("/invitations/"+id+"/resend",{method:"POST"});loadAccounts()}catch(e){alert(e.message)}}
async function revoke(id){if(!confirm("Revoke this invitation?"))return;try{await api("/invitations/"+id,{method:"DELETE"});loadAccounts()}catch(e){alert(e.message)}}
$("request-recovery").onclick=async()=>{if(!confirm("Request emergency leadership succession? The current Leader will be notified and has 48 hours to cancel."))return;try{await api("/leadership/recovery",{method:"POST"});init()}catch(e){alert(e.message)}};
$("complete-recovery").onclick=async()=>{if(!confirm("Complete leadership succession? You will become Leader."))return;try{await api("/leadership/recovery/complete",{method:"POST"});location.reload()}catch(e){alert(e.message)}};
$("cancel-recovery").onclick=async()=>{if(!confirm("Cancel the pending leadership recovery?"))return;try{await api("/leadership/recovery/cancel",{method:"POST"});init()}catch(e){alert(e.message)}};
enhanceApplicationFilter();init();
