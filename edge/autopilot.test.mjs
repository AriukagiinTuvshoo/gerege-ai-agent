import {worker,env,db} from './fixture.mjs'
import {planReply,canSend} from './autopilot.mjs'
import test from 'node:test'
import assert from 'node:assert/strict'

const item={name:'Зурагтай шоколад',price:15000,free:3,fee:6000,bulk:6,discount:12000}
for(const id of ['A','B']){
 db.prepare('INSERT INTO shops(id,owner,name,catalog) VALUES(?,?,?,?)').run(id,id,id,JSON.stringify([{...item,price:id==='A'?15000:20000}]))
 db.prepare("INSERT INTO fb_pages VALUES(?,?,?,?,'active')").run(id,id==='A'?'11':'22',id,'mock')
}
async function api(path='',body,user='A'){
 const data=body&&JSON.stringify(body)
 const r=await worker.fetch(new Request(env.APP_ORIGIN+'/api/autopilot'+path,{method:data?'POST':'GET',
 headers:{cookie:'__Host-sid='+user,origin:env.APP_ORIGIN,'content-type':'application/json','content-length':String(data?.length||0)},body:data}),env)
 return {code:r.status,...await r.json()}
}
test('Owner opt-in, price preview, isolated handoff, emergency stop, stale settings',async()=>{
 const input={enabled:true,excluded:['987'],revision:0}
 assert.equal((await api()).ready,false)
 assert.equal((await api('',input)).code,409)
 Object.assign(env,{META_AUTO_REPLY_ENABLED:'true',META_OUTBOUND_ENABLED:'true',META_APP_ID:'12',META_APP_SECRET:'mock',META_VERIFY_TOKEN:'mock'.repeat(5),FB_ENCRYPTION_KEY:Buffer.alloc(32).toString('base64')})
 const active=await api('',input)
 assert.equal(active.enabled,true,JSON.stringify(active))
 assert.equal((await api('',input)).code,409)
 assert.equal((await api('',undefined,'B')).enabled,false)
 assert.equal((await api('/preview',{shop_id:'B',text:'hi'})).code,403)
 for(const [text,amount] of [['2ш шоколад хүргэлттэй хэд вэ','36,000'],['3sh shokolad','45,000'],['5ш шоколад','75,000'],['6ш шоколад','72,000']]){
   assert.ok((await api('/preview',{text})).reply?.includes(amount),text)
 }
 assert.match((await api('/preview',{text:'2ш шоколад'},'B')).reply,/46,000/)
 assert.equal((await api('/preview',{postText:'Зурагтай шоколад 15,000₮',text:'Үнэтэй байна'})).reply,null)
 assert.doesNotMatch((await api('/preview',{postText:'Зурагтай шоколад 10,000₮',text:'une?'})).reply,/10,000/)
 assert.equal(db.prepare('SELECT count(*) n FROM shop_orders').get().n,0)
 const multi=await api('/preview',{postText:'Зурагтай шоколад 15,000₮',text:'Шоколад 2 ширхэг хэд вэ?'})
 assert.match(multi.reply,/36,000/)
 const denied=await api('/preview',{postText:'Зурагтай шоколад 15,000₮',text:'Үнэ нь хэд вэ, авахгүй'})
 assert.equal(denied.reply,null)
 const event={kind:'message',sender:'15',pageId:'11',mid:'1',text:'2ш шоколад',created:Math.floor(Date.now()/1000)}
 db.prepare('INSERT INTO fb_inbox VALUES(?,?,?,?,?,?)').run('A','11','1','15',event.text,event.created)
 const plan=await planReply(env,'A',event)
 assert.equal(plan.amount,36000)
 assert.equal(await canSend(env,'A',event,plan),true)
 assert.equal(await canSend(env,'A',{...event,postId:'11_987'},plan),false)
 const toggle={sender:'15',takeover:true}
 assert.equal((await api('/thread',toggle,'B')).code,404)
 assert.equal((await api('/thread',toggle)).ok,true)
 assert.equal((await api()).threads[0].takeover,true)
 assert.equal(await canSend(env,'A',event,plan),false)
 assert.equal((await api('/thread',{...toggle,takeover:false})).ok,true)
 assert.equal((await api('',{enabled:false,excluded:[],revision:1})).enabled,false)
 assert.equal(await canSend(env,'A',event,plan),false)
})
