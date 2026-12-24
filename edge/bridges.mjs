import {managedBot,telegramMessage} from './telegram.mjs'
import {quoteChat} from './catalog.mjs'

const respond=(status,data={ok:false})=>Response.json(data,{status,headers:{'cache-control':'no-store'}})
const validId=s=>typeof s==='string'&&/^[A-Za-z0-9_-]{1,100}$/.test(s)
const credential=s=>typeof s==='string'&&/^[A-Za-z0-9_-]{32,128}$/.test(s)
const identity=x=>Number.isSafeInteger(x)&&x>=0?String(x):validId(x)?x:null

// Never use page ids in message bodies to select a shop. Reused keys fail closed.
async function authorized(config,shop,provider,provided){
  if(!credential(provided)||!validId(shop)||!config)return false
  let records
  try { records=JSON.parse(config) } catch { return false }
  if(!records||!Object.hasOwn(records,shop))return false
  const expected=records[shop]?.[provider]
  if(!credential(expected))return false
  const tokens=Object.values(records).flatMap(x=>[x?.telegram,x?.manychat])
  if(tokens.filter(x=>x===expected).length!==1)return false
  const digest=async x=>new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(x)))
  const [a,b]=await Promise.all([digest(expected),digest(provided)])
  let mismatch=0
  for(let i=0;i<a.length;i++)mismatch|=a[i]^b[i]
  return mismatch===0
}

export async function bridges(req,env){
  const url=new URL(req.url)
  const telegram=url.pathname.match(/^\/telegram\/webhook\/([\w-]{1,100})$/)
  if(!telegram&&url.pathname!=='/api/manychat')return null
  if(req.method!=='POST')return respond(405)
  if(url.search||url.protocol!=='https:'||url.origin!==env.APP_ORIGIN)return respond(403)
  const provider=telegram?'telegram':'manychat'
  const shop=telegram?telegram[1]:req.headers.get('x-gerege-shop')
  const key=telegram?req.headers.get('x-telegram-bot-api-secret-token'):
    req.headers.get('authorization')?.match(/^Bearer ([\w-]+)$/i)?.[1]
  let bot=null
  if(!await authorized(env.BRIDGE_SECRETS_JSON,shop,provider,key)){
    if(!telegram||!/^tg_[a-f0-9]{32}$/.test(key||''))return respond(403)
    try{bot=await managedBot(env,shop,key)}catch{return respond(503)}
    if(!bot)return respond(403)
  }
  if(req.headers.get('content-type')?.split(';')[0]!=='application/json')return respond(415)
  const size=Number(req.headers.get('content-length'))
  if(!Number.isInteger(size)||size<=0||size>32768)return respond(413)
  const body=await req.json().catch(()=>null)
  if(!body||typeof body!=='object'||Array.isArray(body))return respond(400)
  if([body.page_id,body.shop_id,body.workspace_id].some(x=>x!=null&&x!==shop))return respond(403)
  const msg=telegram?body.message:body
  if(telegram&&(!msg?.text||msg.chat?.type!=='private'||msg.from?.is_bot))return respond(200,{ok:true,ignored:true})
  const sender=identity(telegram?msg.chat.id:msg.subscriber_id)
  const id=identity(telegram?body.update_id:body.event_id)
  const text=typeof msg.text==='string'?msg.text.trim():''
  if(bot){
    if(!Number.isSafeInteger(body.update_id)||body.update_id<0||!Number.isSafeInteger(msg.chat.id)||
        msg.chat.id<1||msg.from?.id!==msg.chat.id||!text||text.length>2000)return respond(200,{ok:true,ignored:true})
    try{return await telegramMessage(env,bot,id,sender,text,msg.date)}catch{return respond(503)}
  }
  if(!id||!sender||!text||text.length>2000)return respond(422)
  try{
    const db=(sql,...args)=>env.DB.prepare(sql).bind(...args)
    const thread=provider+':'+sender
    const owner=await db('SELECT catalog,COALESCE((SELECT active FROM shop_profiles WHERE shop=shops.id),1) active FROM shops WHERE id=?',shop).first()
    if(!owner)return respond(403)
    const state=await db('SELECT takeover FROM conversations WHERE shop=? AND thread=?',shop,thread).first()
    const previous=await db('SELECT message FROM bridge_events WHERE shop=? AND provider=? AND sender=? ORDER BY created DESC,rowid DESC LIMIT 1',shop,provider,sender).first()
    const quote=!owner.active||state?.takeover?null:quoteChat(JSON.parse(owner.catalog),text,previous?.message??'')
    const saved=await db(
      'INSERT INTO bridge_events(shop,provider,event_id,sender,message,reply,created) VALUES(?,?,?,?,?,?,?) ON CONFLICT(shop,provider,event_id) DO NOTHING',
      shop,provider,id,sender,text,quote?.reply??null,Math.floor(Date.now()/1000)
    ).run()
    if(saved.meta.changes!==1)return respond(200,{ok:true,duplicate:true})
    // This is an inbound bridge. Never call an external API or confirm an order.
    return respond(200,{ok:true,reply:quote?.reply??null,review:!quote})
  }catch{return respond(503)}
}
