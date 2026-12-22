import test from 'node:test'
import assert from 'node:assert/strict'
import {worker,env,db} from './fixture.mjs'
import {pricing} from './offers.mjs'
import {planReply} from './autopilot.mjs'
test('offers are tenant, post, revision and time bound; a changed total requires new consent',async()=>{
 const item={name:'Модтой багц',price:25000,fee:0}
 const catalog=JSON.stringify([item])
 const time=Math.floor(Date.now()/1000)
 for(const id of ['A','B'])db.prepare('INSERT INTO shops(id,owner,name,catalog) VALUES(?,?,?,?)').run(id,id,id,catalog)
 db.exec("INSERT INTO fb_pages VALUES('A','11','A','mock','active');INSERT INTO autopilot(shop,page,enabled,excluded,since) VALUES('A','11',1,'[]',unixepoch()-120)")
 Object.assign(env,{META_AUTO_REPLY_ENABLED:'true',META_OUTBOUND_ENABLED:'true'})
 const body=JSON.stringify({product:item.name,price:19900,revision:0,post:'11_8',starts:time-60,ends:time+600,confirmed:true})
 const submit=user=>worker.fetch(new Request(env.APP_ORIGIN+'/api/autopilot/offers',{method:'POST',body,headers:{cookie:'__Host-sid='+user,origin:env.APP_ORIGIN,'content-length':String(body.length),'content-type':'application/json'}}),env)
 assert.equal((await submit('B')).status,422)
 assert.equal((await submit('A')).status,200)
 assert.equal((await submit('A')).status,409)
 const price=async(at,post='11_8')=>JSON.parse((await pricing(env.DB,{catalog,id:'A',page_id:'11',revision:0},post,at)).catalog)[0].price
 assert.equal(await price(time-61),25000)
 assert.equal(await price(time-60),19900)
 assert.equal(await price(time+600),25000)
 assert.equal(await price(time,'11_9'),25000)
 const remember=(mid,amount,qty,ts)=>{
 db.prepare("INSERT INTO fb_dispatch(shop_id,page_id,kind,mid,sender,recipient_id,status,created) VALUES('A','11','message',?,'21','21','sent',?)").run(mid,ts)
 db.prepare("INSERT INTO bot_quotes(shop,page,kind,mid,product,qty,amount,revision,post,reply) VALUES('A','11','message',?,?,?, ?,0,'11_8','quote')").run(mid,item.name,qty,amount)
 }
 remember('a',25000,1,time-3)
 const e={pageId:'11',kind:'message',sender:'21',mid:'b',text:'Тийм',created:time-2}
 const changed=await planReply(env,'A',e)
 assert.equal(changed.amount,19900)
 assert.equal(db.prepare('SELECT count(*) n FROM shop_orders').get().n,0)
 db.prepare("INSERT INTO fb_dispatch(shop_id,page_id,kind,mid,sender,recipient_id,status,created) VALUES('A','11','message','b','21','21','sent',?)").run(time-2)
 await planReply(env,'A',{...e,mid:'c',created:time})
 assert.equal(db.prepare('SELECT amount FROM shop_orders').get().amount,19900)
})
