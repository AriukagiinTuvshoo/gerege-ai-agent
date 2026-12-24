import {quoteChat} from './catalog.mjs'

const json=(data,status=200)=>Response.json(data,{status,headers:{'Cache-Control':'no-store'}})
const fail=(detail,status=422)=>json({detail},status)
const enc=new TextEncoder()
const decode=s=>Uint8Array.from(atob(s),x=>x.charCodeAt(0))
const encode=b=>btoa(String.fromCharCode(...new Uint8Array(b)))
const digest=async key=>encode(await crypto.subtle.digest('SHA-256',enc.encode(key)))
const sql=(env,s,...args)=>env.DB.prepare(s).bind(...args)
const getBot=(env,shop)=>sql(env,'SELECT * FROM telegram_bots WHERE shop=?',shop).first()
const webhook=(env,shop)=>env.APP_ORIGIN+'/telegram/webhook/'+shop
const now=()=>Math.floor(Date.now()/1000)
const tokenPattern=/^[1-9]\d{4,15}:[A-Za-z0-9_-]{30,100}$/

// Authenticated encryption binds a stored token to this workspace and bot.
async function crypt(env,shop,bot,value,open=false){
  const key=await crypto.subtle.importKey('raw',decode(env.FB_ENCRYPTION_KEY),'AES-GCM',false,[open?'decrypt':'encrypt'])
  const iv=open?decode(value.split('.')[0]):crypto.getRandomValues(new Uint8Array(12))
  const opts={name:'AES-GCM',iv,additionalData:enc.encode('telegram:'+shop+':'+bot)}
  if(open)return new TextDecoder().decode(await crypto.subtle.decrypt(opts,key,decode(value.split('.')[1])))
  return encode(iv)+'.'+encode(await crypto.subtle.encrypt(opts,key,enc.encode(value)))
}
async function api(token,method,payload={}){
  if(!tokenPattern.test(token))throw Error('credentials')
  const res=await fetch('https://api.telegram.org/bot'+token+'/'+method,{
    method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(payload),
    redirect:'manual',signal:AbortSignal.timeout(6000)
  })
  const data=await res.json()
  if(!res.ok||data?.ok!==true)throw Error('provider')
  return data.result
}
export async function telegramSettings(req,env,shop,b){
  if(!shop?.id||[b?.id,b?.shop_id,b?.page_id,b?.workspace_id].some(v=>v!=null&&v!==shop.id))return fail('Эрхгүй.',403)
  const id=shop.id
  try{
    const row=await getBot(env,id)
    if(req.method==='GET'){
      const last=await sql(env,'SELECT status,updated FROM telegram_delivery WHERE shop=? ORDER BY updated DESC,rowid DESC LIMIT 1',id).first()
      return json({shop:id,name:shop.name,bot:row?.username||null,state:row?.state||'off',last:last||null})
    }
    if(req.method!=='POST'||b?.id!==id)return fail('Дэлгүүрээ шалгана уу.',403)
    if(b.action==='preview'){
      if(typeof b.text!=='string'||!b.text.trim()||b.text.length>500)return fail('Мессежээ оруулна уу.')
      return json({reply:preview(JSON.parse(shop.catalog),b.text.trim()).reply})
    }
    if(b.action==='connect'){
      if(!/^https:\/\//.test(env.APP_ORIGIN)||!env.FB_ENCRYPTION_KEY)return fail('Серверийн тохиргоо дутуу.',503)
      if(typeof b.token!=='string'||!tokenPattern.test(b.token)||b.confirm!==true)return fail('BotFather токен болон зөвшөөрлөө шалгана уу.')
      const bot=await api(b.token,'getMe')
      if(!bot?.is_bot||!/^\w{1,64}$/.test(bot.username||'')||String(bot.id)!==b.token.split(':')[0])return fail('Ботын мэдээлэл таарахгүй байна.')
      const info=await api(b.token,'getWebhookInfo')
      if(info?.url!==''&&info?.url!==webhook(env,id))return fail('Бот өөр системд холбогдсон байна. Холболтыг хуучин системээс салгана уу.',409)
      const secret='tg_'+crypto.randomUUID().replaceAll('-','')
      const hash=await digest(secret)
      const cipher=await crypt(env,id,bot.id,b.token)
      const changed=await sql(env,`INSERT OR IGNORE INTO telegram_bots(shop,bot_id,username,ciphertext,digest,state)
        VALUES(?,?,?,?,?,'setting') ON CONFLICT(shop) DO UPDATE SET username=excluded.username,
        ciphertext=excluded.ciphertext,digest=excluded.digest,state='setting',updated=unixepoch()
        WHERE telegram_bots.bot_id=excluded.bot_id AND (telegram_bots.state!='setting' OR telegram_bots.updated<unixepoch()-60)`,
        id,String(bot.id),bot.username,cipher,hash).run()
      if(!changed.meta.changes)return fail('Холболт давхардлаа. Одоогийн бот болон төлөвийг шалгана уу.',409)
      let success=false
      try{
        success=await api(b.token,'setWebhook',{url:webhook(env,id),secret_token:secret,allowed_updates:['message'],max_connections:1})===true
      }finally{
        await sql(env,'UPDATE telegram_bots SET state=?,updated=unixepoch() WHERE shop=? AND digest=?',success?'active':'paused',id,hash).run()
      }
      if(!success)throw Error('setup')
      return json({ok:true})
    }
    if(!row)return fail('Эхлээд ботоо холбоно уу.',409)
    if(b.action!=='check'&&b.action!=='disconnect')return fail('Танигдаагүй үйлдэл.')
    const token=await crypt(env,id,row.bot_id,row.ciphertext,true)
    const info=await api(token,'getWebhookInfo')
    const linked=info?.url===webhook(env,id)
    if(b.action==='check')return json({connected:linked&&row.state==='active',pending:info.pending_update_count||0})
    if(b.confirm!==true||row.state==='setting'&&row.updated>now()-60)return fail('Төлөв болон зөвшөөрлөө шалгана уу.',409)
    const lock=await sql(env,"UPDATE telegram_bots SET state='setting',updated=unixepoch() WHERE shop=? AND digest=? AND (state!='setting' OR updated<unixepoch()-60)",id,row.digest).run()
    if(!lock.meta.changes)return fail('Төлөв өөрчлөгдлөө.',409)
    try{
      if(linked&&await api(token,'deleteWebhook')!==true)throw Error('disconnect')
      await sql(env,'DELETE FROM telegram_bots WHERE shop=? AND digest=?',id,row.digest).run()
    }catch{
      await sql(env,"UPDATE telegram_bots SET state='paused' WHERE shop=? AND digest=?",id,row.digest).run()
      throw Error('paused')
    }
    return json({ok:true})
  }catch{return fail('Telegram холболт амжилтгүй. BotFather токен, сүлжээ болон холболтын төлөвөө шалгана уу.',502)}
}

function preview(catalog,text,prior=''){
  if(/^\/(start|menu|catalog)$|^бараа$/iu.test(text)){
    const list=catalog.filter(x=>!x.requires_confirmation&&!x.offer).map(x=>x.name+' — '+x.price.toLocaleString('en-US')+'₮')
    return {reply:list.length?'Сайн байна уу! 😊\n'+list.slice(0,24).join('\n')+'\nНэр, ширхгээ бичнэ үү. Жишээ нь 2 '+catalog.find(x=>!x.requires_confirmation&&!x.offer).name:'Барааны мэдээллийг ажилтнаас лавлана уу.'}
  }
  if(/^\/(cancel)$|^цуцал(?:ъя|лаа)?$/iu.test(text))return {reply:'Үнийн саналыг хаалаа. Өмнө бүртгэсэн захиалга хэвээр байна.'}
  const q=quoteChat(catalog,text,prior)
  const item=catalog.find(x=>x.name===q?.item)
  if(!q||item?.requires_confirmation||item?.offer)return {reply:'Ажилтнаас тодруулна уу. Барааны жагсаалтыг /menu командаар харна уу.'}
  if(item&&Number.isSafeInteger(q.total)&&q.total>0&&Number.isInteger(q.qty))return {...q,reply:q.reply+'\nЗахиалах бол 15 минутын дотор «Тийм» гэж бичнэ үү. Цуцлах бол /cancel.'}
  return {reply:q.reply}
}

// Managed bots are distinct from legacy inbound-only integrations.
export async function managedBot(env,shop,key){
  const row=await sql(env,"SELECT * FROM telegram_bots WHERE shop=? AND digest=? AND state='active'",shop,await digest(key)).first()
  return row||null
}
const enabled=`EXISTS(SELECT 1 FROM telegram_bots WHERE shop=? AND digest=? AND state='active')
 AND COALESCE((SELECT active FROM shop_profiles WHERE shop=?),1)=1
 AND COALESCE((SELECT takeover FROM conversations WHERE shop=? AND thread=?),0)=0`

export async function telegramMessage(env,bot,id,sender,text,ts){
  const shop=bot.shop,thread='telegram:'+sender
  const db=(s,...a)=>sql(env,s,...a)
  const guard=[shop,bot.digest,shop,shop,thread]
  const saved=await db(`INSERT OR IGNORE INTO bridge_events(shop,provider,event_id,sender,message,created)
    VALUES(?,'telegram',?,?,?,unixepoch())`,shop,id,sender,text).run()
  if(!saved.meta.changes)return json({ok:true,duplicate:true})
  const update=async status=>db(`INSERT OR REPLACE INTO telegram_delivery(shop,event_id,status) VALUES(?,?,?)`,shop,id,status).run()
  const hold=async()=>{await update('held');return json({ok:true,review:true})}
  try{
    const owner=await db('SELECT catalog,revision FROM shops WHERE id=? AND '+enabled,shop,...guard).first()
    if(!owner||!Number.isSafeInteger(ts)||ts<bot.updated||ts<now()-900||ts>now()+30)return await hold()
    const prev=await db(`SELECT event_id,message FROM bridge_events WHERE shop=? AND provider='telegram' AND sender=?
      ORDER BY created DESC,rowid DESC LIMIT 1 OFFSET 1`,shop,sender).first()
    const confirming=/^(?:тийм|tiim|yes|\/confirm)[.!]?$/iu.test(text)
    const catalog=JSON.parse(owner.catalog)
    let reply
    if(confirming){
      const quote=await db('SELECT * FROM telegram_quotes WHERE shop=? AND sender=? AND event_id=? AND revision=? AND expires>unixepoch()',
        shop,sender,prev?.event_id||'',owner.revision).first()
      reply='Идэвхтэй үнийн санал алга. Барааны нэр, ширхгээ дахин бичнэ үү.'
      if(quote){
        const order=crypto.randomUUID()
        try{
          const created=await db(`INSERT INTO shop_orders(id,shop_id,request_key,revision,name,qty,amount)
            SELECT ?,q.shop,q.request_key,q.revision,q.name,q.qty,q.amount FROM telegram_quotes q JOIN shops s ON q.shop=s.id
            WHERE q.shop=? AND q.sender=? AND q.request_key=? AND q.revision=s.revision AND q.expires>unixepoch()
            AND EXISTS(SELECT 1 FROM telegram_delivery WHERE shop=q.shop AND event_id=q.event_id AND status='sent')
            AND `+enabled+` ON CONFLICT(shop_id,request_key) DO NOTHING`,order,shop,sender,quote.request_key,...guard).run()
          if(created.meta.changes)reply='Захиалга бүртгэгдлээ. '+quote.name+' × '+quote.qty+' · '+quote.amount.toLocaleString('en-US')+'₮. Төлбөр хүлээж байна. Дугаар '+order.slice(0,8)
        }catch(e){
          if(!String(e.message).includes('stock_unavailable'))throw e
          reply='Барааны үлдэгдэл хүрэлцэхгүй тул захиалга үүсгээгүй. Тоогоо багасгаад дахин шалгана уу.'
        }
      }
    }else{
      const q=preview(catalog,text,prev?.message)
      reply=q.reply
      if(q.total){
        await db(`INSERT OR REPLACE INTO telegram_quotes(shop,sender,event_id,name,qty,amount,revision,request_key,expires)
          VALUES(?,?,?,?,?,?,?,?,unixepoch()+900)`,shop,sender,id,q.item,q.qty,q.total,owner.revision,thread+':'+crypto.randomUUID()).run()
      }
    }
    const token=await crypt(env,shop,bot.bot_id,bot.ciphertext,true)
    if(!await db('SELECT 1 WHERE '+enabled,...guard).first())return await hold()
    await update('reserved')
    // Never retry an ambiguous provider response. Dedup also covers confirmations.
    try{
      const sent=await api(token,'sendMessage',{chat_id:sender,text:reply})
      if(!sent?.message_id)throw Error('unconfirmed')
    }catch{await update('unknown');return json({ok:true,review:true})}
    await update('sent')
    await db("UPDATE bridge_events SET reply=? WHERE shop=? AND provider='telegram' AND event_id=?",reply,shop,id).run()
    return json({ok:true})
  }catch{await update('failed');return json({ok:true,review:true})}
}
