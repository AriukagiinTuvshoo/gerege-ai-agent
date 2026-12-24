import {clarify} from './assistant.mjs'
import {quoteChat, validateCatalog} from './catalog.mjs'

const headers={'cache-control':'no-store','referrer-policy':'no-referrer','x-content-type-options':'nosniff'}
const json=(value,status=200)=>Response.json(value,{status,headers})
const fail=(code,detail)=>json({detail},code)
const gone=()=>fail(404,'Дэлгүүр нээлттэй эсэхийг шалгана уу.')
const stale=()=>fail(409,'Үнэ эсвэл нөхцөл өөрчлөгдлөө. Хуудсаа шинэчилж дахин шалгана уу.')
const uuid=/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/
const ownerFields='slug,enabled,site,version'
const validSite=value=>{
  if(value==='')return true
  if(typeof value!=='string'||value.length>250||!/^https:\/\/[a-z0-9.-]+(?::\d{1,5})?$/.test(value))return false
  try{return new URL(value).origin===value}catch{return false}
}
function itemsFor(row){
  const data=JSON.parse(row.catalog)
  return validateCatalog(data.filter(x=>!x.requires_confirmation))||[]
}

// Called only after Worker session, owner and request-origin validation.
export async function storeSettings(req,env,shop,b){
  const db=env.DB
  const current=await db.prepare('SELECT '+ownerFields+' FROM storefronts WHERE shop_id=?').bind(shop.id).first()
  if(req.method==='GET')return json({name:shop.name,count:itemsFor(shop).length,
    store:current||{slug:null,enabled:0,site:'',version:0}})
  if(req.method!=='POST')return fail(405,'POST шаардлагатай.')
  if(b?.id!==shop.id)return fail(403,'Эрхгүй.')
  if(!validSite(b.site)||typeof b.enabled!=='boolean'||!Number.isSafeInteger(b.version))return fail(422,'Сайтын үндсэн HTTPS хаяг оруулна уу.')
  if(b.version!==(current?.version??0))return stale()
  if(b.enabled&&!itemsFor(shop).length)return fail(422,'Эхлээд үнэтэй бараа нэмнэ үү.')
  const store=current
    ?await db.prepare('UPDATE storefronts SET enabled=?,site=?,version=version+1 WHERE shop_id=? AND version=? RETURNING '+ownerFields)
      .bind(+b.enabled,b.site,shop.id,b.version).first()
    :await db.prepare('INSERT INTO storefronts(shop_id,slug,enabled,site) VALUES(?,?,?,?) ON CONFLICT(shop_id) DO NOTHING RETURNING '+ownerFields)
      .bind(shop.id,crypto.randomUUID(),+b.enabled,b.site).first()
  return store?json({store}):stale()
}
const shell='<!doctype html><html lang="mn"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Дэлгүүр · Gerege AI</title><link rel="stylesheet" href="/storefront.css"><main id="store" aria-label="Дэлгүүр">Уншиж байна…</main><script type="module" src="/storefront.js"></script></html>'

export function price(item,qty){
  if(!item||!Number.isInteger(qty)||qty<1||qty>10000)return null
  const unit=item.bulk&&qty>=item.bulk?item.discount:item.price
  const delivery=item.free&&qty>=item.free?0:item.fee
  if(!Number.isSafeInteger(delivery))return null
  const amount=unit*qty+delivery
  return Number.isSafeInteger(amount)&&amount>0?{delivery,unit,amount}:null
}

