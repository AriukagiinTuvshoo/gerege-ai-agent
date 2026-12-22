'use strict';
const el = id => document.getElementById(id);
const fbErrors=new Map(Object.entries({
  fb_access_denied:'Facebook зөвшөөрөл цуцлагдлаа. Хадгалсан мэдээлэл хэвээр байна.',
  fb_missing_permissions:'Page удирдах, мессеж унших эрхээ шалгаад Facebook-ээр дахин холбогдоно уу.',
  fb_no_pages:'Удирдах эрхтэй Page олдсонгүй. Facebook дээр Page-ийн бүрэн эрхээ шалгана уу.',
  fb_session_expired:'Page сонгох хугацаа дууссан. Facebook-ээр дахин холбогдоно уу.',
  fb_page_subscribe_failed:'Page-ийн webhook холбогдсонгүй. Meta тохиргоогоо шалгаад дахин оролдоно уу.',
  fb_page_already_connected:'Хуудас эсвэл дэлгүүр өөр холболттой байна. Одоогийн холболтыг өөрчилсөнгүй.',
  fb_exchange:'Facebook нэвтрэх кодыг баталгаажуулж чадсангүй. Дахин холбоно уу. Давтагдвал админ Meta аппын түлхүүр, буцах хаягийг шалгана.',
  fb_permissions:'Facebook-ийн зөвшөөрлийн мэдээлэл ирсэнгүй. Зөвшөөрлөө шалгаад дахин холбоно уу.',
  fb_accounts:'Facebook хуудасны жагсаалтыг уншиж чадсангүй. Удирдах эрхтэй хаягаар дахин оролдоорой.',
  fb_storage:'Хуудасны сонголтыг түр хадгалж чадсангүй. Админд мэдэгдэнэ үү.',
  fb_rate:'Meta хүсэлтийн хязгаарт хүрсэн байна. Түр хүлээгээд дахин оролдоорой.',
  fb_token_expired:'Facebook зөвшөөрөл хүчингүй болсон байна. Дахин холбогдоно уу.',
  fb_temp_error:'Facebook холболт түр тасарлаа. Дахин зөвшөөрөл өгч оролдоно уу.',
  fb_unavailable:'Facebook нэвтрэлт хараахан тохируулагдаагүй байна.'
}));
const fields = {name:'Барааны нэр',price:'Нэгж үнэ ₮',fee:'Хүргэлт ₮',free:'Үнэгүй хүргэлт эхлэх тоо',bulk:'Хямдрал эхлэх тоо',discount:'Хямдарсан нэгж үнэ ₮'};
let shop, selection, prefs;
function invalidate(){
  selection=null;
  el('order').disabled=true;
}
async function api(path, data) {
  const r = await fetch('/api/'+path, data ? {
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)
  } : {cache:'no-store'});
  const body = await r.json();
  if (r.status===401 && !data) return null;
  if (!r.ok) throw Error(fbErrors.get(body.detail)||body.detail || 'Дахин оролдоно уу.');
  return body;
}
function action(id, callback) {
  el(id).onclick = async () => {
    el('notice').dataset.good='no';el('notice').textContent = '';
    el(id).disabled = true;
    try { await callback(); }
    catch(e) {
      el('notice').textContent = e.message;
      el('notice').scrollIntoView({block:'nearest'});
    } finally { el(id).disabled=false; }
  };
}
function row(item={}) {
  const group=document.createElement('fieldset');
  for(const [key,text] of Object.entries(fields)){
    const label=document.createElement('label');
    label.textContent=text;
    const input=document.createElement('input');
    input.name=key;
    if(key!=='name'){input.type='number';input.min=key==='fee'?0:1;input.max=1000000000;}
    else input.maxLength=100;
    input.value=item[key]??'';
    input.required=['name','price'].includes(key);
    label.append(input);
    group.append(label);
  }
  const remove=document.createElement('button');
  remove.className='secondary';
  remove.textContent='Мөр хасах';
  remove.onclick=()=>{group.remove(); updateCount();};
  group.append(remove);
  el('rows').append(group); updateCount();
}
function options(){
  invalidate();
  el('product').replaceChildren(...shop.catalog.map(s=>new Option(s.name,s.name)));
  el('test').hidden=!shop.catalog.length;
  el('total').textContent='';
}
action('logout',async()=>{await api('logout',{});location.replace('/signup');});
action('start',async()=>{
  const name=el('business').value.trim()
  if(!name){el('business').focus();throw Error('Дэлгүүрийн нэрээ бичээрэй.')}
  await api('signup/workspace',{name})
  history.replaceState(null,'','/signup#settings')
  location.reload()
})
el('business').addEventListener('keydown',e=>{
  if(e.key==='Enter'&&!e.isComposing)el('start').click()
})
action('add',()=>row());
action('save',async()=>{
  const catalog=[];
  for(const g of el('rows').children){
    const item={};
    for(const i of g.querySelectorAll('input')){
      if(!i.reportValidity())return;
      item[i.name]=i.name==='name'?i.value.trim():i.value===''?null:i.valueAsNumber;
    }
    catalog.push(item);
  }
  const r=await api('catalog',{id:shop.id,revision:shop.revision,catalog});
  shop={...shop,catalog,revision:r.revision};
  options();
  el('warnings').textContent='';el('notice').textContent='Хадгалагдлаа.';
  el('notice').dataset.good='yes';history.replaceState(null,'','/signup#test');setupView();
});
let version=0;
el('test').oninput=()=>{invalidate();version++;el('total').textContent='';};
action('quote',async()=>{
  invalidate();const check=++version;
  const revision=shop.revision;
  el('total').textContent='';
  const r=await api('quote',{id:shop.id,revision,name:el('product').value,qty:el('qty').valueAsNumber});
  if(check!==version||revision!==shop.revision)return;
  if(r.total!==null){
    selection={name:el('product').value,qty:el('qty').valueAsNumber,id:shop.id,revision,idempotency_key:crypto.randomUUID()};
    el('order').disabled=false;
  }
  const money=n=>n.toLocaleString('en-US')+'₮';
  el('total').textContent='Бараа '+money(r.subtotal)+(r.total===null?' · Хүргэлт тодорхойгүй':' · Хүргэлт '+money(r.delivery)+' · Нийт '+money(r.total));
});
const returning=location.pathname==='/login'
const errorCode=new URLSearchParams(location.search).get('error')
function showWelcome(){
  el('pending').hidden=true
  el('welcome').hidden=false
  document.title=returning?'Gerege AI · Нэвтрэх':'Gerege AI · Бүртгүүлэх'
  el('headline').textContent=returning?'Эргээд тавтай морил!':'Хамтдаа эхэлье!'
  el('lead').textContent=returning?'Google хаягаараа дэлгүүрийн самбарт нэвтэрнэ үү.':'Дэлгүүрээ үүсгээд Facebook хуудсаа холбоорой. Үнийн асуултад тань Гэрэгэ хариулна.'
  el('googleText').textContent=returning?'Google-ээр нэвтрэх':'Google-ээр бүртгүүлэх'
  el('ask').textContent=returning?'Анх удаа орж байна уу?':'Бүртгэлтэй юу?'
  el('alternate').textContent=returning?'Бүртгүүлэх':'Нэвтрэх'
  el('alternate').href=returning?'/signup':'/login'
}
el('login').addEventListener('click',()=>{
  try{sessionStorage.setItem('geregeLogin',returning?'login':'signup')}catch{}
})
api('signup/me').then(data=>{
  el('pending').hidden=true
  if(!data){
    showWelcome()
    api('signup/providers').then(status=>{
      if(status?.google){
        el('login').hidden=false;
        if(errorCode)el('notice').textContent=new Map([
          ['google_config','Google клиентийн тохиргоог админ шалгах шаардлагатай.'],
          ['google_token','Google нэвтрэх кодыг баталгаажуулж чадсангүй. Дахин нэвтэрнэ үү.'],
          ['google_profile','Google хаягийг баталгаажуулж чадсангүй. Дахин нэвтэрнэ үү.'],
          ['google_pilot','Энэ Google хаяг туршилтын жагсаалтад байхгүй байна. Зөвшөөрсөн хаягаа сонгоно уу.'],
          ['google_session','Нэвтрэлтийг хадгалж чадсангүй. Админд мэдэгдэнэ үү.'],
          ['google_service','Нэвтрэх үйлчилгээ түр саатлаа. Түр хүлээгээд дахин нэвтэрнэ үү.']
        ]).get(new URLSearchParams(location.search).get('error'))||'Google нэвтрэлт дууссангүй. Дахин нэвтэрнэ үү.';
      }else el('notice').textContent='Туршилтын орчин. Google нэвтрэлт хараахан тохируулагдаагүй байна.';
    }).catch(notify);
    return;
  }
  el('logout').hidden=false;
  shop=data.shop;
  let fromLogin=false
  try{fromLogin=sessionStorage.getItem('geregeLogin')==='login';sessionStorage.removeItem('geregeLogin')}catch{}
  if(!shop){document.title='Gerege AI · Дэлгүүр үүсгэх';el('create').hidden=false;return}
  if((returning||fromLogin)&&!location.hash&&!location.search){location.replace('/dashboard');return}
  document.body.classList.remove('entry')
  document.title='Gerege AI · Дэлгүүрийн тохиргоо'
  el('workspace').hidden=false
  el('steps').hidden=false
  el('trial').hidden=false
  el('open-dashboard').hidden=false;
  el('catalog').hidden=false;
  el('ops').hidden=false;
  api('assistant').then(showPrefs).catch(notify);
  const oauthError=fbErrors.get(new URLSearchParams(location.search).get('error'));
  if(oauthError)notify(new Error(oauthError));
  refresh().catch(notify);
  el('title').textContent=shop.name;
  shop.catalog.length?shop.catalog.forEach(row):row();
  options();
  if(location.hash==='#test' && !shop.catalog.length){
    el('notice').textContent='Захиалга үүсгэхийн өмнө бараа, үнээ хадгална уу.'
    el('post').focus()
  }
  setupView();
}).catch(()=>{el('pending').hidden=true;el('notice').textContent='Холболтоо шалгаад хуудсаа дахин ачаална уу.';});
function notify(err){el('notice').textContent=err.message;el('notice').scrollIntoView({block:'nearest'});}
function lines(id,items){
  el(id).replaceChildren();
  for(const text of items){
    const p=document.createElement('p');
    p.textContent=text;
    el(id).append(p);
  }
}
async function refresh(){
  const fb=await api('signup/facebook/status')
  if(!fb)throw Error('Дахин нэвтэрнэ үү.')
  paired=!!fb.facebook_id;updateSteps();
  el('state').textContent=fb.page_name||(fb.enabled?'Холбогдоогүй':'Тохиргоо дутуу байна.');
  el('connect').hidden=!fb.enabled; if(paired)el('connect').textContent='Facebook эрх шинэчлэх';
  if(new URLSearchParams(location.search).get('step')==='facebook'){
    const {pages}=await api('signup/facebook/pages');
    el('pages').replaceChildren(new Option('Хуудсаа сонгоно уу',''),...pages.map(p=>new Option(p.name+' · '+p.id,p.id)));
    el('link').disabled=true;
    el('pages').onchange=()=>{el('link').disabled=!el('pages').value;};
    el('choose').hidden=!pages.length;
    if(pages.length){el('connect').hidden=true;el('pages').focus();}
  }
  const [{orders},{messages}]=await Promise.all([api('orders'),api('inbox')])
  const stats=await api('analytics/orders');
  el('summary').textContent='Баталгаажсан орлого '+stats.paid_mnt+'₮';
  const names={pending:'Төлбөр хүлээгдэж байна',paid:'Баталгаажсан',cancelled:'Цуцлагдсан',invoiced:'Нэхэмжилсэн',review:'Шалгах',creating:'Үүсгэж байна'};
  lines('list',orders.map(o=>o.name+' × '+o.qty+' · '+o.amount.toLocaleString('en-US')+'₮ · '+(names[o.status]||'Шалгах')));
  lines('inbox',messages.length?messages.map(m=>m.text):['Зурвас алга.']);

}
action('preview',async()=>{
  const p=await api('knowledge/auto-onboard',{preview:true,raw_text:el('post').value});
  if(p.revision!==shop.revision)throw Error('Каталог өөрчлөгдсөн. Дахин ачаална уу.');
  if(!p.catalog.length)throw Error('Барааны нэр болон үнийг шалгана уу.');
  if(!el('rows').querySelector('input[name=name]')?.value && el('rows').children.length===1)el('rows').replaceChildren();
  p.catalog.forEach(row);
  el('warnings').textContent=p.warnings.map(w=>w.item+' · '+w.message).join(' ')||'Нөхцөлөө шалгаад хадгална уу.';
  for(const w of p.warnings){
    for(const option of w.options||[]){
      const button=document.createElement('button');
      button.className='secondary';
      button.textContent=w.item+' · '+option.value.toLocaleString('en-US')+(option.field==='price'?'₮':' ширхэгээс');
      button.onclick=()=>{
        const target=Array.from(el('rows').children).findLast(g=>g.querySelector('[name=name]').value===w.item);
        if(target&&['price','bulk','free'].includes(option.field)){
          const i=target.querySelector('[name='+option.field+']');
          i.value=option.value;i.focus();
        }
      };
      el('warnings').append(button);
    }
  }
  el('post').value='';
});
const thread=crypto.randomUUID();
action('send',async()=>{
 const r=await api('chat',{sender_id:thread,message:el('msg').value})
 el('answer').textContent=r.reply
 el('engine').textContent=r.source==='ai'?'Workers AI · асуултын төрөл':'Каталог ба дүрэм'
 updateSteps()
});
action('reset',async()=>{await api('chat/resume',{sender_id:thread});el('msg').value=el('answer').textContent=el('engine').textContent='';updateSteps();});
action('refresh',refresh);
action('link',async()=>{
  if(!el('pages').value)throw Error('Хуудсаа сонгоно уу.');
  try{await api('signup/facebook/connect',{page_id:el('pages').value});}
  catch(e){el('choose').hidden=true;el('connect').hidden=false;throw e;}
  location.replace('/signup#settings');
});
el('order').onclick=async()=>{
  if(!selection)return;
  el('order').disabled=true;
  try{await api('orders',selection);invalidate();await refresh();}
  catch(e){el('order').disabled=!selection;notify(e);}
};

