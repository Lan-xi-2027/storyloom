const app = document.querySelector('#app');
const toast = document.querySelector('#toast');
const escapeHtml = (value) => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function notify(message){ toast.textContent = message; setTimeout(() => { toast.textContent = ''; }, 5000); }
async function api(path, options={}) {
  const response = await fetch(path, {headers:{'Content-Type':'application/json',...(options.headers||{})},...options});
  if (!response.ok) { const body = await response.json().catch(()=>({})); throw new Error(typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)); }
  return response.json();
}
async function setupPage(){
  app.innerHTML = `<h1>Welcome to StoryLoom</h1><p>Set up your local workbench. Secrets are read from environment variables, never written to config.toml.</p><form id="setup" class="card"><label>Interface language<select name="language"><option value="auto">Auto</option><option value="zh-CN">简体中文</option><option value="en-US">English</option></select></label><label>LLM provider<select name="provider"><option value="openai_compatible">OpenAI compatible</option><option value="anthropic">Anthropic</option></select></label><label>Base URL<input name="base_url" required placeholder="http://127.0.0.1:1234"></label><label>Chat path (OpenAI compatible)<input name="chat_path" placeholder="/v1/chat/completions"></label><label>Model<input name="model" required></label><label>API key environment variable<input name="api_key_env" value="STORYLOOM_LLM_API_KEY"></label><p>Set that variable in .env or your shell before testing a service that requires authentication.</p><button type="button" id="test">Test connection</button> <button class="primary">Save and start</button></form>`;
  const form = document.querySelector('#setup');
  const payload = () => ({app:{language:form.language.value},llm:{provider:form.provider.value,base_url:form.base_url.value,chat_path:form.chat_path.value,model:form.model.value,api_key_env:form.api_key_env.value},image:{provider:'none'},promptlab:{}});
  document.querySelector('#test').onclick = async()=>{try{await api('/api/setup/test/llm',{method:'POST',body:JSON.stringify(payload())});notify('Connection successful.')}catch(e){notify(e.message)}};
  form.onsubmit = async event=>{event.preventDefault();try{await api('/api/setup',{method:'POST',body:JSON.stringify(payload())});location.reload();}catch(e){notify(e.message)}};
}
async function home(){
  document.querySelector('#navigation').innerHTML = '<a href="#articles">Articles</a><a href="#writing">AI writing</a><a href="#settings">Settings</a>';
  const data = await api('/api/articles');
  app.innerHTML = `<h1>Your local writing workbench</h1><div class="card"><h2>Articles</h2>${data.items.map(item=>`<article><h3>${escapeHtml(item.title)}</h3><p>${escapeHtml(item.excerpt)}</p></article>`).join('')||'<p>No articles yet.</p>'}</div><div class="card"><h2>AI writing</h2><textarea id="source" placeholder="Paste a passage">The old station was quiet.</textarea><input id="instruction" placeholder="Optional instruction"><button id="generate" class="primary">Continue</button> <button id="cancel" disabled>Stop</button><pre id="output"></pre></div>`;
  const generate=document.querySelector('#generate'),cancel=document.querySelector('#cancel'),output=document.querySelector('#output');let controller;
  generate.onclick=async()=>{controller=new AbortController();generate.disabled=true;cancel.disabled=false;output.textContent='';try{const response=await fetch('/api/writing/generate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:document.querySelector('#source').value,instruction:document.querySelector('#instruction').value}),signal:controller.signal});const reader=response.body.getReader(),decoder=new TextDecoder();let buffer='';while(true){const {done,value}=await reader.read();if(done)break;buffer+=decoder.decode(value,{stream:true});const events=buffer.split('\n\n');buffer=events.pop();for(const event of events){const line=event.split('\n').find(x=>x.startsWith('data:'));if(line){const data=JSON.parse(line.slice(5));if(data.text)output.textContent+=data.text;if(data.message)notify(data.message)}}}}catch(e){if(e.name!=='AbortError')notify(e.message)}finally{generate.disabled=false;cancel.disabled=true}};
  cancel.onclick=()=>{controller?.abort();generate.disabled=false;cancel.disabled=true};
}
const status = await api('/api/setup/status');
if (!status.configured) await setupPage(); else await home();
