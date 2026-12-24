'use strict'
const $=id=>document.getElementById(id)
const dialog=document.querySelector('dialog')
const add=(parent,tag,text='')=>{
  const el=document.createElement(tag)
  el.textContent=text
  parent.append(el)
  return el
}
async function api(action='',body){
  const res=await fetch('/api/operator'+action,body
    ? {method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body)}
    : {cache:'no-store'})
  const data=await res.json()
  if(!res.ok)throw Error(data.detail||'Хүсэлт амжилтгүй боллоо.')
  return data
}
const fmt=ts=>ts?new Date(ts*1000).toLocaleString('mn-MN',{timeZone:'Asia/Ulaanbaatar'}):'бүртгэгдээгүй'
let pending=null
function thread(data,item){
  const card=add($('list'),'article')
  card.className='panel'
  const header=add(card,'div')
  header.className='row'
  const title='Яриа · …'+item.sender.slice(-5)
  add(header,'h2',title)
  add(header,'time',fmt(item.created))
  add(card,'p',item.text).className='bubble'
  if(item.status){
    add(card,'p',item.status==='sent'?'✓ Messenger хүлээн авсан':'Илгээлт баталгаажаагүй. Messenger-ээс шалгана уу.')
    if(item.content)add(card,'p',item.content)
    return
  }
  const details={shop_id:data.id,page:data.page,revision:data.revision,mid:item.mid}
  const label=add(card,'label','Хариу')
  const input=add(label,'textarea')
  input.maxLength=2000
  input.rows=3
  input.placeholder='Хариу бичих эсвэл ноорог үүсгэх'
  const actions=add(card,'div')
  actions.className='actions'
  const draft=add(actions,'button','Ноорог үүсгэх')
  const review=add(actions,'button','Хянах →')
  review.className='primary'
  const status=add(card,'p')
  status.setAttribute('role','status')
  function refresh(){review.disabled=!!data.blocked||!input.value.trim()||input.disabled}
  refresh()
  input.oninput=refresh
  draft.onclick=async()=>{
    if(input.value.trim()&&!confirm('Одоогийн хариуг нооргоор солих уу?'))return
    input.disabled=draft.disabled=true
    refresh()
    status.textContent='Ноорог бэлдэж байна…'
    try{
      const result=await api('',details)
      if(result.draft)input.value=result.draft
      status.textContent={catalog:'Каталог, дэлгүүрийн мэдээлэл',ai:'AI ангилал',template:'Загвар хариу',manual:'Энэ асуултад өөрөө хариулна уу.'}[result.source]
    }catch(e){status.textContent=e.message}
    finally{input.disabled=draft.disabled=false;refresh()}
  }
  review.onclick=()=>{
    if(review.disabled)return
    pending={details:{...details,text:input.value.trim(),approved:true},status,actions,input,review,draft}
    $('target').textContent=data.label+' · '+title+' · '+item.text.slice(0,120)
    $('outgoing').textContent=pending.details.text
    dialog.showModal()
  }
}
$('cancel').onclick=()=>dialog.close()
dialog.onclose=()=>{pending=null}
$('send').onclick=async()=>{
  if(!pending)return
  const job=pending
  pending=null
  dialog.close()
  job.review.disabled=job.input.disabled=job.draft.disabled=$('reload').disabled=true
  job.status.textContent='Илгээж байна…'
  try{
    await api('/approve',job.details)
    job.actions.remove()
    job.status.textContent='✓ Messenger хүлээн авсан'
  }catch(e){job.status.textContent=e.message+' Илгээхээс өмнө төлөвийг шинэчилнэ үү.'}
  finally{$('reload').disabled=false}
}
async function load(){
  if(document.querySelector('textarea:not(:disabled)')&&Array.from(document.querySelectorAll('textarea:not(:disabled)')).some(t=>t.value)&&!confirm('Хадгалаагүй нооргийг устгаад дахин унших уу?'))return
  $('reload').disabled=true
  $('notice').textContent='Мессеж уншиж байна…'
  $('page').hidden=true
  $('list').replaceChildren()
  try{
    const data=await api()
    $('shop').textContent=data.shop
    $('notice').textContent=data.blocked
    $('title').textContent=data.label||'Facebook холбогдоогүй'
    const check=data.status==='app_ready'&&data.feed&&data.messages&&data.checked>=Date.now()/1000-86400?'Бүртгэл зөв':'Шалгах шаардлагатай'
    $('status').textContent=data.page?check+' · Шалгасан '+fmt(data.checked)+' · Сүүлийн коммент '+fmt(data.lastComment)+' · Мессеж '+fmt(data.lastMessage):''
    $('page').hidden=false
    if(!data.threads.length)add($('list'),'p','Хариулах яриа алга.')
    for(const item of data.threads)thread(data,item)
  }catch(e){$('notice').textContent=e.message}
  finally{$('reload').disabled=false}
}
$('reload').onclick=load
load()
