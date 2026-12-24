const root=document.getElementById('gerege-imports')
const styles=document.createElement('style')
styles.textContent=`
#gerege-imports{overflow-wrap:anywhere}
#gerege-imports fieldset{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(200px,100%),1fr));min-inline-size:0;align-items:end;gap:14px;margin:16px 0;border:1px solid #dce1f0;background:#fff;border-radius:14px;padding:14px}
#gerege-imports legend{max-width:100%;font-weight:700;color:#19368d}
#gerege-imports label{display:grid;min-width:0;gap:6px;font-size:14px}
#gerege-imports label:has(input[type=checkbox]){display:flex;align-items:center;min-height:44px;cursor:pointer}
#gerege-imports input[type=checkbox]{min-width:24px}
#gerege-imports fieldset:first-of-type label:has(textarea),#gerege-imports fieldset p{grid-column:1/-1}
#gerege-imports input,#gerege-imports textarea,#gerege-imports select{font-size:16px;border-radius:8px;min-width:0;border:1px solid #bcc7e1;padding:8px}
#gerege-imports button{background:#2148d9;color:white;border:0;border-radius:9px;padding:10px 16px;font-weight:600}
#gerege-imports button:disabled{opacity:.6}
`
document.head.append(styles)
function add(parent,tag,text=''){
  const element=document.createElement(tag)
  element.textContent=text
  parent.append(element)
  return element
}
async function api(path,body){
  const response=await fetch('/api/'+path,body?{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body)}:{cache:'no-store'})
  const data=await response.json()
  if(!response.ok)throw Error(data.detail||'Хүсэлт амжилтгүй боллоо.')
  return data
}
const fields=['price','fee','free','bulk','discount']
const labels=['Нэгж үнэ ₮','Хүргэлт ₮','Үнэгүй хүргэлт эхлэх тоо','Хямдрал эхлэх тоо','Хямдарсан нэгж үнэ ₮']
const actions={add:'Шинэ',update:'Өөрчлөлт',conflict:'Тодруулах',unchanged:'Хэвээр'}
async function init(){
  const {shop}=await api('signup/me')
  if(!shop){add(root,'a','Байгууллага үүсгэх').href='/signup';return}
  add(root,'h2',shop.name+' · Каталог шинэчлэх')
  add(root,'p','Постоо хуулж эсвэл хүснэгтээс мөрүүдээ сонгон оруулна уу. CSV, TSV, TXT, JSON файлыг хослуулж болно. PDF таних үйлчилгээ идэвхтэй бол 2 МБ хүртэлх каталогийг Cloudflare AI-аар уншуулна. Хүснэгтийн гарчиг нь name,price,fee,free,bulk,discount. Зөвхөн name,price заавал оруулна.')
  const sources=add(root,'fieldset')
  const type=add(add(sources,'label','Эх сурвалж'),'select')
  for(const [v,t] of [['post','Пост, текст'],['story','Facebook · нийтлэл'],['photo','Facebook · зураг'],['tsv','Хүснэгтээс хуулсан'],['csv','CSV'],['json','JSON']])type.add(new Option(t,v))
  const raw=add(add(sources,'label','Мэдээлэл'),'textarea')
  const selected=()=>['photo','story'].includes(type.value)
  type.onchange=()=>{
    files.disabled=selected()
    if(selected())files.value=''
    raw.placeholder=selected()?'Facebook холбоос эсвэл дугаар':'Нэр, үнэ, хүргэлтийн мэдээлэл'
  }
  raw.rows=5;raw.maxLength=12000;raw.style.cssText='display:block;width:100%;font-size:16px'
  const files=add(add(sources,'label','Файл нэмэх'),'input')
  files.type='file';files.multiple=true;files.accept='.csv,.tsv,.txt,.json,.pdf'
  const preview=add(sources,'button','Өөрчлөлт шалгах')
  const note=add(root,'p')
  note.setAttribute('role','status')
  const panel=add(root,'div')
  sources.oninput=()=>{panel.replaceChildren();note.textContent=''}
  preview.onclick=async()=>{
    sources.disabled=true
    panel.replaceChildren()
    note.textContent='Шалгаж байна…'
    try{
      const list=raw.value.trim()?[{type:selected()?'facebook':type.value,kind:type.value,text:raw.value}]:[]
      if(list.length+files.files.length>5)throw Error('Нэг удаа тав хүртэл эх сурвалж оруулна уу.')
      for(const file of files.files){
        if(file.name.toLowerCase().endsWith('.pdf')){
          if(file.size>2097152)throw Error('PDF файлын дээд хэмжээ 2 МБ.')
          const form=new FormData()
          form.append('file',file)
          const result=await fetch('/api/knowledge/import-pdf',{method:'POST',body:form,signal:AbortSignal.timeout(30000)})
          if(result.status===503)throw Error('PDF таних үйлчилгээ идэвхжээгүй байна. Текстээ хуулж оруулна уу.')
          if(result.status===429)throw Error('Өнөөдрийн PDF таних хязгаар дууссан байна.')
          if(!result.ok)throw Error('PDF уншигдсангүй. Файлаа шалгах эсвэл текстээ хуулна уу.')
          const data=await result.json()
          if(!data.extracted_text)throw Error('PDF-ээс текст олдсонгүй.')
          list.push({type:'text',text:data.extracted_text})
          continue
        }
        if(file.size>44000)throw Error('Файлыг жижиг хэсэгт хуваана уу.')
        const ext=file.name.split('.').pop().toLowerCase()
        list.push({type:ext==='txt'?'text':ext,text:await file.text()})
      }
      if(!list.length)throw Error('Пост эсвэл файл оруулна уу.')
      const body={id:shop.id,revision:shop.revision,sources:list}
      const p=await api('imports/preview',body)
      note.textContent=p.diff.length+' бараа. Хадгалах мөрүүдээ сонгоно уу. Сонгоогүй бараа хэвээр үлдэнэ.'
      for(const w of p.warnings)add(panel,'p',[w.item,w.message].filter(Boolean).join(' · '))
      if(p.facebook){
        showFacebook(panel,p.facebook,shop,body,p)
        if(p.facebook.temporary||!p.diff.length){
          note.textContent='Нийтлэлийн нөхцөлийг шалгана уу. Каталог өөрчлөгдөөгүй.'
          return
        }
      }
      const collect=p.diff.map(({index,action,before,variants})=>{
        const group=add(panel,'fieldset')
        add(group,'legend',actions[action]+' · '+variants[0].name)
        if(before)add(group,'p','Одоогийн утга · '+fields.map((f,i)=>labels[i]+' '+(before[f]??'—')).join(' · '))
        const use=add(add(group,'label',p.facebook?'Эх постын нэгж үнийг шалгасан · Хадгалах':'Хадгалах'),'input')
        use.type='checkbox'
        const inputs=fields.map((f,i)=>{
          const input=add(add(group,'label',labels[i]),'input')
          input.type='number';input.min=f==='fee'?0:1
          return input
        })
        const fill=row=>inputs.forEach((input,i)=>input.value=row[fields[i]]??'')
        fill(variants[0])
        if(variants.length>1)variants.forEach((v,i)=>{
          add(group,'button','Хувилбар '+(i+1)+' · '+v.price+'₮').onclick=()=>fill(v)
        })
        if(p.facebook){
          group.addEventListener('input',e=>{if(e.target!==use)use.checked=false})
          group.addEventListener('click',e=>{if(e.target.tagName==='BUTTON')use.checked=false})
        }
        return ()=>{
          const row={name:variants[0].name}
          inputs.forEach((input,i)=>row[fields[i]]=input.value===''?null:input.valueAsNumber)
          return {index,price_confirmed:use.checked,choice:use.checked?'save':'skip',row}
        }
      })
      const save=add(panel,'button','Сонгосон барааг баталж хадгалах')
      const status=add(panel,'p')
      status.setAttribute('role','status')
      save.onclick=async()=>{
        const resolutions=collect.map(fn=>fn())
        if(!resolutions.some(x=>x.choice==='save')){status.textContent='Хадгалах мөрөө сонгоно уу.';return}
        sources.disabled=true;save.disabled=true
        panel.querySelectorAll('fieldset').forEach(g=>g.disabled=true)
        try{
          const result=await api('imports/confirm',{...body,confirmed:true,preview_id:p.preview_id,resolutions})
          shop.revision=result.revision
          note.textContent=result.saved+' барааг хадгаллаа. Нийт '+result.count+' бараа.'
          panel.replaceChildren()
          raw.value='';files.value=''
        }catch(e){status.textContent=e.message}
        finally{
          sources.disabled=false;save.disabled=false
          panel.querySelectorAll('fieldset').forEach(g=>g.disabled=false)
        }
      }
    }catch(e){note.textContent=e.message}
    finally{sources.disabled=false}
  }
}
if(root)init().catch(e=>add(root,'p',e.message))

