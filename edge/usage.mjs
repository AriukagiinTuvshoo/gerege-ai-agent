// Ulaanbaatar calendar day. Usage samples cover dispatch operations, not the whole account.
const day=()=>Math.floor((Date.now()/1000+28800)/86400)
export function meteredEnv(env,shop){
 const start=Date.now(),bucket=day()
 let reads=0,writes=0,measured=0,duplicates=0,flushed=false
 function wrap(stmt,claim){
   return {
    bind:(...args)=>wrap(stmt.bind(...args),claim),
    async all(){return record(await stmt.all())},
    async first(column){const row=record(await stmt.all()).results[0];return column?row?.[column]??null:row??null},
    async run(){const result=record(await stmt.run());if(claim&&result.meta?.changes===0)duplicates++;return result}
   }
 }
 function record(result){
   if(Number.isFinite(result.meta?.rows_read)&&Number.isFinite(result.meta?.rows_written)){
     reads+=result.meta.rows_read;writes+=result.meta.rows_written;measured=1
   }
   return result
 }
 return {...env,DB:{prepare:sql=>wrap(env.DB.prepare(sql),/INSERT OR IGNORE INTO fb_dispatch/i.test(sql))},
   async flush(){
     if(flushed)return
     flushed=true
     await env.DB.prepare(`INSERT INTO usage_daily(shop,day,samples,reads,writes,measured,elapsed,duplicates)
      VALUES(?,?,1,?,?,?,?,?) ON CONFLICT(shop,day) DO UPDATE SET samples=samples+1,reads=reads+excluded.reads,
      writes=writes+excluded.writes,measured=measured+excluded.measured,elapsed=elapsed+excluded.elapsed,
      duplicates=duplicates+excluded.duplicates`).bind(shop,bucket,reads,writes,measured,Math.max(0,Date.now()-start),duplicates).run()
   }}
}
export function aiLimit(env){
 const n=Number(env.AI_SHOP_LIMIT??20)
 return Number.isSafeInteger(n)&&n>=0&&n<=500?n:20
}
export async function increment(db,shop,field,cap=Number.MAX_SAFE_INTEGER){
 if(!['handoffs','ai_calls'].includes(field)||cap<=0)return false
 const result=await db.prepare(`INSERT INTO usage_daily(shop,day,${field}) VALUES(?,?,1)
 ON CONFLICT(shop,day) DO UPDATE SET ${field}=${field}+1 WHERE ${field}<?`).bind(shop,day(),cap).run()
 return result.meta.changes===1
}
export async function usage(env,id){
 const bucket=day(),since=bucket*86400-28800
 const row=await env.DB.prepare(`SELECT
 (SELECT count(*) FROM (SELECT DISTINCT page_id,sender FROM fb_inbox WHERE shop_id=? AND created>=?)) conversations,
 (SELECT count(*) FROM shop_orders o JOIN bot_quotes q ON q.shop=o.shop_id AND q.order_id=o.id WHERE o.shop_id=? AND o.created>=? AND o.status!='cancelled') orders,
 count(*) FILTER(WHERE status='sent') accepted,count(*) FILTER(WHERE status='failed' OR public_status='failed') failed,
 count(*) FILTER(WHERE status='unconfirmed' OR public_status='unconfirmed') AS unknown
 FROM fb_dispatch WHERE shop_id=? AND created>=?`).bind(id,since,id,since,id,since).first()
 const m=await env.DB.prepare('SELECT * FROM usage_daily WHERE shop=? AND day=?').bind(id,bucket).first()
 return {...row,aiLimit:aiLimit(env),aiCalls:m?.ai_calls??0,handoffs:m?.handoffs??0,
  duplicateAttempts:m?.duplicates??0,latencyMs:m?.samples?Math.round(m.elapsed/m.samples):null,
  rowsRead:m?.measured?m.reads:null,rowsWritten:m?.measured?m.writes:null}
}