export async function storefront(req,env,consume,hash){
  const path=new URL(req.url).pathname
  const match=path.match(/^\/(s|api\/store)\/([a-f0-9-]+)(?:\/(chat|order))?$/)
  if(!match||!uuid.test(match[2]))return gone()
  const [,route,slug,action]=match
  if(route==='s'&&action)return gone()
  if(req.method!==(action?'POST':'GET'))return fail(405,'Арга тохирохгүй.')
  if(action&&(req.headers.get('origin')!==env.APP_ORIGIN||req.headers.get('content-type')?.split(';')[0]!=='application/json'))
    return fail(403,'Эрхгүй.')
  const db=env.DB
  const row=await db.prepare(
    'SELECT s.id,s.name,s.revision,s.catalog,f.site,f.version FROM storefronts f JOIN shops s ON s.id=f.shop_id LEFT JOIN shop_profiles p ON p.shop=s.id WHERE f.slug=? AND f.enabled=1 AND coalesce(p.active,1)=1'
  ).bind(slug).first()
  if(!row)return gone()
  if(route==='s'){
    const frames=row.site&&validSite(row.site)?row.site:"'none'"
    return new Response(shell,{headers:{...headers,'content-type':'text/html;charset=UTF-8',
      'content-security-policy':"default-src 'self'; object-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors "+frames}})
  }
  const items=itemsFor(row)
  if(!action){
    const stock=await db.prepare('SELECT name,remaining FROM crm_stock WHERE shop_id=?').bind(row.id).all()
    const remaining=new Map(stock.results.map(x=>[x.name,x.remaining]))
    return json({name:row.name,revision:row.revision,items:items.map(x=>({...x,remaining:remaining.get(x.name)??null}))})
  }
  const bytes=Number(req.headers.get('content-length'))
  if(!(bytes>0&&bytes<=5000))return fail(413,'Хүсэлтийн хэмжээ тохирохгүй.')
  const key='store:'+action+':'+slug+':'+await hash(req.headers.get('cf-connecting-ip')||'unknown')
  if(!await consume(db,key,60,action==='chat'?20:5))return fail(429,'Түр хүлээгээд дахин оролдоно уу.')
  const b=await req.json().catch(()=>null)
  if(!b||typeof b!=='object'||Array.isArray(b)||'shop_id' in b||'page_id' in b)return fail(400,'Хүсэлт буруу.')
  if(action==='chat'){
    if(typeof b.message!=='string'||!b.message.trim()||b.message.length>1000)return fail(422,'Асуултаа богино бичнэ үү.')
    const q=quoteChat(items,b.message,typeof b.prior==='string'?b.prior:'')
    if(!q){
      const reply=await clarify(env,db,row,b.message.trim().toLowerCase(),consume)
      return json({reply})
    }
    if(q.item){
      const stock=await db.prepare('SELECT remaining FROM crm_stock WHERE shop_id=? AND name=?').bind(row.id,q.item).first()
      if(stock&&stock.remaining<(q.qty||1))return json({reply:q.item+' · Үлдэгдэл '+stock.remaining+' ширхэг.'})
    }
    return json({reply:q.reply,item:q.item,qty:q.qty,total:q.total})
  }
  if(b.confirmed!==true||typeof b.key!=='string'||!uuid.test(b.key)||typeof b.customer!=='string'||
    !b.customer.trim()||b.customer.length>80||typeof b.phone!=='string'||!/^[5-9]\d{7}$/.test(b.phone)||
    !['web','qr'].includes(b.channel))return fail(422,'Нэр, 8 оронтой утас, баталгаажуулалтаа шалгана уу.')
  const requestKey='store:'+b.key
  const lookup=()=>db.prepare(
    'SELECT o.id,o.name,o.qty,o.amount,o.revision,c.customer_name,c.phone,c.channel FROM shop_orders o JOIN store_contacts c ON c.order_id=o.id AND c.shop_id=o.shop_id WHERE o.shop_id=? AND o.request_key=?'
  ).bind(row.id,requestKey).first()
  const replay=o=>o&&o.name===b.name&&o.qty===b.qty&&o.amount===b.amount&&o.revision===b.revision&&
    o.customer_name===b.customer.trim()&&o.phone===b.phone&&o.channel===b.channel?json({id:o.id,amount:o.amount}):stale()
  const previous=await lookup()
  if(previous)return replay(previous)
  const item=items.find(x=>x.name===b.name)
  const quote=price(item,b.qty)
  if(!quote||quote.amount!==b.amount||b.revision!==row.revision)return stale()
  const id=crypto.randomUUID()
  try{
    await db.batch([
      db.prepare('INSERT INTO shop_orders(id,shop_id,request_key,revision,name,qty,amount) SELECT ?,s.id,?,s.revision,?,?,? FROM shops s JOIN storefronts f ON f.shop_id=s.id LEFT JOIN shop_profiles p ON p.shop=s.id WHERE s.id=? AND s.revision=? AND f.slug=? AND f.enabled=1 AND f.version=? AND coalesce(p.active,1)=1 ON CONFLICT(shop_id,request_key) DO NOTHING')
        .bind(id,requestKey,item.name,b.qty,quote.amount,row.id,row.revision,slug,row.version),
      db.prepare('INSERT INTO store_contacts(order_id,shop_id,customer_name,phone,channel) SELECT id,shop_id,?,?,? FROM shop_orders WHERE shop_id=? AND id=?')
        .bind(b.customer.trim(),b.phone,b.channel,row.id,id)
    ])
  }catch(e){
    if(String(e).includes('stock_unavailable'))return fail(409,'Үлдэгдэл хүрэлцэхгүй. Хуудсаа шинэчилнэ үү.')
    throw e
  }
  return replay(await lookup())
}