function showFacebook(panel,fb,shop,body,preview){
  add(panel,'h3','Эх пост · '+fb.post)
  const link=add(panel,'a','Facebook дээр зураг, тайлбарыг нээх ↗')
  link.href=fb.link;link.target='_blank';link.rel='noreferrer noopener'
  const check=add(panel,'button','Комментын ирэлтийг шалгах')
  check.type='button'
  const status=add(panel,'p','Meta дээр харагдах эхний 50 хүртэлх комментыг тулгана. Хариу илгээхгүй.')
  status.setAttribute('role','status')
  check.onclick=async()=>{
    check.disabled=true
    status.textContent='Meta болон Gerege-ийн бүртгэлийг шалгаж байна…'
    try{
      const result=await api('imports/comment-receipt',{id:shop.id,revision:body.revision,sources:[{type:'facebook',kind:'story',text:fb.post}]})
      status.textContent=result.checked
        ? 'Meta-аас шалгасан '+result.checked+' комментоос '+result.matched+' нь Gerege-д ижил дугаараар бүртгэгдсэн.'+(result.more?' Цааш коммент байж болно.':'')
        : 'Meta энэ постын харагдах коммент буцаасангүй.'
    }catch(e){status.textContent=e.message}
    finally{check.disabled=false}
  }
  const copy=add(panel,'p',fb.message)
  copy.style.whiteSpace='pre-wrap'
  add(panel,'p','Дурдсан дүн · '+fb.prices.map(n=>n.toLocaleString('en-US')+'₮').join(' / '))
  if(!fb.temporary)return
  for(const {before,variants} of preview.diff){
    add(panel,'p',variants[0].name+' · Каталог '+(before?.price??'байхгүй')+' · Пост '+variants.map(v=>v.price??'тодруулах').join(' / '))
  }
  if(!shop.catalog.length||!fb.prices.length){
    add(panel,'p','Урамшуулал холбохын тулд үндсэн бараагаа бүртгэж, постод үнийг ₮ тэмдэгтэй бичнэ үү.')
    return
  }
  add(panel,'h3','Зөвхөн энэ постын урамшуулал')
  add(panel,'p','Эхлэх, дуусах огноо болон цагийг төхөөрөмжийн орон нутгийн цагаар сонгоно уу. Хүргэлт ба тоо ширхэгийн дүрэм каталогоос хэвээр үйлчилнэ.')
  const group=add(panel,'fieldset')
  const input=(title,tag='input')=>add(add(group,'label',title),tag)
  const product=input('Бараа','select'),price=input('Нэгж үнэ','select')
  product.add(new Option('Сонгох',''));price.add(new Option('Сонгох',''))
  for(const s of shop.catalog)product.add(new Option(s.name+' · '+s.price+'₮',s.name))
  for(const n of new Set(fb.prices))price.add(new Option(n+'₮',String(n)))
  const start=input('Эхлэх'),end=input('Дуусах')
  start.type=end.type='datetime-local'
  const approve=add(group,'button','Урамшуулал батлах')
  const note=add(group,'p')
  note.setAttribute('role','status')
  approve.onclick=async()=>{
    const starts=Date.parse(start.value)/1000,ends=Date.parse(end.value)/1000
    const item=shop.catalog.find(x=>x.name===product.value)
    if(!item||!price.value||Number(price.value)>=item.price||!(ends>starts&&ends>Date.now()/1000)){
      note.textContent='Бараа, үндсэн үнээс бага үнэ, хугацаагаа шалгана уу.'
      return
    }
    if(!confirm(item.name+' · '+price.value+'₮ · '+start.value+' – '+end.value+' батлах уу?'))return
    group.disabled=true
    try{
      const latest=await api('imports/preview',body)
      if(latest.preview_id!==preview.preview_id)throw Error('Пост өөрчлөгдсөн. Дахин шалгана уу.')
      await api('autopilot/offers',{post:fb.post,product:item.name,price:Number(price.value),starts,ends,revision:body.revision,confirmed:true})
      note.textContent='Урамшууллыг хадгаллаа.'
    }catch(e){group.disabled=false;note.textContent=e.message}
  }
}