function showPrefs(value){
  prefs=value;
  el('tone').value=prefs.tone;
  el('emoji').checked=!!prefs.emoji;
  el('model').disabled=!prefs.available
  el('model').checked=!!prefs.enabled&&prefs.available
  el('aiStatus').textContent=prefs.available?(prefs.enabled?'AI идэвхтэй':'AI ашиглах боломжтой'):'Каталогийн дүрмээр хариулна.'
  updateSteps()
}
action('prefs',async()=>{
  if(!prefs)throw Error('Тохиргоог уншиж чадсангүй.');
  showPrefs(await api('assistant',{revision:prefs.revision,tone:el('tone').value,emoji:el('emoji').checked,enabled:el('model').checked&&prefs.available}));
  el('notice').dataset.good='yes';notify(new Error('Тохиргоо хадгалагдлаа.'));
});

function updateCount(){
  const n=Array.from(el('rows').querySelectorAll('[name=name]')).filter(i=>i.value.trim()).length;
  el('count').textContent=shop.name+' · '+n+' бараа';
}
el('rows').addEventListener('input',updateCount);
action('paste',async()=>{
  let value;
  try { value=await navigator.clipboard.readText(); }
  catch {el('post').focus();throw Error('Талбар дээр удаан дараад гараар буулгана уу.');}
  if(!value||value.length>12000)throw Error('1–12,000 тэмдэгттэй пост буулгана уу.');
  el('post').value=value;
  el('post').focus();
});
const quickLinks=Array.from(el('quick').querySelectorAll('a'));
function markSection(){
  const visible=quickLinks.map(a=>({a,box:el(a.hash.slice(1)).getBoundingClientRect()})).filter(x=>x.box.bottom>0&&x.box.top<innerHeight-64);
  const chosen=visible.find(x=>x.a.hash===location.hash)||visible.sort((x,y)=>Math.abs(x.box.top)-Math.abs(y.box.top))[0];
  for(const a of quickLinks){
    if(a===chosen?.a)a.setAttribute('aria-current','location');
    else a.removeAttribute('aria-current');
  }
}
window.addEventListener('hashchange',markSection);
window.addEventListener('scroll',markSection,{passive:true});

