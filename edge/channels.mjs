import {automatic} from './dispatch.mjs'
import {enqueue,drainJobs} from './jobs.mjs'
const prefix='/api/signup/facebook/'
const enc=new TextEncoder()
const now=()=>Math.floor(Date.now()/1000)
const numeric=v=>typeof v==='string' && /^\d{1,32}$/.test(v)
const json=(value,status=200)=>Response.json(value,{status,headers:{'Cache-Control':'no-store'}})
const error=(detail,status=400)=>json({detail},status)
const redirect=(location,nonce='')=>new Response(null,{status:303,headers:{
  location,'Cache-Control':'no-store','Referrer-Policy':'no-referrer',
  'Set-Cookie':'__Host-fb='+nonce+'; Secure; HttpOnly; SameSite=Lax; Path=/; Max-Age='+(nonce?300:0)
}})
const fail=code=>redirect('/signup?error='+code)
const decode=str=>Uint8Array.from(atob(str),c=>c.charCodeAt(0))
const encode=arr=>{
  let text=''
  for(let i=0;i<arr.length;i+=8192)text+=String.fromCharCode(...arr.subarray(i,i+8192))
  return btoa(text)
}
async function seal(key,context,value,open=false){
  const iv=open?decode(value.split('.')[0]):crypto.getRandomValues(new Uint8Array(12))
  const options={name:'AES-GCM',iv,additionalData:enc.encode(context)}
  if(open)return JSON.parse(new TextDecoder().decode(await crypto.subtle.decrypt(options,key,decode(value.split('.')[1]))))
  const bytes=await crypto.subtle.encrypt(options,key,enc.encode(JSON.stringify(value)))
  return encode(iv)+'.'+encode(new Uint8Array(bytes))
}

export async function credentials(env,shopId,pageId){
  const version=env.META_GRAPH_API_VERSION||'v22.0'
  if(!numeric(pageId)||!numeric(env.META_APP_ID)||!/^v[0-9]+\.[0-9]+$/.test(version))throw Error('meta_config')
  const row=await env.DB.prepare("SELECT secret FROM fb_pages WHERE shop_id=? AND page_id=? AND status='active'").bind(shopId,pageId).first()
  if(!row)throw Error('page_inactive')
  const key=await crypto.subtle.importKey('raw',decode(env.FB_ENCRYPTION_KEY),'AES-GCM',false,['decrypt'])
  const token=await seal(key,'page:'+shopId+':'+pageId,row.secret,true)
  return {token,base:'https://graph.facebook.com/'+version+'/'}
}

export async function readPost(env,shopId,pageId,postId){
  if(!/^\d+_\d+$/.test(postId)||!postId.startsWith(pageId+'_'))return ''
  try{
    const {token,base}=await credentials(env,shopId,pageId)
    const r=await fetch(base+postId+'?fields=id,from,message',{headers:{authorization:'Bearer '+token},
      redirect:'manual',signal:AbortSignal.timeout(4000)})
    if(!r.ok)return ''
    const data=await r.json()
    return data.id===postId&&data.from?.id===pageId&&typeof data.message==='string'?data.message.slice(0,12000):''
  }catch{return ''}
}

