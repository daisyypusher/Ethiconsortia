const $=id=>document.getElementById(id);
const token=location.hash.startsWith("#token=")?decodeURIComponent(location.hash.slice(7)):"";
let tables=[],lastTest=false;
const ports={postgresql:5432,mysql:3306,sqlserver:1433,oracle:1521};
const api=async(path,body,method="POST")=>{const r=await fetch("/api/school-integrations"+path,{method,headers:{"content-type":"application/json"},body:JSON.stringify({...body,token})});const d=await r.json().catch(()=>({}));if(!r.ok)throw Error(d.detail||"Request failed.");return d};
const status=(message,bad=false)=>{$("connection-status").textContent=message;$("connection-status").style.color=bad?"#c33":"var(--muted)"};
const escHtml=value=>String(value??"").replace(/[&<>"\']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","\'":"&#39;"}[c]));
function makeMapping(group){
 const fields=group==="students"
  ?[["table","Table name","table"],["id_column","Student ID column","identity"],["name_column","Full name column","identity"],["status_column","Enrollment status column","identity"],["eligible_value","Value meaning currently enrolled","input"]]
  :[["table","Employee identity table","table"],["id_column","Employee ID column","identity"],["name_column","Full name column","identity"],["role_column","Role column","identity"],["active_column","Active-status column","identity"],["active_value","Value meaning active employee","input"],["access_code_table","Access-code table (optional)","table"],["access_code_employee_id_column","Employee table join column (optional)","identity"],["access_code_staff_id_column","Code table employee-ID column","codes"],["access_code_column","Access-code hash / value column","codes"],["access_code_expires_at_column","Expiry column (optional)","codes"],["access_code_used_at_column","Used timestamp column (optional)","codes"],["access_code_is_hashed","Access code is stored as a SHA-256 hash","checkbox"],["professor_role_value","School value for Professor (optional)","input"],["admin_role_value","School value for Administrator (optional)","input"],["supervisor_role_value","School value for Supervisor (optional)","input"],["department_id_column","Department ID column (optional)","identity"],["department_name_column","Department name column (optional)","identity"]];
 const root=document.querySelector('[data-group="'+group+'"]');
 root.innerHTML=fields.map(([key,label,source])=>'<label>'+label+(source==="input"?'<input data-key="'+key+'" autocomplete="off">':source==="checkbox"?'<input data-key="'+key+'" type="checkbox">':'<select data-key="'+key+'"'+(source==="identity"?' data-source="identity"':source==="codes"?' data-source="codes"':'')+'><option value="">Choose '+(source==="table"?"table":"column")+'</option></select>')+'</label>').join("");
 const fillColumns=(source,tableName)=>{
  const item=tables.find(t=>t.name===tableName);
  const cols=item?.columns.map(c=>c.name)||[];
  root.querySelectorAll('select[data-source="'+source+'"]').forEach(select=>{
   const current=select.value;
   select.innerHTML='<option value="">Choose column</option>'+cols.map(x=>'<option value="'+escHtml(x)+'">'+escHtml(x)+'</option>').join("");
   if(cols.includes(current))select.value=current;
  });
  if(source==="identity"&&!root.querySelector('[data-key="access_code_table"]')?.value){
   fillColumns("codes",tableName);
  }
 };
 root.querySelectorAll('select[data-key]').forEach(select=>{
  const key=select.dataset.key;
  if(key==="table"||key==="access_code_table"){
   select.innerHTML='<option value="">Choose table</option>'+tables.map(t=>'<option value="'+escHtml(t.name)+'">'+escHtml(t.name)+'</option>').join("");
   select.onchange=()=>fillColumns(key==="table"?"identity":"codes",select.value);
  }
 });
}
async function init(){if(!token){$("unavailable").hidden=false;$("setup-panel").hidden=true;return}try{const d=await api("/setup/preview",{});$("school-name").textContent=d.school_name;$("setup-panel").hidden=false;if(d.integration){const i=d.integration;$("engine").value=i.database_engine;$("port").value=i.port;$("host").value=i.host;$("database").value=i.database_name;$("schema").value=i.schema_name||"";lastTest=i.last_test_status==="success";if(i.schema_mapping)status("A previous mapping is saved. Run the connection test again to refresh available fields.")}}catch(e){$("unavailable").hidden=false;$("error-copy").textContent=e.message;$("school-name").textContent=""}}
$("engine").onchange=()=>{$("port").value=ports[$("engine").value]};$("engine").onchange();
$("connection-form").onsubmit=async e=>{e.preventDefault();const b=$("connection-form").querySelector("button");b.disabled=true;status("Encrypting and saving connection details…");try{await api("/setup/database",{database_engine:$("engine").value,host:$("host").value.trim(),port:Number($("port").value),database_name:$("database").value.trim(),schema_name:$("schema").value.trim(),username:$("username").value.trim(),password:$("password").value,read_only_confirmed:$("readonly").checked},"PUT");$("password").value="";lastTest=false;status("Connection details saved securely. Test the connection next.")}catch(e){status(e.message,true)}finally{b.disabled=false}};
$("test-button").onclick=async()=>{const b=$("test-button");b.disabled=true;status("Connecting securely and inspecting database metadata…");try{const d=await api("/setup/test",{});tables=d.tables||[];lastTest=true;$("schema-result").hidden=false;$("version").textContent=d.database_version+" · Schema: "+(d.selected_schema||"default");$("table-list").innerHTML=tables.map(t=>'<div class="table-card"><strong>'+escHtml(t.name)+'</strong><small>'+t.columns.map(c=>escHtml(c.name)+" ("+escHtml(c.type)+")").join(" · ")+'</small></div>').join("")||'<p>No tables were found in the selected schema.</p>';makeMapping("students");makeMapping("employees");status("Connection successful. "+tables.length+" tables discovered. "+(d.read_only_verified?"PostgreSQL read-only role verified.":"Confirm this database account has read-only permissions."))}catch(e){lastTest=false;status(e.message,true)}finally{b.disabled=false}};
$("mapping-form").onsubmit=async e=>{e.preventDefault();if(!lastTest){status("Test the connection first.",true);return}const mapping={};for(const group of ["students","employees"]){mapping[group]={};document.querySelectorAll('[data-group="'+group+'"] select,[data-group="'+group+'"] input').forEach(s=>{if(s.type==="checkbox")mapping[group][s.dataset.key]=s.checked;else if(s.value)mapping[group][s.dataset.key]=s.value})}try{await api("/setup/mapping",{mapping},"PUT");status("Student and employee mappings saved.")}catch(e){status(e.message,true)}};
$("submit-review").onclick=async()=>{try{const d=await api("/setup/submit",{});status(d.message);$("submit-review").disabled=true}catch(e){status(e.message,true)}};
init();
