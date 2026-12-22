import test from 'node:test'
import assert from 'node:assert/strict'
import {worker,env,db} from './fixture.mjs'
import {readFileSync} from 'node:fs'
const origin=env.APP_ORIGIN
const call=(path,body,user='A',method=body?'POST':'GET',source=origin)=>{
 const headers={cookie:'__Host-sid='+user,origin:source}
 if(body){
   body=JSON.stringify(body)
   headers['content-type']='application/json'
   headers['content-length']=String(Buffer.byteLength(body))
 }
 return worker.fetch(new Request(origin+path,{method,headers,body:body??undefined}),env)
}
for(const id of ['A','B'])db.prepare('INSERT INTO shops(id,owner,name,catalog) VALUES(?,?,?,?)').run(id,id,'Store '+id,JSON.stringify([{name:'Шоколад',price:15000,fee:6000,free:3,bulk:5,discount:12000}]))
env.ADMIN_SUBJECTS='B'
test('console roles, identity, stale edits and price rules',async()=>{
 assert.equal((await call('/api/admin/metrics')).status,403)
 assert.equal((await call('/api/admin/metrics',null,'B')).status,200)
 assert.equal((await call('/api/admin/metrics?page_id=A',null,'B')).status,403)
 assert.equal((await call('/api/pages/B')).status,403)
 assert.equal((await call('/api/pages/A/sheets/123',null,'B','DELETE')).status,403)
 assert.equal((await call('/api/knowledge?page_id=A&page_id=B')).status,403)
 const original=await (await call('/api/knowledge')).json()
 const body={...original,company:{name:'Local'},faqs:[]}
 assert.equal((await call('/api/knowledge',{...body,links:{facebook_group:'javascript:bad'}})).status,422)
 assert.equal((await call('/api/knowledge',body)).status,200)
 assert.equal((await call('/api/knowledge',body)).status,409)
 const updated=await (await call('/api/knowledge')).json()
 assert.equal(updated.company.name,'Local')
 assert.deepEqual(updated.catalog,original.catalog)
 assert.equal((await (await call('/api/knowledge',null,'B')).json()).company,undefined)
 assert.equal((await call('/api/fintech/create-invoice',{amount:1})).status,422)
})
test('storefront widget, opt-in and pause',async()=>{
 const source='https://store.invalid',post=(id)=>call('/api/widget/chat',{page_id:id,message:'Шоколад 2 ширхэг'},'none','POST',source)
 assert.equal((await post('A')).status,403)
 env.WIDGET_ORIGINS=JSON.stringify({[source]:'A'})
 assert.equal((await post('B')).status,403)
 assert.match((await (await post('A')).json()).reply,/36,000/)
 assert.equal((await call('/api/signup/activate',{active:false})).status,200)
 assert.equal((await post('A')).status,503)
 assert.equal((await call('/api/signup/activate',{active:true})).status,200)
})
test('route inventory dispatch and expected policy rejections, no external network',async t=>{
 const network=globalThis.fetch
 let attempted=0
 globalThis.fetch=async()=>{attempted++;throw Error('offline')}
 t.after(()=>globalThis.fetch=network)
 env.ASSETS={fetch:async r=>{
   const path=new URL(r.url).pathname
   return new Response(readFileSync('public'+(path==='/'?'/index.html':path.includes('.')?path:path+'.html')))
 }}
 const rows=readFileSync('route-inventory.csv','utf8').trim().split(/\r?\n/).slice(1)
 const failures=[],counts={}
 for(const row of rows){
   const [,,method,route,kind]=row.split(',')
   const path=route.replace(/\{(page_id|branch_slug)\}/g,'B').replace('{sender_id}','facebook:123').replace(/\{[^}]+\}/g,'1')
   db.exec("DELETE FROM usage_limits; UPDATE sessions SET expires=unixepoch()+60")
   const r=await call(path,method==='POST'?{}:undefined,'B',method)
   const text=await r.text()
   if(r.status===404&&!/^\/(r\/1|api\/(sessions\/facebook:123\/(messages|takeover|send)|pages\/B\/sheets\/1|fintech\/(invoices\/1\/status|qpay\/callback)|cargo\/1\/deliver|automations\/comments\/1(\/toggle)?|signup\/billing\/refund-request)|pay\/1)$/.test(path))failures.push(path)
   if(r.status===501&&!['/api/retention/broadcast','/api/admin/queue/process','/api/executive/send-report'].includes(path))failures.push(path)
   counts[r.status]=(counts[r.status]||0)+1
   if(r.status===500||/Туршилтад байхгүй|Энэ үйлдэл туршилтад байхгүй|Түр алдаа гарлаа/.test(text)||kind==='blocked'&&![403,405,410].includes(r.status)||kind==='conditional'&&r.status!==501||r.status===401&&path!=='/api/signup/billing/renew'&&!path.includes('webhook')&&!path.includes('manychat'))failures.push([path,r.status,text.slice(0,60)])
   if(path==='/api/auth/logout')db.prepare('INSERT OR IGNORE INTO sessions VALUES(?,?,unixepoch()+60)').run(await crypto.subtle.digest('SHA-256',new TextEncoder().encode('B')).then(x=>Buffer.from(x).toString('hex')),'B')
 }
 console.log('Dispatch only',rows.length,counts)
 assert.equal(attempted,0)
 assert.deepEqual(failures,[])
 assert.deepEqual(db.prepare('PRAGMA foreign_key_check').all(),[])
 assert.equal(db.prepare('PRAGMA integrity_check').get().integrity_check,'ok')
})

test('admin stale reconciliation never resends, reports isolated and sent once',async t=>{
 db.exec("INSERT INTO sync_events VALUES('B','test','n8n','sending',1),('A','test','n8n','sending',1)")
 const r=await call('/api/admin/queue/process',{action:'review_stale'},'B')
 assert.equal((await r.json()).processed_count,1)
 assert.equal(db.prepare("SELECT state FROM sync_events WHERE shop='A'").get().state,'sending')
 const network=globalThis.fetch
 t.after(()=>globalThis.fetch=network)
 let calls=0
 env.SHOP_REPORT_DESTINATIONS=JSON.stringify({B:{token:'111111:'+'x'.repeat(30),chat_id:'1234'}})
 globalThis.fetch=async(url,opts)=>{
   calls++
   assert.equal(JSON.parse(opts.body).chat_id,'1234')
   return Response.json({ok:true,result:{chat:{id:1234}}})
 }
 assert.equal((await call('/api/executive/send-report',{},'B')).status,403)
 assert.equal((await call('/api/executive/settings',{telegram_manager_chat_id:'1234'},'B')).status,200)
 assert.equal((await call('/api/executive/send-report',{},'B')).status,200)
 assert.equal((await call('/api/executive/send-report',{},'B')).status,409)
 assert.equal(calls,1)
})

test('owner throttle retry is scoped and has an expiry',async()=>{
 db.exec("INSERT OR REPLACE INTO usage_limits VALUES('owner:A',60,unixepoch()+30)")
 const r=await call('/api/orders')
 assert.equal(r.status,429)
 assert.ok(+r.headers.get('retry-after')>0&&+r.headers.get('retry-after')<=30)
 assert.equal((await call('/api/orders',null,'B')).status,200)
 db.exec("UPDATE usage_limits SET expires=unixepoch()-1 WHERE bucket='owner:A'")
 assert.equal((await call('/api/orders')).status,200)
})
