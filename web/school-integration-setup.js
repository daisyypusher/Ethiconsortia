const $=id=>document.getElementById(id);
const token=location.hash.startsWith("#token=")?decodeURIComponent(location.hash.slice(7)):"";
let tables=[],lastTest=false,apiMode=false;
const ports={postgresql:5432,mysql:3306,sqlserver:1433,oracle:1521};

const engineCatalog=[
 {group:"Relational SQL",items:[["postgresql","PostgreSQL",true],["mysql","MySQL",true],["mysql","MariaDB",true],["sqlserver","Microsoft SQL Server",true],["oracle","Oracle Database",true],["sqlite","SQLite",false],["ibm_db2","IBM Db2",false],["sap_hana","SAP HANA",false],["cockroachdb","CockroachDB",false],["tidb","TiDB",false],["yugabytedb","YugabyteDB",false],["firebird","Firebird",false],["informix","Informix",false]]},
 {group:"NoSQL and document",items:[["mongodb","MongoDB",false],["couchdb","CouchDB",false],["couchbase","Couchbase",false],["amazon_dynamodb","Amazon DynamoDB",false],["apache_cassandra","Apache Cassandra",false],["scylladb","ScyllaDB",false],["google_cloud_firestore","Google Cloud Firestore",false]]},
 {group:"Cloud data warehouses",items:[["snowflake","Snowflake",false],["google_bigquery","Google BigQuery",false],["amazon_redshift","Amazon Redshift",false],["azure_synapse_analytics","Azure Synapse Analytics",false],["databricks","Databricks",false]]},
 {group:"Other data platforms",items:[["neo4j","Neo4j",false],["elasticsearch","Elasticsearch",false],["opensearch","OpenSearch",false],["redis","Redis",false],["clickhouse","ClickHouse",false]]}
];
function setupEnginePicker(){
 const select=$("engine"),trigger=$("engine-trigger"),menu=$("engine-options"),label=$("engine-label");
 let active=-1;
 const searchWrap=document.createElement("div");searchWrap.className="engine-search-wrap";
 const search=document.createElement("input");search.type="search";search.className="engine-search";search.placeholder="Search database engines";search.setAttribute("aria-label","Search database engines");search.autocomplete="off";search.spellcheck=false;
 searchWrap.append(search);menu.append(searchWrap);
 const optionsList=document.createElement("div");optionsList.className="engine-options-list";
 const empty=document.createElement("p");empty.className="engine-empty";empty.textContent="No matching database engines.";empty.hidden=true;optionsList.append(empty);menu.append(optionsList);
 const close=()=>{menu.hidden=true;trigger.setAttribute("aria-expanded","false");active=-1};
 const options=()=>[...menu.querySelectorAll(".engine-option:not(:disabled):not([hidden])")];
 const filter=()=>{
  const query=search.value.trim().toLocaleLowerCase();let visible=0;
  menu.querySelectorAll(".engine-section").forEach(section=>{
   let count=0;
   section.querySelectorAll(".engine-option").forEach(row=>{const match=!query||row.querySelector(".engine-name").textContent.toLocaleLowerCase().includes(query);row.hidden=!match;if(match)count++});
   section.hidden=count===0;visible+=count;
  });
  empty.hidden=visible!==0;active=-1;
 };
 const choose=(value,name)=>{select.value=value;label.textContent=name;select.dispatchEvent(new Event("change",{bubbles:true}));menu.querySelectorAll(".engine-option").forEach(o=>o.setAttribute("aria-selected",String(o.dataset.value===value)));close();trigger.focus()};
 engineCatalog.forEach(section=>{
  const group=document.createElement("div");group.className="engine-section";
  const heading=document.createElement("div");heading.className="engine-group";heading.textContent=section.group;group.append(heading);
  section.items.forEach(([value,name,ready])=>{
   const row=document.createElement("button");row.type="button";row.className="engine-option";row.dataset.value=value;row.setAttribute("role","option");row.setAttribute("aria-selected","false");row.disabled=!ready;
   const title=document.createElement("span");title.className="engine-name";title.textContent=name;
   const pill=document.createElement("span");pill.className="engine-status"+(ready?" ready":"");pill.textContent=ready?"Ready":"Connector needed";
   row.append(title,pill);row.addEventListener("click",()=>choose(value,name));group.append(row);
  });
  optionsList.insertBefore(group,empty);
 });
 const selectedName=()=>{const opt=engineCatalog.flatMap(s=>s.items).find(x=>x[0]===select.value);return opt?.[1]||"Choose database engine"};
 const sync=()=>{label.textContent=selectedName();menu.querySelectorAll(".engine-option").forEach(o=>o.setAttribute("aria-selected",String(o.dataset.value===select.value)))};
 trigger.addEventListener("click",()=>{const opening=menu.hidden;menu.hidden=!opening;trigger.setAttribute("aria-expanded",String(opening));if(opening){search.value="";filter();}});
 search.addEventListener("input",filter);
 search.addEventListener("keydown",e=>{const list=options();if(e.key==="ArrowDown"&&list.length){e.preventDefault();active=0;list[0].focus()}else if(e.key==="Escape"){e.preventDefault();close();trigger.focus()}});
 menu.addEventListener("keydown",e=>{const list=options();if(!list.length)return;if(e.key==="Escape"){e.preventDefault();close();trigger.focus()}else if(e.key==="ArrowDown"||e.key==="ArrowUp"){e.preventDefault();active=(active+(e.key==="ArrowDown"?1:-1)+list.length)%list.length;list[active].focus()}else if(e.key==="Home"||e.key==="End"){e.preventDefault();active=e.key==="Home"?0:list.length-1;list[active].focus()}});
 menu.addEventListener("focusin",e=>{if(e.target.classList.contains("engine-option"))active=options().indexOf(e.target)});
 document.addEventListener("pointerdown",e=>{if(!e.target.closest(".engine-field"))close()});
 document.addEventListener("keydown",e=>{if(e.key==="Tab"&&!menu.hidden&&!e.target.closest(".engine-menu"))close()});
 select.addEventListener("change",sync);sync();
}

