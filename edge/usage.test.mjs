import {db,env,worker} from './fixture.mjs'
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {usage,meteredEnv,increment} from './usage.mjs'
test('UB daily quota, scoped samples, no sends or orders in draft mode',async()=>{
 for(const id of ['A','B'])db.prepare("INSERT INTO shops(id,owner,name,catalog) VALUES(?,?,?,?)").run(id,id,id,JSON.stringify([{name:'Шоколад',price:15000,fee:6000,free:3}]))
 db.exec("INSERT INTO fb_pages VALUES('A','10','page','mock','active');INSERT INTO fb_inbox VALUES('A','10','m','1','Шоколад 2ш',unixepoch());INSERT INTO autopilot(shop,page,draft,excluded) VALUES('A','10',1,'[]')")
 assert.equal(await increment(env.DB,'A','ai_calls',1),true)
 assert.equal(await increment(env.DB,'A','ai_calls',1),false)
 const sample=meteredEnv({...env,DB:{prepare:()=>({all:async()=>({results:[{x:1}],meta:{rows_read:9,rows_written:2}})})}},'A')
 assert.equal((await sample.DB.prepare('select 1').first()).x,1)
 const measured=meteredEnv(env,'A')
 await measured.flush()
 await measured.flush()
 assert.equal((await usage(env,'A')).rowsRead,null)
 assert.equal((await usage(env,'B')).aiCalls,0)
 const r=await worker.fetch(new Request(env.APP_ORIGIN+'/api/autopilot',{headers:{cookie:'__Host-sid=A'}}),env)
 const data=await r.json()
 assert.equal(data.usage.conversations,1)
 assert.equal(data.usage.aiCalls,1)
 assert.equal(data.draftMode,true)
 assert.match(data.threads[0].draft,/36,000/)
 assert.equal(db.prepare("SELECT count(*) n FROM shop_orders").get().n,0)
 assert.equal(db.prepare("SELECT count(*) n FROM fb_dispatch").get().n,0)
})
