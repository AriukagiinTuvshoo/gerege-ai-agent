import {planReply,canSend} from './autopilot.mjs'


const now=()=>Math.floor(Date.now()/1000)
export const automatic=env=>env.META_AUTO_REPLY_ENABLED==='true'&&env.META_OUTBOUND_ENABLED==='true'
const inWindow=e=>Number.isSafeInteger(e.created)&&e.created<=now()&&e.created>now()-(e.kind==='comment'?604800:86400)+30
async function post(endpoint,token,payload){
  try{
    const r=await fetch(endpoint,{method:'POST',redirect:'manual',signal:AbortSignal.timeout(5500),
      headers:{authorization:'Bearer '+token,'content-type':'application/json'},body:JSON.stringify(payload)})
    if(!r.ok)return {status:r.status>=400&&r.status<500?'failed':'unconfirmed'}
    const data=await r.json()
    if(data.error)return {status:'failed'}
    if(payload.recipient){
      if(!data.message_id||!/^\d{1,32}$/.test(data.recipient_id)||payload.recipient.id&&data.recipient_id!==payload.recipient.id)return {status:'unconfirmed'}
      return {status:'sent',recipient:data.recipient_id}
    }
    return {status:data.id?'sent':'unconfirmed'}
  }catch{return {status:'unconfirmed'}}
}