const api=async(path,body,method="POST")=>{const r=await fetch("/api/school-integrations"+path,{method,headers:{"content-type":"application/json"},body:JSON.stringify({...body,token})});const d=await r.json().catch(()=>({}));if(!r.ok)throw Error(d.detail||"Request failed.");return d};
const status=(message,bad=false)=>{$("connection-status").textContent=message;$("connection-status").style.color=bad?"#c33":"var(--muted)"};
function connectionReady(){
 const form=$("connection-form");
 return Boolean($("engine").value)&&[...form.querySelectorAll("input[required]")].every(input=>input.type==="checkbox"?input.checked:input.checkValidity()&&String(input.value).trim());
}
function updateConnectionSubmit(){
 const button=$("connection-form").querySelector('button[type="submit"]');
 if(button&&!button.classList.contains("is-loading"))button.disabled=!connectionReady();
}

function needsSupabaseProjectApiKey(){
 try{return new URL($("api-base-url").value.trim()).hostname.toLowerCase().endsWith(".supabase.co")}
 catch{return false}
}
function apiConnectionReady(){
 const form=$("api-connection-form");
 return [...form.querySelectorAll("input[required]")].every(input=>input.checkValidity()&&String(input.value).trim())
  && (!needsSupabaseProjectApiKey()||Boolean($("api-project-api-key").value.trim()))
  && Boolean($("api-students-endpoint").value.trim())
  && Boolean($("api-employees-endpoint").value.trim())
  && Boolean($("api-students-request-parameter").value.trim())
  && Boolean($("api-employees-request-parameter").value.trim())
  && ($("api-auth-type").value!=="api_key"||Boolean($("api-key-header").value.trim()));
}
function updateApiConnectionSubmit(){
 const button=$("api-connection-form").querySelector('button[type="submit"]');
 if(button&&!button.classList.contains("is-loading"))button.disabled=!apiConnectionReady();
}
function setConnectionMode(mode){
 apiMode=mode==="api";
 $("connection-form").hidden=apiMode;
 $("api-connection-form").hidden=!apiMode;
 $("database-heading").hidden=apiMode;
 $("database-note").hidden=apiMode;
 $("mode-database").className=apiMode?"secondary":"primary";
 $("mode-api").className=apiMode?"primary":"secondary";
 $("mode-database").setAttribute("aria-pressed",String(!apiMode));
 $("mode-api").setAttribute("aria-pressed",String(apiMode));
 $("test-button").textContent=apiMode?"Test REST API connection":"Test database connection";
 $("schema-eyebrow").textContent=apiMode?"REST / JSON API":"DATABASE STRUCTURE";
 $("table-list").hidden=apiMode;
 $("api-key-header-field").hidden=$("api-auth-type").value!=="api_key";
 updateConnectionSubmit();
 updateApiConnectionSubmit();
}
$("mode-database").onclick=()=>setConnectionMode("database");
$("mode-api").onclick=()=>setConnectionMode("api");
$("api-auth-type").onchange=()=>{
 $("api-key-header-field").hidden=$("api-auth-type").value!=="api_key";
 updateApiConnectionSubmit();
};

