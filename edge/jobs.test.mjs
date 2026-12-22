import {drainJobs,enqueue} from './jobs.mjs'
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {createHmac} from 'node:crypto'
import {env,db,worker} from './fixture.mjs'

test('D1 outbox 1/5/20 signed bursts, cold recovery, replay, concurrent drains and quarantine', async t=>{
 const key=Buffer.alloc(32),iv=Buffer.alloc(12)
 const aes=await crypto.subtle.importKey('raw',key,'AES-GCM',false,['encrypt'])
 const cipher=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:Buffer.from('page:a:44')},aes,Buffer.from('"fixture"'))
 const secret=iv.toString('base64')+'.'+Buffer.from(cipher).toString('base64')
 db.prepare("INSERT INTO shops(id,name,owner,catalog) VALUES('a','Shop','A',?)").run(JSON.stringify([{name:'Chocolate',price:15000,fee:6000,free:3}]))
 db.prepare("INSERT INTO fb_pages VALUES('a','44','page',?,'active')").run(secret)
 db.exec("INSERT INTO autopilot(shop,page,enabled,excluded,since) VALUES('a','44',1,'[]',unixepoch()-120)")
 Object.assign(env,{META_APP_ID:'8',META_APP_SECRET:'mock',META_VERIFY_TOKEN:'fake_test_verify_token',
   FB_ENCRYPTION_KEY:key.toString('base64'),META_FEED_ENABLED:'true',META_OUTBOUND_ENABLED:'true',META_AUTO_REPLY_ENABLED:'true'})
 const sends=[]
 let queries=0,probes=0
 const prepare=env.DB.prepare
 env.DB.prepare=sql=>{queries++;return prepare(sql)}
 t.mock.method(globalThis,'fetch',async(url,opts)=>{
   assert.equal(opts.headers.authorization,'Bearer fixture')
   if(url.includes('subscribed_apps')){
     probes++
     return Response.json({data:[{id:'8',subscribed_fields:['feed','messages']}]})
   }
   const {recipient}=JSON.parse(opts.body)
   sends.push(recipient.id)
   if(recipient.id==='88')throw Error('ambiguous')
   return Response.json({message_id:'ok',recipient_id:recipient.id})
 })
 const ts=Math.floor(Date.now()/1000)-60
 const incoming=(mid,sender,created=ts)=>({timestamp:created*1000,sender:{id:sender},recipient:{id:'44'},message:{mid,text:'Chocolate 2ш'}})
 async function webhook(messaging){
   const raw=JSON.stringify({object:'page',entry:[{id:'44',messaging}]})
   const signature='sha256='+createHmac('sha256','mock').update(raw).digest('hex')
   const pending=[]
   const response=await worker.fetch(new Request(env.APP_ORIGIN+'/webhook',{method:'POST',headers:{'x-hub-signature-256':signature},body:raw}),env,{waitUntil:p=>pending.push(p)})
   assert.equal(response.status,200)
   await Promise.all(pending)
 }
 const state=mid=>db.prepare('SELECT state FROM fb_jobs WHERE mid=?').get(mid)?.state
 for(const n of [1,5,20]){
   const batch=Array.from({length:n},(_,i)=>incoming('burst-'+n+'-'+i,String(1000+n*100+i)))
   const initial=sends.length
   queries=0;probes=0
   const start=performance.now()
   await webhook(batch)
   const ack=performance.now()-start
   assert.equal(sends.length-initial,1)
   for(let i=1;i<n;i++)await drainJobs(env)
   const elapsed=performance.now()-start
   assert.equal(sends.length-initial,n)
   assert.equal(probes,n)
   t.diagnostic(JSON.stringify({events:n,firstMs:+ack.toFixed(2),totalMs:+elapsed.toFixed(2),sqlStatements:queries,checks:probes,messages:n}))
   await webhook(batch)
   assert.equal(sends.length-initial,n)
 }
 const row=(mid,sender,created=ts)=>({mid,sender,page:'44',text:'Chocolate 2ш',created})
 await enqueue(env,[row('later','77',ts+2),row('first','77'),row('next','77',ts+1)],[])
 await Promise.all([drainJobs(env),drainJobs(env)])
 assert.equal(state('first'),'sent')
 assert.equal(state('next'),'queued')
 await drainJobs(env)
 await drainJobs(env)
 assert.equal(state('later'),'sent')
 await webhook([incoming('unknown','88'),incoming('blocked','88',ts+1)])
 assert.equal(state('unknown'),'unknown')
 assert.equal((await drainJobs(env)).processed,0)
 assert.equal(state('blocked'),'queued')
 await enqueue(env,[row('crash','99')],[])
 db.exec("UPDATE fb_jobs SET state='working',updated=unixepoch()-130 WHERE mid='crash'")
 assert.equal((await drainJobs(env)).unknown,2)
 assert.equal(state('crash'),'unknown')
 assert.equal(sends.filter(v=>v==='88').length,1)
 assert.equal(sends.filter(v=>v==='99').length,0)
})
