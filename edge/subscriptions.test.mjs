import {db,env} from './fixture.mjs'
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {subscriptions} from './subscriptions.mjs'
test('platform subscriptions, verified callbacks, cross-shop denial, review only',async t=>{
 for(const id of ['A','B'])db.prepare('INSERT INTO shops(id,name,owner) VALUES(?,?,?)').run(id,id,id)
 let count=0,amount=1
 t.mock.method(globalThis,'fetch',async(url,opts)=>{
   if(url.endsWith('/token'))return Response.json({access_token:'synthetic'})
   if(url.endsWith('/invoice')){
     count++
     assert.equal(JSON.parse(opts.body).amount,59000)
     return Response.json({invoice_id:'inv'+count})
   }
   return Response.json({rows:[{payment_id:'pay'+count,payment_currency:'MNT',payment_amount:amount,payment_status:'PAID'}]})
 })
 const base='/api/signup/billing'
 const call=async (path,b,status=200,id='A')=>{
   const r=await subscriptions(new Request(env.APP_ORIGIN+path,{method:b?'POST':'GET'}),env,id?{id,name:id}:null,b)
   assert.equal(r.status,status,path)
   return path.includes('callback')?r.text():r.json()
 }
 assert.equal((await call(base)).enabled,false)
 await call(base+'/issue',{plan:'plus'},409)
 Object.assign(env,{BILLING_ENABLED:'1',BILLING_QPAY_USERNAME:'demo',BILLING_QPAY_PASSWORD:'demo',BILLING_QPAY_INVOICE_CODE:'platform',CRON_SECRET:'test'})
 const ref=(await call(base+'/issue',{plan:'plus',amount:1})).pending.reference
 await call(base+'/issue',{plan:'plus'},409)
 assert.equal(count,1)
 assert.equal((await call(base,null,200,'B')).pending,null)
 const callback=base+'/callback?ref='+ref
 await call(callback,{},503,null)
 amount=59000
 await call(callback,null,200,null)
 await call(callback,{},200,null)
 const view=await call(base)
 assert.equal(view.usage.plan,'plus')
 assert.equal(view.last.ends-view.last.starts,2592000)
 await call(base+'/automatic',{enabled:true})
 await call(base+'/renew',null,403,null)
 await call(base+'/refund-request?ref='+ref,{},404,'B')
 assert.equal((await call(base+'/refund-request?ref='+ref,{})).last.auto_invoice,0)
 assert.equal((await call('/api/fintech/funnel')).revenue,0)
 await call('/api/fintech/invoices/test/simulate-pay',{},403)
 await call('/api/fintech/settings',{password:'invalid'},403)
})