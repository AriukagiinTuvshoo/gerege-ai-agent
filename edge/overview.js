const geregeOverview=(()=>{
const host=document.getElementById('overview-a')
const root=host.attachShadow({mode:'open'})
const paths=[
'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
'M21 11a9 8 0 0 1-12 7.55L3 21l1.55-5.5A9 8 0 1 1 21 11M8 10h8m-8 4h5',
'M5 6h14l2 15H3L5 6M9 9V5a3 3 0 0 1 6 0v4',
'M3 7l9-5 9 5v10l-9 5-9-5z M3 7l9 5 9-5M12 12v10M7 5l9 5',
'M10 3Q10 12 2 13Q10 14 10 22Q11 14 19 13Q11 12 10 3M19 2v6m-3-3h6',
'M3 6h5m4 0h9M3 18h10m4 0h4M3 12h13m4 0h1 M8 4h4v4H8zM13 16h4v4h-4zM16 10h4v4h-4z',
'M12 5v14M5 12h14','M5 12h14M13 6l6 6-6 6','M6 6l12 12M6 18L18 6','M4 4h16a2 2 0 0 1 2 2v10H2V6a2 2 0 0 1 2-2M12 16v4M7 20h10','M7 2h10q2 0 2 2v16q0 2-2 2H7q-2 0-2-2V4q0-2 2-2M11 19h2','M4 12l5 5L20 6','M3 10l18-7-7 18-3-8zM11 13L21 3','M19 12H5l6-6m-6 6 6 6','M3 6h18M3 12h18M3 18h18','M3 5h18v14H3zM3 10h18M7 15h3','M3 3h18v15H3z M16 14h7v8h-7z','M5 5h14l1 15H4z M8 3v4M16 3v4M5 10h14']
const I=(i,n=19)=>'<svg width="'+n+'" height="'+n+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+paths[i]+'"/></svg>'
const mark='<svg viewBox="0 0 40 40" width="35" height="35"><rect width="40" height="40" rx="12" fill="var(--accent)"/><path d="M27 13a10 10 0 1 0 2 8H19m1 0 4 4" stroke="var(--on)" stroke-width="3.7" fill="none" stroke-linejoin="round" stroke-linecap="round"/></svg>'

function btn(label,cmd,cls='',icon=-1,title=''){return '<button class="'+cls+'" data-act="'+cmd+'" '+(title?'aria-label="'+title+'" title="'+title+'"':'')+'>'+(icon<0?'':I(icon))+label+'</button>'}
const topbar=()=>'<div class="logo">'+mark+'<span class="brandname">Gerege <i>AI</i></span></div>'

const menu=[
 ['home','Тойм',0],['inbox','Чат',1],['leads','Захиалга',2],['fintech','Төлбөр',15],
 ['knowledge','Бараа ба үнэ',3],['simulator','AI турших',4],['setup','Холболт',5]
]
const money=x=>x.toLocaleString('en-US')+'₮'
const escapeText=value=>{const span=document.createElement('span');span.textContent=value;return span.innerHTML}
const nav=mobile=>'<nav class="'+(mobile?'bottom':'')+'">'+menu.filter(([key])=>(['home','setup'].includes(key)||canOpenTab(key))&&(!mobile||!['knowledge','fintech'].includes(key))).map(([key,label,icon])=>btn(mobile&&key==='simulator'?'AI':label,key,key==='home'?(mobile?'active':'selected'):'',icon)).join('')+'</nav>'
let generation=0,days=7,cache
function plot(d){
 const values=d.daily.slice(-days),max=Math.max(1,...values)
 const points=values.map((x,i)=>[25+i*495/(days-1),169-145*x/max])
 const line=points.map(([x,y],i)=>i?'L'+x+' '+y:'M'+x+' '+y).join(' ')
 const date=i=>new Date((d.start+i*86400+8*3600)*1000).toISOString().slice(5,10).replace('-','/')
 return '<section class="panel"><div class="between"><h2>Борлуулалт</h2>'+btn(days+' хоног ⌄','period','outline')+'</div><svg class="chart" viewBox="0 0 550 212" role="img" aria-label="Төлсөн дүн '+money(values.reduce((a,b)=>a+b,0))+'"><defs><linearGradient id="area" x2="0" y2="1"><stop stop-color="#417bff" stop-opacity=".35"/><stop offset="1" stop-color="#417bff" stop-opacity=".02"/></linearGradient></defs>'+[24,72,120,169].map(y=>'<path d="M25 '+y+'h495" stroke="#d8dfed" stroke-dasharray="4 4"/>').join('')+'<path d="'+line+'V169H25Z" fill="url(#area)"/><path d="'+line+'" stroke="#2756d9" stroke-width="4" stroke-linejoin="round" fill="none"/>'+points.map(([x,y],i)=>'<circle cx="'+x+'" cy="'+y+'" r="5" fill="white" stroke="#2756d9" stroke-width="3"><title>'+date(i+14-days)+' · '+money(values[i])+'</title></circle>'+(days===7||i%2?'<text x="'+x+'" y="202" text-anchor="middle" font-size="16" fill="#586782">'+date(i+14-days)+'</text>':'')).join('')+'</svg><small>'+days+' хоногийн төлсөн дүн · '+money(values.reduce((a,b)=>a+b,0))+'</small></section>'
}
function content(d){
 const metrics=['Өнөөдрийн орлого','Өнөөдрийн захиалга','Идэвхтэй чат'].map((label,i)=>btn('<div class="between"><small>'+label+'</small>'+I([15,2,1][i])+'</div><strong>'+[money(d.daily[13]),d.today,d.chats][i]+'</strong>', ['fintech','leads','inbox'][i],'panel metric')).join('')
 const tasks=[['Төлбөр шалгах',d.waiting+' захиалга','fintech',15,'#fff0d2','#995200'],['Операторын чат',d.manual+' харилцан яриа','inbox',1,'#ebe5ff','#64429d'],['Facebook Page',d.connected?'Холбогдсон':'Хуудас холбох','setup',5,'#dcf5eb','#12624a']]
 const actions=tasks.map(([t,n,key,icon,bg,col])=>btn('<span class="avatar square" style="background:'+bg+';color:'+col+'">'+I(icon)+'</span><span class="grow">'+t+'<small>'+n+'</small></span>'+I(7,16),key,'task')).join('')
 const statuses={paid:'Төлсөн',pending:'Хүлээгдэж буй',creating:'Үүсгэж байна',invoiced:'Нэхэмжилсэн',review:'Шалгах',cancelled:'Цуцалсан'}
 const recent=d.latest.map(x=>btn('<span class="avatar square">'+I(2)+'</span><span class="grow">'+escapeText(x.name)+'<small>'+x.qty+' ширхэг</small></span><span class="price">'+money(x.amount)+'</span><span class="status"><span class="pill '+(x.status==='paid'?'success':'waiting')+'">'+(statuses[x.status]||'Шалгах')+'</span></span>','leads','order')).join('')
 return '<div class="metrics">'+metrics+'</div><div class="split">'+plot(d)+'<section class="panel"><h2>Анхаарах зүйлс</h2>'+actions+'</section></div><section class="panel"><div class="between"><h2>Сүүлийн захиалга</h2>'+btn('Бүгд →','leads','link')+'</div>'+(recent||'<p class="sub">Захиалга орж ирэхэд энд харагдана.</p>')+'</section>'
}
function draw(d){
 root.innerHTML='<style>'+document.getElementById('theme-a').textContent+'</style><div class="app A"><aside class="side">'+topbar()+nav(false)+'<footer>'+btn('Гарах','logout','outline',13)+'</footer></aside><main><header class="top between"><div class="row"><span class="avatar square">'+I(2)+'</span><b>'+escapeText(currentUser.page_name)+'</b></div><div class="row">'+btn('Багц','billing','pill',15)+btn('','setup','icon',5,'Холболт ба тохиргоо')+'</div></header><section class="content stack"><div class="between heading"><div><h1>Сайн байна уу!</h1><p class="sub">Өнөөдрийн тойм · Улаанбаатар</p></div>'+btn('Захиалга','order','primary',6)+'</div>'+ '<div class="row" style="flex-wrap:wrap">'+btn('Автомат хариулт','automation','outline',4)+btn('Мэдлэг оруулах','imports','outline',3)+'</div>'+(d?content(d):'<p role="status">Тоймыг уншиж байна…</p>')+'<div class="between">'+btn('Шинэчлэх','home','link')+btn('Гарах','logout','link')+'</div></section></main>'+nav(true)+'</div>'
}
function hide(){generation++;host.hidden=true;document.body.classList.remove('overview-visible');root.replaceChildren();cache=null}
async function open(){
 if(!currentUser||!canOpenTab('simulator'))return
 const seq=++generation
 host.hidden=false;document.body.classList.add('overview-visible');cache=null;draw(null);window.scrollTo(0,0)
 try{
   const res=await fetch('/api/overview?page_id='+encodeURIComponent(currentUser.page_id),{cache:'no-store'})
   if(seq!==generation)return
   if(res.status===401){location.replace('/signup');return}
   if(!res.ok)throw Error()
   const data=await res.json()
   if(seq===generation){cache=data;draw(cache)}
 }catch{if(seq===generation)root.querySelector('[role=status]').textContent='Тойм ачаалж чадсангүй. Шинэчлэх товчийг дарна уу.'}
}
root.addEventListener('click',e=>{
 const key=e.target.closest('button')?.dataset.act
 if(!key)return
 if(key==='automation'||key==='imports')return location.assign('/'+key)
 if(key==='home')return open()
 if(key==='period'&&cache){days=days===7?14:7;return draw(cache)}
 if(key==='logout'){hide();return handleLogout()}
 if(key==='billing'||key==='setup'||key==='order'){location.assign({billing:'/billing',setup:'/signup#settings',order:'/signup#test'}[key]);return}
 if(canOpenTab(key)){switchTab(key);window.scrollTo(0,0)}
})
return {open,hide}
})()
