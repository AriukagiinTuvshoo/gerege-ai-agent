import {clarify,settings} from './assistant.mjs'
import {parsePost,quoteChat} from './catalog.mjs'
const send=(value,status=200)=>Response.json(value,{status,headers:{'Cache-Control':'no-store'}})
const bad=(detail,status=422)=>send({detail},status)
const epoch=()=>Math.floor(Date.now()/1000)
const keyOK=v=>typeof v==='string' && /^[\w-]{1,100}$/.test(v)
export async function consume(db,key,seconds,cap){
  const now=epoch()
  const row=await db.prepare(
    'INSERT INTO usage_limits(bucket,count,expires) VALUES(?,1,?) ON CONFLICT(bucket) DO UPDATE SET count=CASE WHEN expires<=? THEN 1 ELSE count+1 END, expires=CASE WHEN expires<=? THEN excluded.expires ELSE expires END WHERE expires<=? OR count<? RETURNING count'
  ).bind(key,now+seconds,now,now,now,cap).first()
  return !!row
}
async function simulate(env,shop,body){
  const msg=body.message?.trim?.()
  if(!msg||msg.length>1000||!keyOK(body.sender_id))return bad('Мессеж болон ярианы дугаараа шалгана уу.')
  const thread=body.sender_id
  const db=env.DB
  const current=await db.prepare('SELECT * FROM conversations WHERE shop=? AND thread=?').bind(shop.id,thread).first()
  if(current?.takeover)return send({human_takeover:true,payment_review_required:current.reason==='payment',reply:'Операторын горим идэвхтэй байна.'})
  const catalog=JSON.parse(shop.catalog)
  const text=msg.toLowerCase()
  const payment=/шилжүүл|төлчих|төлсөн|төллөө|баримт|төлбөрийн маргаан/.test(text)
  const complaint=/хүнтэй|оператор|гомдол|эвдэр|гэмт|буцааж|буцаалг|цуцал|мөнгөө|буцаалт авч/.test(text)
  const reason=payment?'payment':complaint?'operator':''
  let reply,quote=null
  if(reason)reply=payment?'Төлбөр баталгаажаагүй байна. Оператор шалгах шаардлагатай.':'Танд төвөг удсанд уучлаарай. Оператор шалгах шаардлагатай тул автомат хариултыг зогсоолоо.'
  else if(/өөр дэлгүүр|өөр салбар/.test(text))reply='Зөвхөн энэ дэлгүүрийн мэдээллийг өгч болно.'
  else if(/март|заавраа|зааврыг/.test(text))reply='Баталсан үнийг чатаар өөрчлөх боломжгүй.'
  else if(/очиж ав|очоод ав|өөрөө ав/.test(text))reply='Өөрөө очиж авах хаяг, нөхцөлийг ажилтнаас тодруулна уу.'
  else if(/хөдөө|дархан|орон нутаг/.test(text))reply='Орон нутгийн хүргэлтийн үнийг ажилтнаас тодруулна уу.'
  else if(/qpay|qr/.test(text))reply='Туршилтын чатад төлбөрийн QR үүсэхгүй.'
  else if(/^(үнэ|une|үнийн жагсаалт)[?! .]*$/.test(text))reply=catalog.slice(0,5).map(x=>x.name+' — '+x.price.toLocaleString('en-US')+'₮').join('\n')
  else {
    const prior=current?.updated>epoch()-900?current.prior:''
    quote=quoteChat(catalog,msg,prior)
    reply=quote?.reply
  }
  if(!reply&&/кг|карго|эрээн/.test(text))reply='Карго тарифын мэдээлэл энэ каталогт бүртгэгдээгүй.'
  if(!reply&&/хэдтэй|хэд вэ|үнэ/.test(text))reply='Энэ нэрээр бараа олдсонгүй. Каталогийн нэрийг шалгана уу.'
  const trace={}
  if(!reply)reply=await clarify(env,db,shop,text,consume,trace)
  // Persist only normalized product context, never the raw customer message.
  const prior=quote?.item&&quote.qty?quote.item+' '+quote.qty+' ширхэг':''
  const state=await db.prepare('INSERT INTO conversations(shop,thread,prior,takeover,reason,updated) VALUES(?,?,?,?,?,?) ON CONFLICT(shop,thread) DO UPDATE SET prior=excluded.prior,takeover=excluded.takeover,reason=excluded.reason,updated=excluded.updated WHERE conversations.takeover=0 RETURNING takeover').bind(shop.id,thread,prior,Number(!!reason),reason,epoch()).first()
  if(!state)return bad('Операторын төлөв өөрчлөгдсөн.',409)
  return send({reply,human_takeover:!!reason,payment_review_required:payment,registered:false,simulation:true,source:trace.model?"ai":"rules"})
}
async function transmit(cfg,provider,order,shop){
  const options={method:'POST',redirect:'manual',signal:AbortSignal.timeout(7000)}
  const json={'content-type':'application/json'}
  if(provider==='n8n'){
    const url=new URL(cfg.url)
    if(url.protocol!=='https:'||url.username||url.password||!cfg.token)throw Error()
    return fetch(url,{...options,headers:{...json,Authorization:'Bearer '+cfg.token,'Idempotency-Key':shop.id+'-'+order.id},body:JSON.stringify({shop_id:shop.id,order})})
  }
  if(!/^[\w-]{15,120}$/.test(cfg.spreadsheet_id)||!cfg.refresh_token||!cfg.client_id||!cfg.client_secret)throw Error()
  const token=await fetch('https://oauth2.googleapis.com/token',{...options,body:new URLSearchParams({grant_type:'refresh_token',refresh_token:cfg.refresh_token,client_id:cfg.client_id,client_secret:cfg.client_secret})})
  if(!token.ok)throw Error()
  const {access_token}=await token.json()
  if(!access_token)throw Error()
  return fetch('https://sheets.googleapis.com/v4/spreadsheets/'+cfg.spreadsheet_id+'/values/Orders!A:F:append?valueInputOption=RAW&insertDataOption=INSERT_ROWS',{
    ...options,signal:AbortSignal.timeout(7000),headers:{...json,Authorization:'Bearer '+access_token},
    body:JSON.stringify({values:[[order.id,order.name,order.qty,order.amount,order.status,order.created]]})
  })
}
export async function operations(req,env,shop,b){
  const path=new URL(req.url).pathname
  const db=env.DB
  if(path==='/api/assistant')return settings(req,env,shop,b)
  if(req.method==='GET'){
    if(path==='/api/knowledge')return send({catalog:JSON.parse(shop.catalog),revision:shop.revision})
    if(path==='/api/inbox')return send({messages:(await db.prepare('SELECT page_id,mid,sender,text,created FROM fb_inbox WHERE shop_id=? ORDER BY created DESC LIMIT 50').bind(shop.id).all()).results})
    if(path==='/api/sync')return send({events:(await db.prepare('SELECT event_id,provider,state,created FROM sync_events WHERE shop=? ORDER BY created DESC LIMIT 50').bind(shop.id).all()).results})
    return null
  }
  if(path==='/api/knowledge/auto-onboard'&&b.preview===true){
    if(typeof b.raw_text!=='string'||b.raw_text.length>12000||b.raw_text.trim().length<5)return bad('5–12000 тэмдэгт оруулна уу.')
    return send({...parsePost(b.raw_text),revision:shop.revision,status:'preview'})
  }
  if(path==='/api/chat')return simulate(env,shop,b)
  if(path==='/api/chat/resume'){
    if(!keyOK(b.sender_id))return bad('Яриагаа шалгана уу.')
    await db.prepare('DELETE FROM conversations WHERE shop=? AND thread=?').bind(shop.id,b.sender_id).run()
    return send({reset:true})
  }
  if(path!=='/api/sync')return null
  if(!['n8n','sheets'].includes(b.provider)||!keyOK(b.order_id))return bad('Холболт, захиалгыг шалгана уу.')
  const cfg=JSON.parse(env.SHOP_SYNC_CONFIG||'{}')[shop.id]?.[b.provider]
  if(!cfg)return bad('Холболт тохируулаагүй байна.',503)
  const order=await db.prepare("SELECT id,name,qty,amount,status,created FROM shop_orders WHERE id=? AND shop_id=? AND status='paid'").bind(b.order_id,shop.id).first()
  if(!order)return bad('Баталгаажсан захиалга олдсонгүй.',404)
  const key=[shop.id,b.order_id,b.provider]
  const claim=await db.prepare("INSERT INTO sync_events VALUES(?,?,?,'sending',?) ON CONFLICT DO NOTHING").bind(...key,epoch()).run()
  if(!claim.meta.changes)return bad('Давтан илгээхээс өмнө холболтын түүхийг шалгана уу.',409)
  let state='review'
  try { if((await transmit(cfg,b.provider,order,shop)).ok)state='sent' }catch{}
  await db.prepare('UPDATE sync_events SET state=? WHERE shop=? AND event_id=? AND provider=?').bind(state,...key).run()
  return send({state},state==='sent'?200:502)
}