// A pending reservation is deliberately never retried after an ambiguous delivery.
export async function dispatch(env,shop,e,credentials,engine={planReply,canSend}){
  if(!automatic(env)||e.sender===e.pageId||!inWindow(e))return
  const comment=e.kind==='comment'
  if(comment&&(env.META_FEED_ENABLED!=='true'||!e.postId?.startsWith(e.pageId+'_')||!/^\d+(?:_\d+)?$/.test(e.mid)))return
  const db=(sql,...args)=>env.DB.prepare(sql).bind(...args)
  const key=[shop,e.pageId,e.kind,e.mid]
  const where=' WHERE shop_id=? AND page_id=? AND kind=? AND mid=?'
  if(!await pilotAllows(env,shop,e))return
  const claimed=await db("INSERT OR IGNORE INTO fb_dispatch(shop_id,page_id,kind,mid,sender,created,status) VALUES(?,?,?,?,?,?,'pending')",...key,e.sender,e.created).run()
  if(!claimed.meta.changes)return
  const stop=state=>db('UPDATE fb_dispatch SET status=?,updated=unixepoch()'+where,state,...key).run()
  let plan,token,base
  // Recheck the trial window after network/AI waits without re-consuming the
  // one-time pilot claim. A valid confirmation can already have placed its order.
  const trialOpen=async()=>env.META_TRIAL_ONLY!=='true'||!!await db(`SELECT 1
    FROM pilot_targets p JOIN pilot_comment c ON c.shop=p.shop AND c.page=p.page AND c.post=p.post
    JOIN fb_dispatch d ON d.page_id=c.page AND d.shop_id=c.shop AND d.kind='comment' AND d.mid=c.mid
    WHERE p.shop=? AND p.page=? AND p.expires>unixepoch() AND c.started>unixepoch()-3600
      AND ((?='comment' AND c.mid=?) OR (?='message' AND d.recipient_id=? AND d.status='sent'))`,
      shop,e.pageId,e.kind,e.mid,e.kind,e.sender).first()
  const allowed=async()=>automatic(env)&&inWindow(e)&&await trialOpen()&&
    !!await db("SELECT 1 FROM fb_pages p WHERE p.shop_id=? AND p.page_id=? AND p.status='active' AND NOT EXISTS(SELECT 1 FROM conversations WHERE shop=p.shop_id AND thread=? AND takeover=1)",shop,e.pageId,'facebook:'+e.sender).first()&&
    await engine.canSend(env,shop,e,plan)===true
  try{
    plan=await engine.planReply(env,shop,e)
    if(!plan||typeof plan.reply!=='string'||!plan.reply.trim()||plan.reply.length>2000||!await allowed())return stop('skipped')
    const auth=await credentials(env,shop,e.pageId)
    token=auth.token;base=auth.base
    const r=await fetch(base+e.pageId+'/subscribed_apps?fields=id,subscribed_fields',{headers:{authorization:'Bearer '+token},redirect:'manual',signal:AbortSignal.timeout(4500)})
    if(!r.ok||!(await r.json()).data?.some(a=>a.id===env.META_APP_ID&&a.subscribed_fields?.includes('messages')&&(!comment||a.subscribed_fields.includes('feed'))))return stop('failed')
    if(!await allowed())return stop('skipped')
    if(!comment){
      const result=await db("INSERT OR IGNORE INTO fb_replies(shop_id,page_id,mid,status,created) VALUES(?,?,?,'pending',?)",shop,e.pageId,e.mid,now()).run()
      if(!result.meta.changes)return stop('skipped')
    }
  }catch{return stop('failed')}
  const payload=comment?{recipient:{comment_id:e.mid}}:{recipient:{id:e.sender},messaging_type:'RESPONSE'}
  const result=await post(base+e.pageId+'/messages',token,{...payload,message:{text:plan.reply.trim()}})
  await db('UPDATE fb_dispatch SET status=?,recipient_id=?,rule_id=?,updated=unixepoch()'+where,
    result.status,result.recipient??null,plan.ruleId??null,...key).run()
  if(!comment){
    await db('UPDATE fb_replies SET status=? WHERE shop_id=? AND page_id=? AND mid=?',result.status==='sent'?'sent':'unconfirmed',shop,e.pageId,e.mid).run()
    return
  }
  if(result.status!=='sent'||typeof plan.publicReply!=='string'||!plan.publicReply.trim()||plan.publicReply.length>2000||!await allowed())return
  await db("UPDATE fb_dispatch SET public_status='pending',updated=unixepoch()"+where,...key).run()
  const pub=await post(base+e.mid+'/comments',token,{message:plan.publicReply.trim()})
  await db('UPDATE fb_dispatch SET public_status=?,updated=unixepoch()'+where,pub.status,...key).run()
}
// In a live trial only the designated post and its confirmed Messenger recipient may progress.
export async function pilotAllows(env,shop,e){
 if(env.META_TRIAL_ONLY!=='true')return true
 const trial=await env.DB.prepare('SELECT post,expires FROM pilot_targets WHERE shop=? AND page=? AND expires>unixepoch() LIMIT 1').bind(shop,e.pageId).first()
 if(!trial)return false
 const target=trial.post
 if(!/^\d+_\d+$/.test(target)||!target.startsWith(e.pageId+'_')||trial.expires<=now()||
    !Number.isSafeInteger(trial.expires))return false
 const db=env.DB
 if(e.kind==='comment'){
   if(e.postId!==target||!/^gerege\s+test\s+үнэ\??$/iu.test(e.text.trim()))return false
   const claimed=await db.prepare(`INSERT OR IGNORE INTO pilot_comment(shop,page,post,mid,started)
   VALUES(?,?,?,?,unixepoch())`).bind(shop,e.pageId,target,e.mid).run()
   return claimed.meta.changes===1
 }
 if(!/^(?:2\s*(?:ш|ширхэг|sh)|тийм)[.!]?$/iu.test(e.text.trim()))return false
 return !!await db.prepare(`SELECT 1 FROM pilot_comment c JOIN fb_dispatch d
 ON c.shop=d.shop_id AND c.page=d.page_id AND c.mid=d.mid AND d.kind='comment'
 WHERE c.shop=? AND c.page=? AND c.post=? AND d.recipient_id=? AND d.status='sent'
 AND c.started>unixepoch()-3600 AND d.created<=?
 AND NOT EXISTS (SELECT 1 FROM bot_quotes q JOIN fb_dispatch m
 ON m.shop_id=q.shop AND m.page_id=q.page AND m.mid=q.mid AND m.kind=q.kind
 WHERE q.shop=c.shop AND q.page=c.page AND q.post=c.post AND q.order_id IS NOT NULL AND m.sender=d.recipient_id)`)
 .bind(shop,e.pageId,target,e.sender,e.created).first()
}
