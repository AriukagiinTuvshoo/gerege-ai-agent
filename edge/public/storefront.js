import {drawQR} from './storefront-qr.js'

const root=document.querySelector('#store')
const cash=n=>n.toLocaleString('en-US')+'₮'
function add(parent,tag,text='',cls=''){
  const el=document.createElement(tag)
  if(cls)el.className=cls
  el.textContent=text
  parent.append(el)
  return el
}
function action(parent,text,handler,cls=''){
  const el=add(parent,'button',text,cls)
  el.type='button'
  el.onclick=handler
  return el
}
function status(parent){
  const el=add(parent,'p','','status')
  el.setAttribute('role','status')
  return el
}
async function api(path,body,owner=false){
  const res=await fetch(path,{method:body?'POST':'GET',credentials:owner?'same-origin':'omit',cache:'no-store',
    headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined})
  const result=await res.json().catch(()=>null)
  if(!res.ok||!result)throw Error(result?.detail||'Холболт тасарлаа. Дахин оролдоно уу.')
  return result
}
function field(parent,title,type='text'){
  const label=add(parent,'label',title)
  const input=add(label,'input')
  input.type=type
  return input
}
function head(title,sub){
  root.replaceChildren()
  add(root,'span','Gerege AI','wordmark')
  add(root,'h1',title)
  add(root,'p',sub)
}
async function setup(){
  const {shop}=await api('/api/signup/me',null,true)
  if(!shop)throw Error('Эхлээд дэлгүүрээ үүсгэнэ үү.')
  const path='/api/storefront'
  const {store,count}=await api(path,null,true)
  head('QR дэлгүүр ба вэб чат',shop.name+' · '+count+' бараа')
  add(root,'a','← Борлуулалт').href='/commerce'
  const form=add(root,'form','','box')
  add(form,'h2','Дэлгүүрээ хуваалцах')
  const check=field(form,'Нийтийн дэлгүүрийг нээх','checkbox')
  check.checked=!!store.enabled
  check.parentElement.className='inline'
  add(form,'p','Нээсэн үед дэлгүүрийн нэр, баталгаажсан каталог, үнэ ба үлдэгдэл холбоостой хүн бүрд харагдана. Захиалга бодитоор бүртгэгдэнэ.')
  const site=field(form,'Чат суулгах сайтын хаяг (заавал биш)','url')
  site.value=store.site
  site.placeholder='https://shop.example.com'
  add(form,'p','Зөвхөн QR ашиглах бол хоосон орхино уу.')
  const save=add(form,'button','Хадгалах')
  const note=status(form)
  form.onsubmit=async e=>{
    e.preventDefault()
    save.disabled=true
    try{
      const address=site.value.trim().replace(/\/$/,'')
      await api(path,{id:shop.id,version:store.version,enabled:check.checked,site:address},true)
      await setup()
    }catch(err){note.textContent=err.message}
    finally{save.disabled=false}
  }
  if(!store.enabled){add(root,'p','Одоогоор дэлгүүр хаалттай.','box');return}
  const qr=add(root,'section','','box')
  const url=location.origin+'/s/'+store.slug
  add(qr,'h2','QR код')
  const a=add(qr,'a',url)
  a.href=url;a.target='_blank';a.rel='noopener'
  const canvas=add(qr,'canvas')
  canvas.setAttribute('aria-label','Дэлгүүр рүү нэвтрэх QR код')
  drawQR(canvas,url)
  action(qr,'QR код татах · PNG',()=>{
    const save=add(qr,'a');save.href=canvas.toDataURL('image/png');save.download='gerege-qr.png';save.click();save.remove()
  })
  if(!store.site)return
  const code=add(root,'section','','box')
  add(code,'h2','Вэб чат')
  add(code,'p',store.site+' сайтын </body> тагийн өмнө хуулж оруулна уу. Хөтөч дээрх хамгаалалтын тохиргоо script-src болон frame-src дотор '+location.origin+' хаягийг зөвшөөрсөн байна.')
  const snippet=add(code,'textarea')
  snippet.readOnly=true
  snippet.setAttribute('aria-label','Вэб чатын код')
  snippet.value='<script charset="utf-8" src="'+location.origin+'/widget.js" data-store="'+store.slug+'" defer></script>'
  action(code,'Код хуулах',async()=>{
    try{await navigator.clipboard.writeText(snippet.value);msg.textContent='Хуулагдлаа.'}
    catch{snippet.select();msg.textContent='Сонгосон кодыг гараар хуулна уу.'}
  })
  const msg=status(code)
}
async function browse(slug){
  const path='/api/store/'+slug
  const {name,revision,items}=await api(path)
  head(name,'Бараагаа сонгоод үнэ, хүргэлтээ шалгаарай.')
  const chat=add(root,'section','','box')
  add(chat,'h2','Үнийн туслах')
  const feed=add(chat,'div','','feed')
  feed.setAttribute('role','log')
  add(feed,'p',items[0]?'Жишээ нь “'+items[0].name+' 2ш” гэж бичээрэй.':'Бараа хараахан нэмээгүй байна.')
  const form=add(chat,'form','','row')
  const ask=add(form,'input')
  ask.setAttribute('aria-label','Үнийн асуулт')
  ask.placeholder='Барааны нэр, тоо…'
  ask.maxLength=1000;ask.required=true
  const send=add(form,'button','Илгээх')
  let prior=''
  form.onsubmit=async e=>{
    e.preventDefault()
    const message=ask.value.trim()
    if(!message||send.disabled)return
    add(feed,'p',message,'mine')
    ask.value='';send.disabled=true
    const reply=add(feed,'p','Шалгаж байна…')
    try{
      const q=await api(path+'/chat',{message,prior})
      prior=q.item||message
      reply.textContent=q.reply
      if(q.total&&q.item)action(feed,'Дүнг хянах',()=>choose(items.find(i=>i.name===q.item),q.qty))
    }catch(err){reply.textContent=err.message}
    finally{send.disabled=false;feed.scrollTop=feed.scrollHeight}
  }
  const panel=add(root,'section','','box')
  add(panel,'h2','Бараа · '+items.length)
  const list=add(panel,'div','','grid')
  const checkout=add(root,'section','','box')
  checkout.hidden=true
  for(const item of items){
    const card=add(list,'article')
    add(card,'h3',item.name)
    add(card,'strong',cash(item.price))
    if(item.bulk)add(card,'p',item.bulk+' ширхэгээс нэг бүр '+cash(item.discount))
    if(item.free)add(card,'p',item.free+' ширхэгээс хүргэлт үнэгүй')
    if(item.remaining!=null)add(card,'p','Үлдэгдэл · '+item.remaining)
    action(card,item.remaining===0?'Дууссан':'Сонгох',()=>choose(item,1),'soft').disabled=item.remaining===0
  }
  function choose(item,qty){
    if(!item||checkout.dataset.busy)return
    checkout.replaceChildren();checkout.hidden=false
    add(checkout,'h2',item.name)
    const order=add(checkout,'form')
    const count=field(order,'Тоо ширхэг','number')
    count.min=1;count.max=Math.min(10000,item.remaining??10000);count.step=1;count.value=qty;count.required=true
    const bill=status(order)
    const customer=field(order,'Нэр')
    customer.required=true;customer.maxLength=80;customer.autocomplete='name'
    const phone=field(order,'Утас','tel')
    phone.required=true;phone.maxLength=8;phone.pattern='[5-9][0-9]{7}';phone.placeholder='8 оронтой дугаар';phone.autocomplete='tel-national'
    const consent=field(order,'Захиалга баталгаажуулахын тулд дэлгүүрт нэр, утсаа дамжуулахыг зөвшөөрч байна.','checkbox')
    consent.required=true;consent.parentElement.className='inline'
    add(order,'p','Хүргэлтийн хаягийг дэлгүүр утсаар лавлана. Төлбөр одоо хийгдэхгүй.')
    add(order,'a','Нууцлалын бодлого').href='https://geregechat.com/privacy'
    const buttons=add(order,'div','','row')
    const confirm=add(buttons,'button','Захиалгаа батлах')
    const cancel=action(buttons,'Буцах',()=>{checkout.hidden=true;checkout.replaceChildren()},'soft')
    const note=status(order)
    let amount,key=crypto.randomUUID()
    function update(){
      amount=null
      consent.checked=false
      confirm.disabled=true
      const n=count.valueAsNumber
      if(!count.validity.valid){bill.textContent='Тоо ширхэг, үлдэгдлээ шалгана уу.';return}
      const unit=item.bulk&&n>=item.bulk?item.discount:item.price
      const fee=item.free&&n>=item.free?0:item.fee
      if(fee==null){bill.textContent='Хүргэлтийн нөхцөл тодорхойгүй тул захиалга авах боломжгүй.';return}
      amount=n*unit+fee
      bill.textContent=cash(unit)+' × '+n+' · Хүргэлт '+cash(fee)+' · Нийт '+cash(amount)
      confirm.disabled=false
    }
    count.oninput=update
    update()
    order.onsubmit=async e=>{
      e.preventDefault()
      if(!amount||!consent.checked||confirm.disabled)return
      const body={name:item.name,qty:count.valueAsNumber,revision,amount,key,customer:customer.value.trim(),phone:phone.value,
        channel:window.self===window.top?'qr':'web',confirmed:true}
      checkout.dataset.busy='1'
      const controls=[confirm,cancel,count,customer,phone,consent]
      controls.forEach(x=>x.disabled=true)
      note.textContent='Илгээж байна…'
      try{
        const result=await api(path+'/order',body)
        checkout.replaceChildren()
        add(checkout,'h2','Захиалга бүртгэгдлээ')
        add(checkout,'p',item.name+' · '+cash(result.amount)+' · Төлбөр хүлээгдэж байна')
        add(checkout,'p','Захиалгын дугаар · '+result.id)
        action(checkout,'Каталог шинэчлэх',()=>location.reload())
        checkout.scrollIntoView()
      }catch(err){
        controls.forEach(x=>x.disabled=false)
        note.textContent=err.message
      }finally{delete checkout.dataset.busy}
    }
    checkout.scrollIntoView({block:'start'})
    count.focus({preventScroll:true})
  }
}
const slug=location.pathname.match(/^\/s\/([^/]+)$/)?.[1]
;(slug?browse(slug):setup()).catch(err=>{
  root.replaceChildren()
  add(root,'h1','Gerege AI')
  add(root,'p',err.message)
  if(!slug)add(root,'a','Нэвтрэх').href='/login'
  action(root,'Дахин оролдох',()=>location.reload())
})