function mappingReady(){
 if(!lastTest)return false;
 const requiredByGroup=apiMode?{
  students:["id_path","full_name_path","status_path","eligible_value","identifier_label","identifier_placeholder"],
  employees:["id_path","full_name_path","role_path","active_path","active_value","identifier_label","identifier_placeholder"]
 }:{
  students:["table","id_column","name_column","status_column","eligible_value","identifier_label","identifier_placeholder"],
  employees:["table","id_column","name_column","role_column","active_column","active_value","identifier_label","identifier_placeholder","access_code_column"]
 };
 for(const [group,keys] of Object.entries(requiredByGroup)){
  const root=document.querySelector('[data-group="'+group+'"]');
  if(!root)return false;
  for(const key of keys){
   const control=root.querySelector('[data-key="'+key+'"]');
   if(!control||!String(control.value||"").trim())return false;
  }
 }
 if(!apiMode){
  const employeeRoot=document.querySelector('[data-group="employees"]');
  const accessTable=employeeRoot?.querySelector('[data-key="access_code_table"]')?.value;
  if(accessTable){
   for(const key of ["access_code_staff_id_column","access_code_column"]){
    const control=employeeRoot.querySelector('[data-key="'+key+'"]');
    if(!control||!String(control.value||"").trim())return false;
   }
  }
 }
 return true;
}
function updateMappingSubmit(){
 const button=$("mapping-form").querySelector('button[type="submit"]');
 if(button&&!button.classList.contains("is-loading"))button.disabled=!mappingReady();
}

