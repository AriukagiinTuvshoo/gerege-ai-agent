const $=id=>document.getElementById(id)
const money=n=>n.toLocaleString('en-US')+'₮'
const names=['Захиалга','Харилцагч','Ажилтан','Үлдэгдэл']
const payment={pending:'Төлбөр хүлээж буй',paid:'Төлсөн',invoiced:'Нэхэмжилсэн',creating:'Нэхэмжлэл үүсгэж буй',cancelled:'Цуцалсан',review:'Шалгах'}
const stages={'шинэ':'Шинэ',contacted:'Холбогдсон',in_progress:'Бэлтгэж буй',closed:'Дууссан'}
let state,tab=0,page=0,busy=false
const content=$('content')
function el(parent,type,text='',cls=''){
 const node=document.createElement(type)
 node.className=cls
 node.textContent=text
 parent.append(node)
 return node
}
function button(parent,title,fn,cls=''){
 const node=el(parent,'button',title,cls)
 node.type=fn?'button':'submit'
 if(fn)node.onclick=fn
 return node
}
function input(f,label,value=''){
 const field=el(el(f,'label',label),'input')
 field.value=value
 field.maxLength=100
 return field
}
function choose(f,label,items,value){
 const select=el(el(f,'label',label),'select')
 for(const [id,name] of items)select.add(new Option(name,id))
 select.value=value||''
 return select
}
function notice(message,error=false){
 $('notice').textContent=message
 $('notice').className=error?'error':''
}
async function api(path,body){
 const r=await fetch('/api/'+path,body?{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body)}:{cache:'no-store'})
 const data=await r.json().catch(()=>({}))
 if(r.status===401)location.replace('/login')
 if(!r.ok)throw Error(data.detail||'Үйлчилгээ түр саатлаа.')
 return data
}
async function run(fn){
 if(busy)return
 busy=true
 $('desk').inert=true
 $('refresh').disabled=true
 try{await fn()}catch(e){notice(e.message==='Failed to fetch'?'Сүлжээгээ шалгаад дахин оролдоно уу.':e.message,true);$('notice').scrollIntoView({block:'nearest'})}
 finally{$('desk').inert=false;$('refresh').disabled=false;busy=false}
}
async function load(message=''){
 const [current,prefs]=await Promise.all([api('commerce?page='+page),api('assistant')])
 state=current
 const fields=$('prefs').elements
 fields.tone.value=prefs.tone
 fields.emoji.checked=!!prefs.emoji
 fields.enabled.disabled=!prefs.available
 fields.enabled.checked=!!prefs.enabled&&!!prefs.available
 $('availability').textContent=prefs.available?'':'AI холболт идэвхгүй. Үнийн дүрэм хэвийн ажиллана.'
 $('prefs').onsubmit=e=>{
   e.preventDefault()
   save({tone:fields.tone.value,emoji:fields.emoji.checked,enabled:fields.enabled.checked,revision:prefs.revision},'assistant')
 }
 $('shop').textContent=state.shop
 $('desk').hidden=false
 $('metrics').replaceChildren()
 const s=state.stats
 for(const [label,value] of [['Төлсөн дүн',money(s.revenue)],['Нийт захиалга',s.orders],['Төлбөр хүлээж буй',s.pending],['Цуцалсан',s.cancelled]]){
   const card=el($('metrics'),'div','','card')
   el(card,'small',label);el(card,'b',value)
 }
 $('answer').textContent=''
 notice(message);render()
}
function save(data,path='commerce'){
 return run(async()=>{await api(path,{...data,id:state.id});await load('Хадгаллаа.')})
}
function submit(f,title,fields,path){
 button(f,title,null,'primary')
 f.onsubmit=e=>{e.preventDefault();save(fields(),path)}
}
function directory(kind){
 const staff=kind==='staff'
 el(content,'p',staff?'Хариуцагч бүртгэхэд нэвтрэх эрх үүсэхгүй.':'Зөвшөөрөлтэй харилцагчийн мэдээллийг оруулна уу.')
 function form(parent,p={}){
   const f=el(parent,'form')
   const name=input(f,'Нэр',p.name);name.required=true
   const phone=input(f,'Утас · заавал биш',p.phone)
   phone.inputMode='tel';phone.pattern='[0-9]{8}';phone.maxLength=8;phone.placeholder='8 оронтой'
   submit(f,p.id?'Хадгалах':'Нэмэх',()=>({action:'person',person:p.id,name:name.value,phone:phone.value,kind,version:p.version||0}))
   if(p.id)button(f,'Архивлах',()=>{if(confirm('Жагсаалтаас архивлах уу?'))save({action:'archive',person:p.id,version:p.version})},'danger')
 }
 form(el(content,'section','','panel'))
 const people=state.people.filter(x=>x.kind===kind)
 const search=el(content,'input');search.placeholder='Нэр, утсаар хайх';search.setAttribute('aria-label',search.placeholder)
 const area=el(content,'div')
 function show(){
   area.replaceChildren()
   for(const p of people.filter(p=>(p.name+' '+p.phone).toLowerCase().includes(search.value.trim().toLowerCase()))){
     const panel=el(area,'details')
     el(panel,'summary',p.name+(p.phone?' · '+p.phone:''))
     form(panel,p)
   }
   if(!area.childElementCount)el(area,'p','Бүртгэл алга.')
 }
 search.oninput=show;show()
}
function stock(){
 el(content,'p','Одоо зарах боломжтой тоог оруулна уу. Дараагийн захиалгаар нөөц хасагдаж, төлбөр хүлээж буй захиалгыг цуцлахад буцна.')
 el(content,'a','Каталог шинэчлэх →').href='/imports'
 const cards=el(content,'div','','cards')
 for(const item of state.catalog){
   const card=el(cards,'section','','card')
   const row=state.stock.find(r=>r.name===item.name)
   el(card,'h2',item.name)
   el(card,'p',(item.price?money(item.price):'Үнэ дутуу')+' · '+(!row?'Нөөц хөтлөөгүй':row.remaining?row.remaining+' ш':'Дууссан'))
   const f=el(card,'form')
   const count=input(f,'Үлдэгдэл',row?.remaining??'')
   Object.assign(count,{type:'number',required:true,min:0,max:10000000})
   submit(f,'Хадгалах',()=>({action:'stock',version:row?.version||0,name:item.name,remaining:count.valueAsNumber}))
 }
 if(!state.catalog.length)el(content,'p','Эхлээд бараагаа каталогт нэмнэ үү.')
}
function orders(){
 const head=el(content,'div','','row')
 el(head,'h2','Захиалга · '+(page+1)+'-р хуудас')
 el(head,'a','CSV татах','action').href='/api/export/csv'
 if(!state.orders.length)el(content,'p','Захиалга алга. QR дэлгүүр эсвэл чатын сувгаа холбоорой.')
 for(const o of state.orders){
   const section=el(content,'details')
   const summary=el(section,'summary',o.name+' × '+o.qty+' · '+money(o.amount))
   el(summary,'span',' · '+(payment[o.status]||o.status))
   const assigned=state.people.find(p=>p.id===o.staff_id)
   el(summary,'small',new Date(o.created*1000).toLocaleString('mn-MN',{timeZone:'Asia/Ulaanbaatar'})+' · '+o.channel+' · '+(stages[o.stage]||o.stage)+(assigned?' · '+assigned.name:''))
   if(o.customer_name)el(section,'p',o.customer_name+' · '+o.phone)
   const f=el(section,'form')
   const options=k=>[['','Сонгоогүй'],...state.people.filter(p=>p.kind===k).map(p=>[p.id,p.name+(p.phone?' · '+p.phone:'')])]
   const customer=choose(f,'Харилцагч',options('customer'),o.customer_id)
   const staff=choose(f,'Хариуцагч',options('staff'),o.staff_id)
   submit(f,'Оноох',()=>({action:'assign',order:o.id,version:o.version,customer:customer.value||null,staff:staff.value||null}))
   const g=el(section,'form')
   const stage=choose(g,'Ажлын явц',Object.entries({...stages,[o.stage]:stages[o.stage]||o.stage}),o.stage)
   const notes=input(g,'Тэмдэглэл',o.notes);notes.maxLength=1500
   submit(g,'Хадгалах',()=>({status:stage.value,notes:notes.value}),'leads/'+encodeURIComponent(o.id)+'/status')
   if(o.status==='pending')button(section,'Захиалга цуцлах',()=>{
     if(confirm('Захиалгыг цуцалж, нөөцийг буцаах уу?'))save({},'orders/'+encodeURIComponent(o.id)+'/cancel')
   },'danger')
 }
 const nav=el(content,'div','','row')
 if(page)button(nav,'← Өмнөх',()=>run(async()=>{page--;await load()}))
 if(state.more)button(nav,'Дараах →',()=>run(async()=>{page++;await load()}))
}
function render(){
 content.replaceChildren()
 Array.from($('tabs').children).forEach((n,i)=>n.setAttribute('aria-pressed',String(i===tab)))
 if(tab===0)orders()
 else if(tab===3)stock()
 else directory(tab===1?'customer':'staff')
}
names.forEach((name,i)=>button($('tabs'),name,()=>{tab=i;notice('');render()}))
$('quote').onsubmit=e=>{
 e.preventDefault()
 const message=new FormData(e.currentTarget).get('message')
 run(async()=>{
   $('answer').textContent=''
   const r=await api('commerce',{action:'quote',message,id:state.id})
   $('answer').textContent=r.answer||(r.quote.qty>r.remaining&&r.remaining!=null?'Үлдэгдэл хүрэлцэхгүй.':r.quote.reply)+(r.remaining!=null?' · Үлдэгдэл '+r.remaining+' ш':'')
 })
}
$('refresh').onclick=()=>run(()=>load())
run(()=>load())
