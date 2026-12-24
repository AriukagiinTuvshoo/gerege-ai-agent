import {commentReceipt,selectedPost,SourceError} from './fbimport.mjs'
import {parsePost,validateCatalog} from './catalog.mjs'
const json=(data,status=200)=>Response.json(data,{status,headers:{'cache-control':'private, no-store'}})
const bad=(detail='Эх сурвалж, барааны үнэ эсвэл нөхцөлийг шалгана уу.')=>json({detail},422)
const stale=()=>json({detail:'Мэдээлэл өөрчлөгдсөн. Дахин шалгана уу.'},409)
const norm=s=>s.normalize('NFC').trim().replace(/\s+/gu,' ')
const key=s=>norm(s).toLowerCase()
const fields=['name','price','fee','free','bulk','discount']
const labels=['нэр','үнэ','хүргэлт','үнэгүй хүргэлт','бөөний босго','бөөний үнэ']
function check(ok){if(!ok)throw new RangeError('invalid')}
function csv(text,sep){
  let quoted=false,closed=false,value='',row=[]
  const table=[]
  for(let i=0;i<=text.length;i++){
    const c=text[i]??'\n'
    if(quoted){
      if(c!=='"')value+=c
      else if(text[i+1]==='"'){value+='"';i++}
      else{closed=true;quoted=false}
    }else if(c===sep||c==='\n'||c==='\r'){
      row.push(value.trim());value='';closed=false
      if(c!==sep){if(row.some(Boolean))table.push(row);row=[]}
    }else if(c==='"'){check(!value&&!closed);quoted=true}
    else{check(!closed||c===' ');value+=c}
  }
  check(!quoted)
  return table
}
function cell(x){
  if(x==null||x==='')return null
  if(typeof x==='number'){check(Number.isSafeInteger(x)&&x>=0);return x}
  check(typeof x==='string'&&/^(?:\d+|\d{1,3}(?:,\d{3})+)\s*₮?$/.test(x.trim()))
  return Number(x.replace(/[,\s₮]/gu,''))
}
async function extract(s,env,id){
  check(s&&typeof s==='object'&&(s.page_id==null||s.page_id===id))
  let rows
  if(s.type==='sheet'){
    check(typeof s.sheet_id==='string'&&s.sheet_id.length<=100)
    const data=await env.DB.prepare('SELECT data FROM shop_sheets WHERE shop=? AND id=? AND data IS NOT NULL').bind(id,s.sheet_id).first()
    check(data&&data.data.length<=24000)
    rows=JSON.parse(data.data)
  }else{
    check(typeof s.text==='string'&&s.text.length<=12000&&s.text.trim())
    const text=s.text.trim()
    if(['text','post'].includes(s.type))return parsePost(text)
    if(s.type==='csv'||s.type==='tsv')rows=csv(text,s.type==='csv'?',':'\t')
    if(s.type==='json'){const obj=JSON.parse(text);rows=obj?.catalog??obj}
  }
  check(Array.isArray(rows))
  if(Array.isArray(rows[0])){
    const headers=rows[0].map(x=>fields[labels.indexOf(key(x))]??key(x))
    check(headers.includes('name')&&headers.includes('price')&&new Set(headers).size===headers.length&&headers.every(h=>fields.includes(h)))
    rows=rows.slice(1).map(row=>{
      check(Array.isArray(row)&&row.length===headers.length)
      return Object.fromEntries(headers.map((h,i)=>[h,row[i]]))
    })
  }
  check(rows.length&&rows.length<=60)
  return {warnings:[],catalog:rows.map(row=>{
    check(row&&Object.keys(row).every(k=>fields.includes(k)))
    return Object.fromEntries(fields.map(k=>[k,k==='name'?row.name:cell(row[k])]))
  })}
}
async function build(env,shop,sources){
  check(Array.isArray(sources)&&sources.length&&sources.length<=5)
  const stored=JSON.parse(shop.catalog)
  const existing=new Map(stored.map(row=>[key(row.name),row]))
  check(existing.size===stored.length)
  const grouped=new Map(),warnings=[]
  let facebook=null
  for(const [source,s] of sources.entries()){
    if(s?.type==='facebook'){
      check(sources.length===1)
      facebook=await selectedPost(env,shop,s)
      if(facebook.temporary)warnings.push({code:'temporary',message:'Хугацаатай байж болох үнэ илэрлээ. Байнгын каталогийг өөрчлөхгүй.'})
      if(!facebook.parsed.catalog.length)warnings.push({code:'manual',message:'Нэр, үнийг автоматаар холбож чадсангүй. Эх нийтлэлээ шалгана уу.'})
    }
    const parsed=facebook?.parsed??await extract(s,env,shop.id)
    check(facebook||parsed.catalog.length>0)
    warnings.push(...parsed.warnings.map(w=>({...w,source})))
    for(const item of parsed.catalog){
      check(typeof item.name==='string'&&norm(item.name)&&item.name.length<=100&&!/^[=+@-]/.test(norm(item.name)))
      const k=key(item.name)
      const entry=grouped.get(k)??{before:existing.get(k)??null,variants:[],sources:[]}
      const draft={name:entry.before?.name??entry.variants[0]?.name??norm(item.name)}
      for(const f of fields.slice(1))draft[f]=item[f]??(f==='price'?null:entry.before?.[f]??null)
      for(const w of parsed.warnings){
        if(w.item!==item.name)continue
        if(w.code==='ambiguous_bulk_threshold')draft.bulk=null
        if(w.code==='ambiguous_delivery_threshold')draft.free=null
      }
      if(!entry.variants.some(v=>fields.every(f=>v[f]===draft[f])))entry.variants.push(draft)
      entry.sources.push(source)
      grouped.set(k,entry)
      check(grouped.size<=60)
    }
  }
  const diff=Array.from(grouped.values(),(entry,index)=>{
    const {before,variants,sources}=entry
    const row=variants[0],changed=fields.filter(f=>row[f]!==before?.[f])
    const conflict=variants.length>1||!validateCatalog([row])
    const action=conflict?'conflict':!before?'add':changed.length?'update':'unchanged'
    if(sources.length>1)warnings.push({code:conflict?'conflict':'duplicate',item:row.name,message:conflict?'Эх сурвалжуудын утга зөрсөн. Сонгоно уу.':'Давхардсан мөрүүдийг нэгтгэлээ.'})
    return {index,...entry,action,changed}
  })
  const payload=JSON.stringify([shop.id,shop.owner,shop.revision,shop.catalog,sources,diff,warnings,facebook])
  const hash=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(payload))
  return {preview_id:Array.from(new Uint8Array(hash),x=>x.toString(16).padStart(2,'0')).join(''),revision:shop.revision,diff,warnings,facebook:facebook&&{...facebook,parsed:undefined}}
}
export async function imports(req,env,shop,b){
  const {pathname,searchParams}=new URL(req.url)
  if(!['/api/imports/preview','/api/imports/confirm','/api/imports/comment-receipt'].includes(pathname))return json({detail:'Олдсонгүй.'},404)
  if(req.method!=='POST')return json({detail:'POST шаардлагатай.'},405)
  if(!shop?.owner||!shop.id||b?.id!==shop.id||[b.page_id,b.shop_id,...searchParams.getAll('page_id')].some(v=>v!=null&&v!==shop.id))return json({detail:'Эрхгүй.'},403)
  if(b.revision!==shop.revision)return stale()
  if(pathname.endsWith('/comment-receipt')){
    if(!Array.isArray(b.sources)||b.sources.length!==1)return bad()
    const source=b.sources[0]
    if(source?.type!=='facebook'||typeof source.text!=='string'||source.text.length>2048)return bad()
    try{return json(await commentReceipt(env,shop,source))}
    catch(e){return e instanceof SourceError?bad(e.message):json({detail:'Комментын бүртгэл шалгахад алдаа гарлаа.'},503)}
  }
  let preview
  try{preview=await build(env,shop,b.sources)}catch(e){
    if(e instanceof SourceError)return bad(e.message)
    if(e instanceof SyntaxError||e instanceof TypeError||e instanceof RangeError)return bad()
    throw e
  }
  if(pathname.endsWith('/preview'))return json(preview)
  if(b.confirmed!==true||!Array.isArray(b.resolutions)||b.resolutions.length!==preview.diff.length)return bad()
  if(b.preview_id!==preview.preview_id)return stale()
  if(preview.facebook?.temporary)return bad('Хугацаатай үнийг байнгын каталогт хадгалах боломжгүй.')
  const catalog=new Map(JSON.parse(shop.catalog).map(s=>[key(s.name),s]))
  let saved=0
  for(const {index,variants} of preview.diff){
    const r=b.resolutions[index]
    if(r?.index!==index)return bad()
    if(r.choice==='skip')continue
    if(r.choice!=='save')return bad()
    const row=validateCatalog([r.row])?.[0]
    if(!row||row.name!==variants[0].name)return bad()
    if(preview.facebook&&(r.price_confirmed!==true||!preview.facebook.prices.includes(row.price)))return bad('Пост дээрх нэгж үнийг нягталж батална уу.')
    for(const w of preview.warnings){
      if(w.item&&key(w.item)===key(row.name)&&w.code==='ambiguous_delivery_threshold'&&row.free==null)return bad()
    }
    catalog.set(key(row.name),row)
    saved++
  }
  const clean=validateCatalog([...catalog.values()])
  if(!clean||!saved)return bad()
  const result=await env.DB.prepare('UPDATE shops SET catalog=?,revision=revision+1 WHERE id=? AND owner=? AND revision=? AND catalog=?'+(preview.facebook?" AND EXISTS(SELECT 1 FROM fb_pages WHERE shop_id=shops.id AND page_id=? AND status='active')":"")+' RETURNING revision')
    .bind(JSON.stringify(clean),shop.id,shop.owner,shop.revision,shop.catalog,...(preview.facebook?[preview.facebook.page]:[])).first()
  return result?json({saved,count:clean.length,revision:result.revision}):stale()
}