async function webhook(req,env,url,ctx){
  if(!env.META_APP_SECRET || !(env.META_VERIFY_TOKEN?.length>=16))return error('unavailable',503)
  if(req.method==='GET'){
    const p=url.searchParams
    if(p.get('hub.mode')!=='subscribe'||p.get('hub.verify_token')!==env.META_VERIFY_TOKEN||!p.get('hub.challenge'))return error('denied',403)
    return new Response(p.get('hub.challenge'),{headers:{'Cache-Control':'no-store','Content-Type':'text/plain'}})
  }
  if(req.method!=='POST')return error('method',405)
  const sig=req.headers.get('x-hub-signature-256')||''
  if(!/^sha256=[a-f0-9]{64}$/.test(sig))return error('denied',403)
  if(Number(req.headers.get('content-length'))>1048576)return error('size',413)
  const raw=await req.arrayBuffer()
  if(raw.byteLength>1048576)return error('size',413)
  const key=await crypto.subtle.importKey('raw',enc.encode(env.META_APP_SECRET),{name:'HMAC',hash:'SHA-256'},false,['verify'])
  const bytes=Uint8Array.from(sig.slice(7).match(/../g),v=>parseInt(v,16))
  if(!await crypto.subtle.verify('HMAC',key,bytes,raw))return error('denied',403)
  let payload
  try{payload=JSON.parse(new TextDecoder().decode(raw))}catch{return error('payload')}
  if(payload?.object!=='page'||!Array.isArray(payload.entry))return error('payload')
  const rows=[],comments=[]
  // Aggregate only authenticated events. Never log provider values or identifiers.
  const validTarget=id=>Number.isSafeInteger(id)&&id>0||typeof id==='string'&&/^\d+(?:_\d+)?$/.test(id)
  const stats={invalidPage:0,disabled:0,other:0,missingSender:0,self:0,invalidTarget:0,empty:0}
  for(const entry of payload.entry){
    if(!numeric(entry?.id)){stats.invalidPage++;continue}
    if(Array.isArray(entry.changes)){
      for(const change of entry.changes){
        const v=change?.value
        if(change?.field!=='feed'||v?.item!=='comment'||v.verb!=='add'){stats.other++;continue}
        if(env.META_FEED_ENABLED!=='true'){stats.disabled++;continue}
        const sender=v.from?.id??v.sender_id
        if(!numeric(sender)|| (v.sender_id!=null&&String(v.sender_id)!==sender)){stats.missingSender++;continue}
        if(sender===entry.id){stats.self++;continue}
        if(!validTarget(v.comment_id)||!validTarget(v.post_id)){stats.invalidTarget++;continue}
        if(typeof v.message!=='string'||!v.message.trim()){stats.empty++;continue}
        comments.push({page:entry.id,id:String(v.comment_id),post:String(v.post_id),sender,text:v.message,created:Number.isSafeInteger(v.created_time)?v.created_time:0})
      }
    }
    if(!Array.isArray(entry.messaging))continue
    for(const event of entry.messaging){
      const mid=event?.message?.mid??event?.postback?.mid
      const text=event?.message?.text??event?.postback?.payload
      if(event?.message?.is_echo||event?.sender?.id===entry.id||event?.recipient?.id!==entry.id||!numeric(event?.sender?.id)||
         typeof mid!=='string'||!mid||typeof text!=='string'||!text)continue
      // Messenger timestamps are milliseconds. Unknown timestamps must not open a reply window.
      const ts=Number.isSafeInteger(event.timestamp)?Math.floor(event.timestamp/1000):0
      rows.push({page:entry.id,mid,sender:event.sender.id,text,created:ts>0&&ts<=now()?ts:0})
    }
  }

  if(comments.length||Object.values(stats).some(Boolean)){
    console.info('meta_feed_counts',{...stats,accepted:comments.length})
  }
  if(automatic(env)&&(rows.length||comments.length)){
    await enqueue(env,rows,comments)
    const work=drainJobs(env).catch(()=>console.warn('dispatch_backlog'))
    if(ctx?.waitUntil)ctx.waitUntil(work)
    else await work
    return new Response('EVENT_RECEIVED')
  }
  for(let i=0;i<rows.length;i+=100){
    await env.DB.prepare(`INSERT INTO fb_inbox(shop_id,page_id,mid,sender,text,created)
      SELECT p.shop_id,p.page_id,j.value->>'mid',j.value->>'sender',j.value->>'text',j.value->>'created'
      FROM json_each(?) AS j JOIN fb_pages p ON p.page_id=(j.value->>'page')
      WHERE p.status='active' ON CONFLICT(page_id,mid) DO NOTHING` )
      .bind(JSON.stringify(rows.slice(i,i+100))).run()
  }
  for(let i=0;i<comments.length;i+=100){
    await env.DB.prepare(`INSERT INTO fb_comments(shop_id,page_id,comment_id,post_id,sender,text,created)
      SELECT p.shop_id,p.page_id,j.value->>'id',j.value->>'post',j.value->>'sender',j.value->>'text',j.value->>'created'
      FROM json_each(?) AS j JOIN fb_pages p ON p.page_id=(j.value->>'page')
      WHERE p.status='active' ON CONFLICT(page_id,comment_id) DO NOTHING` )
      .bind(JSON.stringify(comments.slice(i,i+100))).run()
  }
  return new Response('EVENT_RECEIVED')
}