function showSetupStep(step){
 const connection=step===1;
 $("setup-connection-step").hidden=!connection;
 $("setup-records-step").hidden=connection;
 $("setup-progress").querySelectorAll("span").forEach((node,i)=>node.classList.toggle("active",i===(connection?0:1)));
 if(!connection)$("test-button").focus({preventScroll:true});
}
$("setup-back").onclick=()=>showSetupStep(1);
const escHtml=value=>String(value??"").replace(/[&<>"\']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","\'":"&#39;"}[c]));
function makeMapping(group){
 const root=document.querySelector('[data-group="'+group+'"]');
 if(apiMode){
  const fields=group==="students"
   ?[["identifier_label","Registration field label","Student ID"],["identifier_placeholder","Registration field placeholder","Enter your student ID"],["record_path","Record object JSON path (optional)","data.student"],["id_path","School identity JSON path","id"],["full_name_path","Full name JSON path","fullName"],["status_path","Enrollment status JSON path","status"],["eligible_value","Eligible enrollment statuses (comma-separated)","active, enrolled"]]
   :[["identifier_label","Registration field label","Employee number"],["identifier_placeholder","Registration field placeholder","Enter your employee number"],["record_path","Record object JSON path (optional)","data.employee"],["id_path","School identity JSON path","id"],["full_name_path","Full name JSON path","fullName"],["role_path","Employee role JSON path","role"],["active_path","Active-status JSON path","active"],["active_value","Value meaning active employee","true"],["professor_role_value","School value for Professor (optional)","professor"],["admin_role_value","School value for Administrator (optional)","administrator"],["supervisor_role_value","School value for Supervisor (optional)","supervisor"],["department_id_path","Department ID JSON path (optional)","department.id"],["department_name_path","Department name JSON path (optional)","department.name"]];
  root.innerHTML=fields.map(([key,label,placeholder])=>'<label>'+label+'<input data-key="'+key+'" autocomplete="off" placeholder="'+escHtml(placeholder)+'"></label>').join("");
  updateMappingSubmit();
  return;
 }
 const fields=group==="students"
  ?[["identifier_label","Registration field label","input"],["identifier_placeholder","Registration field placeholder","input"],["table","Table name","table"],["id_column","Student identifier column","identity"],["name_column","Full name column","identity"],["status_column","Enrollment status column","identity"],["eligible_value","Eligible enrollment statuses (comma-separated)","input"]]
  :[["identifier_label","Registration field label","input"],["identifier_placeholder","Registration field placeholder","input"],["table","Employee identity table","table"],["id_column","Employee record ID column","identity"],["name_column","Full name column","identity"],["role_column","Role column","identity"],["active_column","Active-status column","identity"],["active_value","Value meaning active employee","input"],["access_code_table","Employee identifier table (optional)","table"],["access_code_employee_id_column","Employee table join column (optional)","identity"],["access_code_staff_id_column","Identifier table employee-ID column","codes"],["access_code_column","Employee verification identifier column","codes"],["access_code_expires_at_column","Expiry column (optional)","codes"],["access_code_used_at_column","Used timestamp column (optional)","codes"],["access_code_is_hashed","Employee identifier is stored as a SHA-256 hash","checkbox"],["professor_role_value","School value for Professor (optional)","input"],["admin_role_value","School value for Administrator (optional)","input"],["supervisor_role_value","School value for Supervisor (optional)","input"],["department_id_column","Department ID column (optional)","identity"],["department_name_column","Department name column (optional)","identity"]];
 root.innerHTML=fields.map(([key,label,source])=>'<label>'+label+(source==="input"?'<input data-key="'+key+'" autocomplete="off" placeholder="Enter '+label.toLowerCase().replace(/ \(optional\)/g,"")+'">':source==="checkbox"?'<input data-key="'+key+'" type="checkbox">':'<select data-key="'+key+'"'+(source==="identity"?' data-source="identity"':source==="codes"?' data-source="codes"':'')+'><option value="">Choose '+(source==="table"?"table":"column")+'</option></select>')+'</label>').join("");
 const fillColumns=(source,tableName)=>{
  const item=tables.find(t=>t.name===tableName);
  const cols=item?.columns.map(c=>c.name)||[];
  root.querySelectorAll('select[data-source="'+source+'"]').forEach(select=>{
   const current=select.value;
   select.innerHTML='<option value="">Choose column</option>'+cols.map(x=>'<option value="'+escHtml(x)+'">'+escHtml(x)+'</option>').join("");
   if(cols.includes(current))select.value=current;
  });
  if(source==="identity"&&!root.querySelector('[data-key="access_code_table"]')?.value)fillColumns("codes",tableName);
 };
 root.querySelectorAll('select[data-key]').forEach(select=>{
  const key=select.dataset.key;
  if(key==="table"||key==="access_code_table"){
   select.innerHTML='<option value="">Choose table</option>'+tables.map(t=>'<option value="'+escHtml(t.name)+'">'+escHtml(t.name)+'</option>').join("");
   select.onchange=()=>fillColumns(key==="table"?"identity":"codes",select.value);
  }
 });
 updateMappingSubmit();
}
async function init(){
 if(!token){$("unavailable").hidden=false;$("setup-panel").hidden=true;return}
 try{
  const d=await api("/setup/preview",{});
  $("school-name").textContent=d.school_name;
  $("setup-panel").hidden=false;
  if(d.integration){
   const i=d.integration;
   if(i.connection_method==="api"){
    setConnectionMode("api");
    $("api-base-url").value=i.host||"";
    $("api-students-endpoint").value=i.api_config?.students?.endpoint||"";
    $("api-employees-endpoint").value=i.api_config?.employees?.endpoint||"";
    $("api-students-method").value=i.api_config?.students?.method||"POST";
    $("api-employees-method").value=i.api_config?.employees?.method||"POST";
    $("api-students-request-parameter").value=i.api_config?.students?.request_parameter||"identifier";
    $("api-employees-request-parameter").value=i.api_config?.employees?.request_parameter||"identifier";
    $("api-auth-type").value=i.api_config?.auth_type||"bearer";
    $("api-key-header").value=i.api_config?.api_key_header||"X-API-Key";
    $("api-auth-type").dispatchEvent(new Event("change"));
    $("api-credential").placeholder="Re-enter the API credential to replace the saved one";
    $("api-project-api-key").placeholder="Re-enter the Supabase project API key to replace the saved one";
   }else{
    $("engine").value=i.database_engine||"";
    $("engine").dispatchEvent(new Event("change"));
    $("port").value=i.port||"";
    $("host").value=i.host||"";
    $("database").value=i.database_name||"";
    $("schema").value=i.schema_name||"";
   }
   lastTest=false;
   if(i.schema_mapping)status("A previous mapping is saved. Test the connection again before reviewing the mappings.");
   updateConnectionSubmit();
   updateApiConnectionSubmit();
  }
 }catch(e){
  $("unavailable").hidden=false;
  $("error-copy").textContent=e.message;
  $("school-name").textContent="";
 }
}
$("engine").onchange=()=>{$("port").value=ports[$("engine").value];updateConnectionSubmit()};$("engine").onchange();
$("connection-form").addEventListener("input",updateConnectionSubmit);
$("connection-form").addEventListener("change",updateConnectionSubmit);
$("mapping-form").addEventListener("input",updateMappingSubmit);
$("mapping-form").addEventListener("change",updateMappingSubmit);
updateConnectionSubmit();

