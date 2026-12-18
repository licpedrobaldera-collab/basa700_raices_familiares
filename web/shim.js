/* Capa de compatibilidad: ofrece window.claude.use(...) con la API del servidor.
   Así la misma aplicación funciona dentro de Claude y como sitio propio. */
(()=>{
const TK='rf_token',store={get:k=>{try{return localStorage.getItem(k)}catch{return null}},set:(k,v)=>{try{v==null?localStorage.removeItem(k):localStorage.setItem(k,v)}catch{}}};
let cfg=null,role=null;
const err=(code,message)=>Object.assign(new Error(message||code),{code,message:message||code});
async function api(path,opt={}){
 const h={...(opt.headers||{})},t=store.get(TK);if(t)h.Authorization='Bearer '+t;
 let r;try{r=await fetch(path,{...opt,headers:h,credentials:'same-origin'})}catch{throw err('unavailable','Sin conexión con el servidor.')}
 if(r.status===401){store.set(TK,null);role=null;throw err('unauthorized','Sesión vencida.')}
 if(r.status===403)throw err('not_granted','No tiene permiso para editar.');
 if(r.status===413)throw err('too_large','El archivo es demasiado grande.');
 if(!r.ok){let m='';try{m=(await r.json()).detail||''}catch{}throw err(r.status===429?'rate_limited':'unavailable',String(m)||('Error '+r.status))}
 return r}
async function config(){if(!cfg){try{cfg=await(await fetch('/api/config',{credentials:'same-origin',headers:store.get(TK)?{Authorization:'Bearer '+store.get(TK)}:{}})).json()}catch{cfg={auth:false,ai:false,role:'edit',offline:true}}}return cfg}
function loginUI(msg){return new Promise(res=>{
 const d=document.createElement('div');d.style.cssText='position:fixed;inset:0;z-index:99;background:var(--bg,#eef2ef);display:flex;align-items:center;justify-content:center;padding:16px';
 d.innerHTML='<form style="background:var(--card,#fff);color:var(--fg,#17261f);border:1px solid var(--line,#c9d5ce);border-radius:12px;padding:20px;max-width:340px;width:100%;display:flex;flex-direction:column;gap:10px"><h2 style="margin:0;font-family:Georgia,serif">Raíces Familiares</h2><label style="display:flex;flex-direction:column;gap:4px">Contraseña de la familia<input id="rfpw" type="password" autocomplete="current-password" style="font:inherit;padding:8px;border:1px solid var(--line,#c9d5ce);border-radius:8px;background:var(--card,#fff);color:inherit"></label><div id="rfer" role="alert" style="color:#a32d2d;min-height:1.2em"></div><button class="p" style="font:inherit;padding:10px;border-radius:8px;border:0;background:#1f6b4f;color:#fff;cursor:pointer">Entrar</button></form>';
 document.body.appendChild(d);const f=d.querySelector('form'),er=d.querySelector('#rfer');er.textContent=msg||'';d.querySelector('#rfpw').focus();
 f.onsubmit=async e=>{e.preventDefault();er.textContent='';try{const r=await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'same-origin',body:JSON.stringify({password:d.querySelector('#rfpw').value})});
  if(r.status===429){er.textContent='Demasiados intentos. Espere un minuto.';return}if(!r.ok){er.textContent='Contraseña incorrecta.';return}
  const j=await r.json();store.set(TK,j.token);role=j.role;cfg=null;d.remove();res()}catch{er.textContent='No se pudo conectar con el servidor.'}}})}
let ensuring=null;
async function ensure(){const c=await config();if(c.offline||!c.auth||c.role)return;if(!ensuring)ensuring=loginUI().then(()=>config()).finally(()=>{ensuring=null});await ensuring}
window.rfLogout=async()=>{try{await fetch('/api/logout',{method:'POST',credentials:'same-origin'})}catch{}store.set(TK,null);location.reload()};

