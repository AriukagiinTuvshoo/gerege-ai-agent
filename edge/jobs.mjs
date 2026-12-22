import {credentials} from './channels.mjs'
import {automatic,dispatch} from './dispatch.mjs'
import {meteredEnv} from './usage.mjs'

// A single INSERT persists the inbox and its outbox together. Duplicate MIDs
// (including old inbox rows received while automation was off) cannot enqueue.
export async function enqueue(env,rows,comments){
  const events=[...comments.map(c=>({...c,kind:'comment',mid:c.id})),
    ...rows.map(m=>({...m,kind:'message'}))].sort((a,b)=>a.created-b.created)
  for(let i=0;i<events.length;i+=100){
    await env.DB.prepare("INSERT INTO fb_ingress(page,kind,mid,post,sender,text,created) SELECT value->>'page',value->>'kind',value->>'mid',value->>'post',value->>'sender',value->>'text',value->>'created' FROM json_each(?) ORDER BY key")
      .bind(JSON.stringify(events.slice(i,i+100))).run()
  }
}

const claim=String.raw`UPDATE fb_jobs SET state='working',updated=unixepoch()
  WHERE seq=(SELECT j.seq FROM fb_jobs j WHERE j.state='queued'
  AND NOT EXISTS(SELECT 1 FROM fb_jobs prior WHERE prior.shop=j.shop AND prior.page=j.page
    AND prior.kind=j.kind AND prior.sender=j.sender AND prior.seq<j.seq
    AND prior.state IN ('queued','working','unknown'))
  ORDER BY j.seq LIMIT ?) AND state='queued' RETURNING *`

async function processOne(env,j){
  const comment=j.kind==='comment'
  const row=await env.DB.prepare(comment?
    'SELECT text,post_id FROM fb_comments WHERE shop_id=? AND page_id=? AND comment_id=? AND sender=?':
    'SELECT text FROM fb_inbox WHERE shop_id=? AND page_id=? AND mid=? AND sender=?')
    .bind(j.shop,j.page,j.mid,j.sender).first()
  if(!row)return 'skipped'
  const event={kind:j.kind,mid:j.mid,pageId:j.page,postId:row.post_id??null,sender:j.sender,text:row.text,created:j.created}
  const sampled=await meteredEnv(env,j.shop)
  try{await dispatch(sampled,j.shop,event,credentials)}
  finally{await sampled.flush()}
  const result=await env.DB.prepare('SELECT status,public_status FROM fb_dispatch WHERE shop_id=? AND page_id=? AND kind=? AND mid=?')
    .bind(j.shop,j.page,j.kind,j.mid).first()
  if(!result)return 'skipped'
  if([result.status,result.public_status].some(x=>['pending','unconfirmed'].includes(x)))return 'unknown'
  return ['sent','failed','skipped'].includes(result.status)?result.status:'unknown'
}

// Recover unstarted jobs only. A crashed in-flight request may have reached
// Graph; quarantine its thread rather than automatically sending twice.
export async function drainJobs(env,limit=1){
  let processed=0
  await env.DB.prepare("UPDATE fb_jobs SET state='unknown',updated=unixepoch() WHERE state='working' AND updated<unixepoch()-?").bind(120).run()
  if(automatic(env)){
    const count=Number.isSafeInteger(limit)?Math.min(limit,2):1
    for(let i=0;i<count;i++){
      const j=await env.DB.prepare(claim).bind(1).first()
      if(!j)break
      let state='unknown'
      try{state=await processOne(env,j)}catch{console.warn('dispatch_result_unknown')}
      await env.DB.prepare("UPDATE fb_jobs SET state=?,updated=unixepoch() WHERE seq=? AND state='working'").bind(state,j.seq).run()
      processed++
    }
  }
  const totals=await env.DB.prepare("SELECT count(*) FILTER(WHERE state='queued') queued,count(*) FILTER(WHERE state='unknown') unknown FROM fb_jobs WHERE state IN (?,?)").bind('queued','unknown').first()
  return {processed,...totals}
}
