import {test} from 'node:test'
import assert from 'node:assert/strict'
import {db,env} from './fixture.mjs'
import {operator} from './operator.mjs'
import {channels} from './channels.mjs'

test('Operator drafts, explicit approval, trial, replay, age, stale revision and tenant isolation',async t=>{
 const cfg={...env,META_OUTBOUND_ENABLED:'true',META_APP_ID:'123',META_APP_SECRET:'dummy',META_LOGIN_CONFIG_ID:'123',META_VERIFY_TOKEN:'test-only-123456789',FB_ENCRYPTION_KEY:Buffer.alloc(32).toString('base64')}
 const iv=Buffer.alloc(12)
 const key=await crypto.subtle.importKey('raw',Buffer.alloc(32),'AES-GCM',false,['encrypt'])
 const sealed=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:Buffer.from('page:A:44')},key,Buffer.from(JSON.stringify('test-only')))
 for(const id of ['A','B'])db.prepare("INSERT INTO shops(id,owner,name,catalog) VALUES(?,?,?,?)").run(id,id,id,JSON.stringify([{name:'Шоколад',price:15000,fee:6000,free:3}]))
 db.prepare("INSERT INTO fb_pages VALUES('A','44','Page',?,'active')").run(iv.toString('base64')+'.'+Buffer.from(sealed).toString('base64'))
 db.exec("INSERT INTO fb_inbox VALUES('A','44','m','77','Шоколад 2ш',unixepoch()),('A','44','old','88','hey',unixepoch()-86401),('A','44','same','77','prior',unixepoch()-17)")
 let calls=0
 t.mock.method(globalThis,'fetch',async(url,opt)=>{
   calls++
   assert.ok(url.endsWith('/44/messages'))
   assert.equal(JSON.parse(opt.body.get('recipient')).id,'77')
   assert.equal(JSON.parse(opt.body.get('message')).text,'edit')
   return Response.json({recipient_id:'77',message_id:'m1'})
 })
 const base={mid:'m',shop_id:'A',page:'44',revision:0,text:'edit',approved:true}
 const call=(method='GET',body=base,id='A')=>operator(new Request(cfg.APP_ORIGIN+'/api/operator'+(method==='send'?'/approve':''),{method:method==='GET'?'GET':'POST',headers:{origin:cfg.APP_ORIGIN}}),cfg,{id},body)
 assert.equal((await (await call()).json()).threads.length,1)
 assert.equal((await (await call('GET',{},'B')).json()).threads.length,0)
 assert.match((await (await call('draft')).json()).draft,/36,000/)
 for(const changes of [{mid:'old'},{page:'55'},{revision:1},{mid:'same'},{shop_id:'B'},{approved:false}])assert.ok(!(await call('send',{...base,...changes})).ok)
 cfg.META_TRIAL_ONLY='true'
 assert.equal((await call('send')).status,403)
 assert.equal((await channels(new Request(cfg.APP_ORIGIN+'/api/signup/facebook/reply',{method:'POST',headers:{origin:cfg.APP_ORIGIN}}),cfg,{id:'A'},base)).status,403)
 cfg.META_TRIAL_ONLY='false'
 assert.equal(calls,0)
 const results=await Promise.all([call('send'),call('send')])
 assert.deepEqual(results.map(x=>x.status).sort(),[200,409])
 assert.equal((await call('send')).status,409)
 assert.equal(calls,1)
 assert.equal((await (await call()).json()).threads[0].content,'edit')
 assert.equal(db.prepare('SELECT count(*) n FROM shop_orders').get().n,0)
})