export async function channels(req,env,shop,body,ctx){
  const url=new URL(req.url)
  if(url.pathname==='/webhook')return webhook(req,env,url,ctx)
  if(!url.pathname.startsWith(prefix))return null
  if(!shop?.id)return error('workspace',403)
  const path=url.pathname.slice(prefix.length)
  const version=env.META_GRAPH_API_VERSION||'v22.0'
  const enabled=Boolean(/^v\d+\.\d+$/.test(version)&&numeric(env.META_APP_ID)&&numeric(env.META_LOGIN_CONFIG_ID)&&
    env.META_APP_SECRET&&env.META_VERIFY_TOKEN?.length>=16&&/^[A-Za-z0-9+/]{43}=$/.test(env.FB_ENCRYPTION_KEY))
  const db=(sql,...params)=>env.DB.prepare(sql).bind(...params)
  const get=req.method==='GET'
  if(path==='reply'&&(env.META_OUTBOUND_ENABLED!=='true'||env.META_TRIAL_ONLY==='true'))return error('fb_outbound_disabled',403)
  if(get&&path==='status'){
    const row=await db("SELECT page_id,name FROM fb_pages WHERE shop_id=? AND status='active'",shop.id).first()
    return json({enabled,facebook_id:row?.page_id||null,page_name:row?.name||null})
  }
  if(!enabled)return error('fb_unavailable',503)
  const key=await crypto.subtle.importKey('raw',decode(env.FB_ENCRYPTION_KEY),'AES-GCM',false,['encrypt','decrypt'])
  if(path==='reply'){
    if(req.method!=='POST'||req.headers.get('origin')!==env.APP_ORIGIN)return error('denied',403)
    if(typeof body?.mid!=='string'||!body.mid||typeof body.text!=='string'||!body.text.trim()||body.text.length>2000)return error('invalid_reply')
    const inbound=await db(`SELECT i.page_id,i.sender,p.secret FROM fb_inbox i
      JOIN fb_pages p ON p.page_id=i.page_id AND p.shop_id=i.shop_id
      WHERE i.shop_id=? AND i.mid=? AND i.created>? AND i.created<=? AND p.status='active'`,
      shop.id,body.mid,now()-86400+30,now()).first()
    if(!inbound)return error('fb_reply_unavailable',404)
    const token=await seal(key,'page:'+shop.id+':'+inbound.page_id,inbound.secret,true)
    // Reserve against the reviewed snapshot and the latest inbound in one statement.
    // Legacy manual replies and the automatic sender share this unique reservation.
    const reserved=body.reviewVersion!=null?
      await db(`INSERT OR IGNORE INTO fb_replies(shop_id,page_id,mid,status,created)
        SELECT i.shop_id,i.page_id,i.mid,'pending',unixepoch() FROM fb_inbox i
        JOIN shops s ON s.id=i.shop_id AND s.revision=?
        JOIN fb_pages p ON p.shop_id=i.shop_id AND p.page_id=i.page_id AND p.status='active' AND p.secret=?
        WHERE i.shop_id=? AND i.page_id=? AND i.mid=? AND i.sender=?
         AND i.created BETWEEN unixepoch()-86369 AND unixepoch()
         AND NOT EXISTS(SELECT 1 FROM shop_profiles WHERE shop=i.shop_id AND active=0)
         AND NOT EXISTS(SELECT 1 FROM fb_inbox n WHERE n.shop_id=i.shop_id AND n.page_id=i.page_id
           AND n.sender=i.sender AND (n.created>i.created OR (n.created=i.created AND n.rowid>i.rowid)))
         AND NOT EXISTS(SELECT 1 FROM fb_dispatch d WHERE d.shop_id=i.shop_id AND d.page_id=i.page_id
           AND d.kind='message' AND d.mid=i.mid AND d.status IN ('pending','sent','unconfirmed'))`,
         body.reviewVersion,inbound.secret,shop.id,body.reviewPage,body.mid,inbound.sender).run():
      await db(`INSERT OR IGNORE INTO fb_replies(shop_id,page_id,mid,status,created)
        VALUES(?,?,?,'pending',?)`,shop.id,inbound.page_id,body.mid,now()).run()
    if(!reserved.meta.changes)return error('fb_reply_already_attempted',409)
    if(automatic(env)){
      await db("INSERT INTO conversations(shop,thread,takeover,reason,updated) VALUES(?,?,1,'operator',unixepoch()) ON CONFLICT(shop,thread) DO UPDATE SET takeover=1,reason='operator',updated=unixepoch()",shop.id,'facebook:'+inbound.sender).run()
    }
    let status='unconfirmed'
    try{
      const result=await graph(inbound.page_id+'/messages',token,{
        messaging_type:'RESPONSE',recipient:JSON.stringify({id:inbound.sender}),
        message:JSON.stringify({text:body.text.trim()})})
      if(result.message_id&&result.recipient_id===inbound.sender)status='sent'
    }catch{ /* A timeout can occur after delivery. Keep the reservation. */ }
    await db('UPDATE fb_replies SET status=? WHERE shop_id=? AND page_id=? AND mid=?',
      status,shop.id,inbound.page_id,body.mid).run()
    return status==='sent'?json({status}):error('fb_reply_unconfirmed',502)
  }
  const common={client_id:env.META_APP_ID,redirect_uri:env.APP_ORIGIN+prefix+'callback'}
  const browser=req.headers.get('cookie')?.match(/(?:^|;\s*)__Host-fb=([\da-f-]{36})(?:;|$)/)?.[1]
  if(get&&path==='start'){
    const state=crypto.randomUUID(),nonce=crypto.randomUUID()
    await db('INSERT OR REPLACE INTO fb_flow(shop_id,state,browser,expires) VALUES(?,?,?,?)',shop.id,state,nonce,now()+300).run()
    return redirect('https://www.facebook.com/'+version+'/dialog/oauth?'+new URLSearchParams({...common,state,response_type:'code',config_id:env.META_LOGIN_CONFIG_ID}),nonce)
  }
  async function graph(route,token,form){
    const options={method:form?'POST':'GET',headers:token?{Authorization:'Bearer '+token}:{},
      body:form?new URLSearchParams(form):undefined,redirect:'manual',signal:AbortSignal.timeout(12000)}
    if(form)options.headers['Content-Type']='application/x-www-form-urlencoded'
    const endpoint='https://graph.facebook.com/'+version+'/'+route
    const r=await fetch(endpoint,options)
    const obj=await r.json()
    if(!r.ok||obj.error){
      const code=obj.error?.code
      const safe=[4,17,32,613].includes(code)?'fb_rate':code===190?'fb_token_expired':
        [10,200].includes(code)?'fb_missing_permissions':''
      throw new Error(safe)
    }
    return obj
  }
  if(get&&path==='callback'){
    const state=url.searchParams.get('state')
    if(!browser||!state)return fail('fb_session_expired')
    const used=await db("UPDATE fb_flow SET state='' WHERE shop_id=? AND browser=? AND state=? AND expires>? AND choices IS NULL",shop.id,browser,state,now()).run()
    if(!used.meta.changes)return fail('fb_session_expired')
    const code=url.searchParams.get('code')
    if(!code||url.searchParams.has('error'))return fail('fb_access_denied')
    let stage='fb_exchange'
    try{
      const {access_token:token}=await graph('oauth/access_token',null,{...common,code,client_secret:env.META_APP_SECRET.trim()})
      if(!token)return fail(stage)
      stage='fb_permissions'
      const perms=await graph('me/permissions',token)
      const granted=new Set(perms.data.filter(p=>p.status==='granted').map(p=>p.permission))
      if(!['pages_show_list','pages_messaging','pages_manage_metadata','pages_read_engagement'].every(p=>granted.has(p)))return fail('fb_missing_permissions')
      const feed=env.META_FEED_ENABLED==='true'&&granted.has('pages_read_user_content')&&granted.has('pages_manage_engagement')
      stage='fb_accounts'
      const pages=[]
      let cursor=''
      for(let i=0;i<5;i++){
        const batch=await graph('me/accounts?fields=id,name,access_token,tasks&limit=100'+cursor,token)
        for(const p of batch.data)if(numeric(p.id)&&p.tasks?.includes('MANAGE')&&p.access_token)pages.push({id:p.id,name:p.name,token:p.access_token,feed})
        if(!batch.paging?.next)break
        if(!batch.paging.cursors?.after||i===4)return fail(stage)
        cursor='&after='+encodeURIComponent(batch.paging.cursors.after)
      }
      if(!pages.length)return fail('fb_no_pages')
      stage='fb_storage'
      const choices=await seal(key,'choices:'+shop.id+':'+browser,pages)
      const updated=await db("UPDATE fb_flow SET choices=? WHERE shop_id=? AND browser=? AND state=''",choices,shop.id,browser).run()
      if(!updated.meta.changes)return fail('fb_session_expired')
      return redirect('/signup?step=facebook',browser)
    }catch(e){return fail(['fb_rate','fb_token_expired','fb_missing_permissions'].includes(e.message)?e.message:stage)}
  }
  const connect=path==='connect'&&req.method==='POST'
  if(!connect&&!(get&&path==='pages'))return error('method',405)
  if(connect&&(req.headers.get('origin')!==env.APP_ORIGIN||!numeric(body?.page_id)))return error('denied',403)
  const flow=browser&&await db((connect?'DELETE FROM':'SELECT choices FROM')+
    ' fb_flow WHERE shop_id=? AND browser=? AND expires>? AND choices IS NOT NULL'+(connect?' RETURNING choices':''),shop.id,browser,now()).first()
  if(!flow)return error('fb_session_expired',409)
  const pages=await seal(key,'choices:'+shop.id+':'+browser,flow.choices,true)
  if(!connect)return json({pages:pages.map(({id,name})=>({id,name}))})
  const selected=pages.find(p=>p.id===body.page_id)
  if(!selected)return error('fb_missing_permissions',403)
  const {id,name,token}=selected
  const secret=await seal(key,'page:'+shop.id+':'+id,token)
  try{
    if((await graph('me?fields=id',token)).id!==id)return error('fb_missing_permissions',403)
  }catch{return error('fb_temp_error',502)}
  const reserved=await db("INSERT OR IGNORE INTO fb_pages VALUES(?,?,?,?,'pending')",shop.id,id,name,secret).run()
  if(!reserved.meta.changes){
    const same=await db('SELECT status FROM fb_pages WHERE shop_id=? AND page_id=?',shop.id,id).first()
    if(!same)return error('fb_page_already_connected',409)
  }
  try{
    const r=await graph(id+'/subscribed_apps',token,{subscribed_fields:'messages,messaging_postbacks'+(selected.feed&&env.META_FEED_ENABLED==='true'?',feed':'')})
    if(!r.success)throw Error('provider')
  }catch{
    await db("DELETE FROM fb_pages WHERE shop_id=? AND secret=? AND status='pending'",shop.id,secret).run()
    return error('fb_page_subscribe_failed',502)
  }
  const saved=await db("UPDATE fb_pages SET status='active',name=?,secret=? WHERE shop_id=? AND page_id=?",name,secret,shop.id,id).run()
  return saved.meta.changes?json({facebook_id:id,page_name:name}):error('fb_temp_error',409)
}