/* ---- db ---- */
const cacheKey=c=>'rf_cache_'+c,readCache=c=>{try{return JSON.parse(store.get(cacheKey(c)))||null}catch{return null}};
const meta=fc=>({fromCache:!!fc,hasPendingWrites:false});
const dsnap=(id,data)=>({id,exists:data!==undefined,data:()=>data,metadata:meta(false)});
const qsnap=(rows,fc)=>{const docs=rows.map(r=>({id:r.id,exists:true,data:()=>r.data,metadata:meta(fc)}));return{docs,size:docs.length,empty:!docs.length,docChanges:()=>[],metadata:meta(fc)}};
const listeners=new Set();let pollT=null;
const refreshAll=()=>listeners.forEach(f=>f());
function schedule(){if(!pollT)pollT=setInterval(()=>{if(!document.hidden)refreshAll()},6000)}
addEventListener('visibilitychange',()=>{if(!document.hidden)refreshAll()});addEventListener('online',refreshAll);
async function fetchCol(c){const r=await api('/api/db/'+encodeURIComponent(c));const rows=(await r.json()).docs;store.set(cacheKey(c),JSON.stringify(rows));return rows}
function query(col,o={}){return{
 where(f,op,v){return query(col,{...o,where:[...(o.where||[]),[f,op,v]]})},orderBy(f,dir='asc'){return query(col,{...o,order:[f,dir]})},limit(n){return query(col,{...o,limit:n})},
 async _rows(){let rows=await fetchCol(col);return this._apply(rows)},
 _apply(rows){const g=(r,f)=>r.data?.[f];const ops={'==':(a,b)=>a===b,'!=':(a,b)=>a!==b,'<':(a,b)=>a<b,'<=':(a,b)=>a<=b,'>':(a,b)=>a>b,'>=':(a,b)=>a>=b,'array-contains':(a,b)=>Array.isArray(a)&&a.includes(b)};
  for(const[f,op,v]of o.where||[])rows=rows.filter(r=>(ops[op]||ops['=='])(g(r,f),v));
  if(o.order){const[f,d]=o.order;rows=[...rows].sort((a,b)=>(g(a,f)>g(b,f)?1:g(a,f)<g(b,f)?-1:0)*(d==='desc'?-1:1))}
  if(o.limit)rows=rows.slice(0,o.limit);return rows},
 async get(){return qsnap(await this._rows(),false)},
 onSnapshot(next,error){let last='',dead=false;
  const run=async()=>{try{const rows=await fetchCol(col);if(dead)return;const k=JSON.stringify(rows);if(k===last)return;last=k;next(qsnap(this._apply(rows),false))}catch(e){if(dead)return;const c=readCache(col);if(c&&last===''){last='cache';next(qsnap(this._apply(c),true))}else if(e.code==='unauthorized'&&error)error({code:'not_granted',message:e.message})}};
  listeners.add(run);schedule();run();return()=>{dead=true;listeners.delete(run)}}}}
function docRef(col,id){return{id,path:col+'/'+id,
 async get(){try{const r=await api(`/api/db/${encodeURIComponent(col)}/${encodeURIComponent(id)}`);return dsnap(id,(await r.json()).data)}catch(e){if(e.code==='unavailable'&&/404/.test(e.message))return dsnap(id,undefined);throw e}},
 async set(data){await api(`/api/db/${encodeURIComponent(col)}/${encodeURIComponent(id)}`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});refreshAll()},
 async update(data){await api(`/api/db/${encodeURIComponent(col)}/${encodeURIComponent(id)}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});refreshAll()},
 async delete(){await api(`/api/db/${encodeURIComponent(col)}/${encodeURIComponent(id)}`,{method:'DELETE'});refreshAll()},
 onSnapshot(next,error){let dead=false,last='';const run=async()=>{try{const x=await this.get();if(dead)return;const k=JSON.stringify(x.data());if(k===last)return;last=k;next(x)}catch(e){if(!dead&&error)error({code:e.code,message:e.message})}};listeners.add(run);schedule();run();return()=>{dead=true;listeners.delete(run)}}}}
const uidn=()=>Date.now().toString(36)+Math.random().toString(36).slice(2,8);
const db={collection:c=>({...query(c),path:c,doc:id=>docRef(c,id||uidn()),async add(data){const id=uidn();await docRef(c,id).set(data);return docRef(c,id)}}),doc:p=>{const[c,i]=p.split('/');return docRef(c,i)}};

/* ---- assets ---- */
const assets={async upload(blob){const r=await api('/api/assets',{method:'POST',headers:{'Content-Type':blob.type||'application/octet-stream','X-Filename':encodeURIComponent(blob.name||'archivo')},body:blob});return r.json()},
 async list(){return{assets:[],usage:{files:0,bytes:0,maxFiles:0,maxBytes:0}}},async delete(){return{deleted:false}}};
const downloads={async save({filename,data}){const b=data instanceof Blob?data:new Blob([data]);const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download=filename;document.body.appendChild(a);a.click();setTimeout(()=>{URL.revokeObjectURL(a.href);a.remove()},4000);return{status:'saved'}}};

/* ---- IA (opcional, vía servidor) ---- */
const b64=b=>new Promise(r=>{const f=new FileReader();f.onload=()=>r(f.result.split(',')[1]);f.readAsDataURL(b)});
async function sample(input,opts={}){
 const messages=typeof input==='string'?[{role:'user',content:input}]:input;
 const imgs=opts.images?(opts.images instanceof Blob?[opts.images]:[...opts.images]):[];
 const body={messages,webSearch:!!opts.webSearch,images:await Promise.all(imgs.map(async b=>({media_type:b.type||'image/jpeg',data:await b64(b)})))};
 const r=await api('/api/ai',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const j=await r.json();
 return{text:j.text||'',truncated:false,sources:j.sources||[]}}
sample.json=async(input,opts)=>{const r=await sample(input,opts),t=r.text;const m=t.match(/[\[{][\s\S]*[\]}]/);if(!m)throw err('invalid_json','La respuesta no fue JSON.');try{return JSON.parse(m[0])}catch{throw err('invalid_json','La respuesta no fue JSON válido.')}};
sample.limits=async()=>({maxPromptBytes:200000,images:{maxCount:4,maxInputBytes:5000000,mediaTypes:['image/jpeg','image/png','image/webp']},webSearch:true});

window.rfApi=api;
window.claude={async use(name){
 try{await ensure()}catch{return null}const c=await config();
 if(name==='db')return db;if(name==='assets')return c.role==='view'?null:assets;if(name==='downloads')return downloads;if(name==='sample')return c.ai?sample:null;return null}};
if('serviceWorker' in navigator)addEventListener('load',()=>navigator.serviceWorker.register('/sw.js').catch(()=>{}));
})();