const fbMode=errorCode?.startsWith('fb_')||new URLSearchParams(location.search).get('step')==='facebook'
let paired=false
function updateSteps(){
 const flags=[!!shop?.catalog?.length,!!prefs?.revision,paired,!!el('answer').textContent]
 const n=flags.filter(Boolean).length
 el('bar').style.width=(n+1)*20+'%'
 el('progressLabel').textContent='ЭХЛЭЛ · '+(n+1)+'/5 БЭЛЭН'
 document.querySelectorAll('#steps a').forEach((a,i)=>{
   a.classList.toggle('done',flags[i])
   a.querySelector('i').textContent=flags[i]?'✓':i+1
 })
}
function setupView(){
 if(!shop)return
 const groups={catalog:['catalog'],ai:['ai'],settings:['settings'],chat:['chat','test','orders','payments']}
 const key=location.hash.slice(1)
 const group=Object.keys(groups).find(k=>groups[k].includes(key))||(fbMode?'settings':'catalog')
 for(const [id,sections] of Object.entries(groups)){
   for(const section of sections)el(section).hidden=id!==group||(section==='test'&&!shop.catalog.length)
 }
 document.querySelectorAll('#steps a').forEach(a=>{
   if(a.hash==='#'+group)a.setAttribute('aria-current','step')
   else a.removeAttribute('aria-current')
 })
 el('guide').textContent={catalog:'Пост оруулаад бараа, үнэ, хүргэлтийн нөхцөлөө шалгаарай.',ai:'Хэрэглэгчтэй тань ямар өнгө аясаар ярихыг сонгоорой.',settings:'Хариу өгөх Facebook хуудсаа сонгоорой.',chat:'Худалдан авагч шиг асуугаад хариуг нь шалгаарай.'}[group]
 if(fbMode&&group!=='settings'&&el('notice').dataset.good!=='yes')el('notice').textContent=''
 updateSteps()
 if(key&&groups[group].includes(key)&&!el(key).hidden)el(key).scrollIntoView({block:'start'})
 markSection()
}
window.addEventListener('hashchange',setupView)
el('sample').onclick=()=>{
 if(el('post').value.trim()){el('post').focus();return}
 el('post').value='Модтой багц — 25,000₮\nЗурагтай шоколад — 15,000₮\nVIP Монита — 38,000₮ (Хүргэлт үнэгүй)'
 el('post').focus()
}