// Page checks are authenticated, read-only against Meta and scoped to the current shop.
export async function runPageCheck(env,shop,page){
 const row=await env.DB.prepare(`INSERT INTO page_checks(shop,page,status,checked)
 SELECT shop_id,page_id,'checking',unixepoch() FROM fb_pages
 WHERE shop_id=? AND page_id=? AND status='active' RETURNING id,shop,page`).bind(shop,page).first()
 if(!row)return false
 let status='key_error',messages=0,feed=0,postOK=0
 try{
   const {token,base}=await credentials(env,row.shop,row.page)
   status='network'
   const read=async (route,step,body)=>{
     status=step+'_fetch'
     const res=await fetch(base+route,{method:body?'POST':'GET',body,headers:{authorization:'Bearer '+token},redirect:'manual',signal:AbortSignal.timeout(6000)})
     status=step+'_http_'+res.status
     const data=await res.json()
     if(!res.ok||data.error){
       status=step+'_'+(({190:'expired',10:'permissions',200:'permissions',100:'invalid_object',4:'rate_limit'})[data.error?.code]||'graph_error')
       throw Error('graph')
     }
     return data
   }
   const me=await read('me?fields=id','me')
   if(me.id!==row.page)status='page_mismatch'
   else {
     const list=await read(row.page+'/subscribed_apps?fields=id,subscribed_fields','sub')
     const item=list.data?.find(a=>a.id===env.META_APP_ID)
     messages=Number(item?.subscribed_fields?.includes('messages')===true)
     feed=Number(item?.subscribed_fields?.includes('feed')===true)
     status=item?'verified':'not_subscribed'
     if(item){
       const res=await fetch(base+env.META_APP_ID+'/subscriptions',{
        headers:{authorization:'Bearer '+env.META_APP_ID+'|'+env.META_APP_SECRET},redirect:'manual',signal:AbortSignal.timeout(5500)})
       if(!res.ok){status='app_check_'+res.status;throw Error()}
       const info=(await res.json()).data?.find(x=>x.object==='page')
       const fields=info?.fields?.map(x=>x.name)||[]
       status=!info?'app_missing':info.callback_url!==env.APP_ORIGIN+'/webhook'?
         (info.callback_url?.includes('vercel.app')?'app_vercel':'app_other'):
         info.active===false?'app_disabled':!fields.includes('messages')?'app_messages_missing':
         !fields.includes('feed')?'app_feed_missing':'app_ready'
     }
   }
 }catch{/* provider payloads and tokens must never enter D1 or logs */}
 await env.DB.prepare('UPDATE page_checks SET status=?,messages=?,feed=?,post_ok=?,checked=unixepoch() WHERE id=?')
  .bind(status,messages,feed,postOK,row.id).run()
 return true
}
export async function resolvePhoto(env,shopId,pageId,photoId){
  if(!numeric(photoId))return ''
  try{
    const {token,base}=await credentials(env,shopId,pageId)
    const r=await fetch(base+photoId+'?fields=id,from,page_story_id',{headers:{authorization:'Bearer '+token},
      redirect:'manual',signal:AbortSignal.timeout(4000)})
    if(!r.ok)return ''
    const data=await r.json()
    return data.id===photoId&&data.from?.id===pageId&&/^\d+_\d+$/.test(data.page_story_id)&&
      data.page_story_id.startsWith(pageId+'_')?data.page_story_id:''
  }catch{return ''}
}
