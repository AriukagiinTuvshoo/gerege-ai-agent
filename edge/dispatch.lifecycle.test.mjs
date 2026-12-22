import {test} from 'node:test'
import assert from 'node:assert/strict'
import {createHmac} from 'node:crypto'
import {env,db,worker} from './fixture.mjs'

test('real webhook branch: signed comment to private reply, quantity, confirmation and one pending order',async t=>{
 const catalog=[{name:'Зурагтай шоколад',price:15000,fee:6000,free:3,bulk:6,discount:12000}]
 db.prepare("INSERT INTO shops(id,name,owner,catalog) VALUES('a','Бэлэг','A',?)").run(JSON.stringify(catalog))
 const key=Buffer.alloc(32),iv=Buffer.alloc(12)
 const aes=await crypto.subtle.importKey('raw',key,'AES-GCM',false,['encrypt'])
 const cipher=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:Buffer.from('page:a:44')},aes,Buffer.from('"fixture"'))
 const secret=iv.toString('base64')+'.'+Buffer.from(cipher).toString('base64')
 db.prepare("INSERT INTO fb_pages VALUES('a','44','page',?,'active')").run(secret)
 db.exec("INSERT INTO autopilot(shop,page,enabled,excluded,since) VALUES('a','44',1,'[]',unixepoch()-120)")
 Object.assign(env,{META_APP_ID:'8',META_APP_SECRET:'mock',META_VERIFY_TOKEN:'fake_test_verify_token',
   FB_ENCRYPTION_KEY:key.toString('base64'),META_FEED_ENABLED:'true',META_OUTBOUND_ENABLED:'true',META_AUTO_REPLY_ENABLED:'true'})
 const posts=[]
 t.mock.method(globalThis,'fetch',async(url,opts)=>{
   assert.equal(opts.headers.authorization,'Bearer fixture')
   if(url.includes('/44_123?'))return Response.json({id:'44_123',from:{id:'44'},message:'Зурагтай шоколад 15,000₮'})
   if(url.includes('subscribed_apps'))return Response.json({data:[{id:'8',subscribed_fields:['feed','messages']}]})
   const body=JSON.parse(opts.body)
   posts.push(body)
   if(url.endsWith('/comments'))return Response.json({id:'99'})
   return Response.json({message_id:'abc',recipient_id:body.recipient.id||'21'})
 })
 async function accept(batch){
   const raw=JSON.stringify({object:'page',entry:[{id:'44',...batch}]})
   const signature='sha256='+createHmac('sha256','mock').update(raw).digest('hex')
   const pending=[]
   const r=await worker.fetch(new Request(env.APP_ORIGIN+'/webhook',{method:'POST',headers:{'x-hub-signature-256':signature},body:raw}),env,{waitUntil:p=>pending.push(p)})
   assert.equal(r.status,200)
   await Promise.all(pending)
 }
 const ts=Math.floor(Date.now()/1000)-30
 const comment={changes:[{field:'feed',value:{item:'comment',verb:'add',comment_id:'123_456',post_id:'44_123',from:{id:'101'},created_time:ts,message:'Үнэ хэд вэ?'}}]}
 const msg=(mid,text,n,sender='21')=>({messaging:[{recipient:{id:'44'},sender:{id:sender},timestamp:(ts+n)*1000,message:{mid,text}}]})
 await accept(comment)
 await accept(comment)
 assert.equal(posts.length,2)
 assert.deepEqual(posts[0].recipient,{comment_id:'123_456'})
 assert.match(posts[0].message.text,/15,000/)
 assert.equal(typeof posts[1].message,'string')
 await accept(msg('two','2ш',1))
 assert.deepEqual(posts[2].recipient,{id:'21'})
 assert.match(posts[2].message.text,/36,000/)
 await accept(msg('other','Тийм',2,'77'))
 assert.equal(db.prepare('SELECT count(*) n FROM shop_orders').get().n,0)
 await accept(msg('yes','Тийм',3))
 await accept(msg('yes','Тийм',3))
 assert.equal(db.prepare('SELECT count(*) n FROM shop_orders').get().n,1)
 assert.deepEqual({...db.prepare('SELECT shop_id,qty,amount,status FROM shop_orders').get()},{shop_id:'a',qty:2,amount:36000,status:'pending'})
 assert.match(posts.at(-1).message.text,/36,000/)
 // A repeated comment from the same person on that post should not send another DM.
 const again=structuredClone(comment)
 again.changes[0].value.comment_id='123_457'
 const count=posts.length
 await accept(again)
 assert.equal(posts.length,count)
 await accept(msg('hold','Хүнтэй яръя',4))
 await accept(msg('paused','Шоколад 2ш',5))
 assert.equal(posts.length,count)
 assert.equal(db.prepare("SELECT takeover FROM conversations WHERE shop='a' AND thread='facebook:21'").get().takeover,1)
 assert.deepEqual(db.prepare('PRAGMA foreign_key_check').all(),[])
})
