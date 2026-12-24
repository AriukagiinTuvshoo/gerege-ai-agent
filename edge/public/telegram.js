const el=id=>document.getElementById(id)
let shop
async function request(action,data={}){
  const r=await fetch('/api/telegram',action?{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({action,id:shop,...data})}:{cache:'no-store'})
  if(r.status===401)el('login').hidden=false
  const body=await r.json()
  if(!r.ok)throw Error(body.detail||'Холболтыг дахин шалгана уу.')
  return body
}
async function busy(task){
  el('notice').textContent=''
  const buttons=document.querySelectorAll('button')
  buttons.forEach(b=>b.disabled=true)
  try{await task()}catch(e){el('notice').textContent=e.message||'Үйлдэл амжилтгүй боллоо.';el('notice').scrollIntoView()}
  finally{buttons.forEach(b=>b.disabled=false)}
}
async function refresh(){
  const status=await request()
  shop=status.shop
  el('settings').hidden=false
  el('shop').textContent=status.name
  el('linked').hidden=!status.bot
  el('connect').hidden=status.state==='active'
  el('health').textContent=''
  el('state').textContent=(status.bot?'@'+status.bot+' · ':'')+
    ({active:'Холбогдсон',off:'Холбоогүй',paused:'Холболт тасарсан. Токеноо дахин оруулна уу.',setting:'Холболт хүлээгдэж байна. Нэг минутын дараа дахин шалгана уу.'})[status.state]
  if(status.bot)el('open').href='https://t.me/'+status.bot
  const delivery={sent:'Илгээсэн',unknown:'Хүргэлт тодорхойгүй. Давтан илгээхээс өмнө шалгана уу.',reserved:'Илгээж байна',held:'Оператор шалгана',failed:'Алдаа гарсан. Оператор шалгана.'}
  el('last').textContent=status.last?'Сүүлийн хариу · '+delivery[status.last.status]+' · '+new Date(status.last.updated*1000).toLocaleString('mn-MN'):'Одоогоор мессеж ирээгүй.'
}
el('connect').onsubmit=e=>{
  e.preventDefault()
  const token=el('token').value.trim(),confirm=el('confirm').checked
  el('connect').reset()
  busy(async()=>{await request('connect',{token,confirm});await refresh()})
}
el('check').onclick=()=>busy(async()=>{
  const r=await request('check')
  el('health').textContent=r.connected?'Webhook хэвийн. Хүлээгдэж буй мессеж '+r.pending:'Webhook идэвхгүй байна. Салгаад дахин холбоно уу.'
})
el('disconnect').onclick=()=>{
  if(confirm('Энэ дэлгүүрийн Telegram ботын автомат хариуг зогсоож, холболтыг салгах уу?'))
    busy(async()=>{await request('disconnect',{confirm:true});await refresh()})
}
el('preview').onsubmit=e=>{
  e.preventDefault()
  el('result').hidden=true
  busy(async()=>{
    el('result').textContent=(await request('preview',{text:el('question').value})).reply
    el('result').hidden=false
  })
}
busy(refresh)