$("api-connection-form").addEventListener("input",updateApiConnectionSubmit);
$("api-connection-form").addEventListener("change",updateApiConnectionSubmit);
$("api-connection-form").onsubmit=async e=>{
 e.preventDefault();
 const b=$("api-connection-form").querySelector('button[type="submit"]');
 b.disabled=true;b.classList.remove("is-success");b.classList.add("is-loading");b.querySelector(".submit-label").textContent="Saving…";
 status("Saving API settings and encrypting credentials…");
 try{
  await api("/setup/api",{
   api_base_url:$("api-base-url").value.trim(),
   auth_type:$("api-auth-type").value,
   credential:$("api-credential").value,
   project_api_key:$("api-project-api-key").value,
   api_key_header:$("api-key-header").value.trim()||"X-API-Key",
   students_endpoint:$("api-students-endpoint").value.trim(),
   employees_endpoint:$("api-employees-endpoint").value.trim(),
   students_method:$("api-students-method").value,
   employees_method:$("api-employees-method").value,
   students_request_parameter:$("api-students-request-parameter").value.trim(),
   employees_request_parameter:$("api-employees-request-parameter").value.trim(),
   read_only_confirmed:$("api-readonly").checked
  },"PUT");
  $("api-credential").value="";
  $("api-project-api-key").value="";
  lastTest=false;
  b.classList.remove("is-loading");b.classList.add("is-success");b.querySelector(".submit-label").textContent="Saved";
  status("REST API settings saved. Test both endpoints next.");
  showSetupStep(2);
 }catch(e){
  b.classList.remove("is-loading","is-success");b.querySelector(".submit-label").textContent="Save REST API settings";status(e.message,true);
 }finally{updateApiConnectionSubmit()}
};
$("connection-form").onsubmit=async e=>{e.preventDefault();if(!$("engine").value){status("Choose a database engine before saving.",true);$("engine-trigger").focus();return}const b=$("connection-form").querySelector('button[type="submit"]');b.disabled=true;b.classList.remove("is-success");b.classList.add("is-loading");b.querySelector(".submit-label").textContent="Saving…";status("Saving connection securely…");try{await api("/setup/database",{database_engine:$("engine").value,host:$("host").value.trim(),port:Number($("port").value),database_name:$("database").value.trim(),schema_name:$("schema").value.trim(),username:$("username").value.trim(),password:$("password").value,sslrootcert:$("sslrootcert").value.trim(),read_only_confirmed:$("readonly").checked},"PUT");$("password").value="";lastTest=false;b.classList.remove("is-loading");b.classList.add("is-success");b.querySelector(".submit-label").textContent="Saved";status("Connection saved. Test it to discover available records.");showSetupStep(2)}catch(e){b.classList.remove("is-loading","is-success");b.querySelector(".submit-label").textContent="Save connection";status(e.message,true)}finally{updateConnectionSubmit()}};
$("test-button").onclick=async()=>{
 const b=$("test-button");b.disabled=true;
 status(apiMode?"Testing both HTTPS API endpoints…":"Connecting securely and inspecting database metadata…");
 try{
  if(apiMode){
   const d=await api("/setup/api/test",{});
   tables=[];lastTest=true;$("schema-result").hidden=false;$("table-list").hidden=true;
   $("version").textContent=d.api_version+" · Student and employee endpoints responded";
   makeMapping("students");makeMapping("employees");updateMappingSubmit();
   status("REST API connection successful. Both endpoints are reachable; 404 no-match responses are accepted.");
  }else{
   const d=await api("/setup/test",{});
   tables=d.tables||[];lastTest=true;$("schema-result").hidden=false;$("table-list").hidden=false;
   $("version").textContent=d.database_version+" · Schema: "+(d.selected_schema||"default");
   $("table-list").innerHTML=tables.map(t=>'<div class="table-card"><strong>'+escHtml(t.name)+'</strong><small>'+t.columns.map(c=>escHtml(c.name)+" ("+escHtml(c.type)+")").join(" · ")+'</small></div>').join("")||'<p>No tables were found in the selected schema.</p>';
   makeMapping("students");makeMapping("employees");updateMappingSubmit();
   status("Connection successful. "+tables.length+" tables discovered. "+(d.read_only_verified?"PostgreSQL read-only role verified.":"Confirm this database account has read-only permissions."));
  }
 }catch(e){lastTest=false;status(e.message,true)}
 finally{b.disabled=false}
};
$("mapping-form").onsubmit=async e=>{e.preventDefault();if(!lastTest){status("Test the connection first.",true);return}const mapping={adapter:apiMode?"rest_json":"database"};for(const group of ["students","employees"]){mapping[group]={};document.querySelectorAll('[data-group="'+group+'"] select,[data-group="'+group+'"] input').forEach(s=>{if(s.type==="checkbox")mapping[group][s.dataset.key]=s.checked;else if(s.value)mapping[group][s.dataset.key]=s.value})}const b=$("mapping-form").querySelector("button[type=submit]");b.disabled=true;b.classList.remove("is-success");b.classList.add("is-loading");b.querySelector(".submit-label").textContent="Saving…";try{await api("/setup/mapping",{mapping},"PUT");b.classList.remove("is-loading");b.classList.add("is-success");b.querySelector(".submit-label").textContent="Saved";status("Record mapping saved. Ready for platform review.");$("submit-review").hidden=false}catch(e){b.classList.remove("is-loading","is-success");b.querySelector(".submit-label").textContent="Save mapping";status(e.message,true)}finally{updateMappingSubmit()}};
$("submit-review").onclick=async()=>{const b=$("submit-review");b.disabled=true;b.classList.remove("is-success");b.classList.add("is-loading");b.querySelector(".submit-label").textContent="Submitting…";try{const d=await api("/setup/submit",{});b.classList.remove("is-loading");b.classList.add("is-success");b.querySelector(".submit-label").textContent="Submitted";status(d.message)}catch(e){b.classList.remove("is-loading","is-success");b.querySelector(".submit-label").textContent="Submit for review";status(e.message,true);b.disabled=false}};
setupEnginePicker();
setConnectionMode("database");
updateApiConnectionSubmit();
init();
