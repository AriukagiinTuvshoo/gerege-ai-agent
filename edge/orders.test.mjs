import test from 'node:test'
import assert from 'node:assert/strict'
import { DatabaseSync } from 'node:sqlite'
import { readFileSync } from 'node:fs'
import { orders } from './orders.mjs'

test('tenant orders and QPay verification in memory',async t=>{
  const db=new DatabaseSync(':memory:')
  t.after(()=>db.close())
  for(const name of ['0001','0003_orders'])db.exec(readFileSync(new URL('migrations/'+name+'.sql',import.meta.url),'utf8'))
  const env={DB:{prepare(sql){
    const stmt=db.prepare(sql)
    return {bind(...args){return {first:()=>stmt.get(...args),all:()=>({results:stmt.all(...args)}),run:()=>({meta:stmt.run(...args)})}}}
  }},APP_ORIGIN:'https://pilot.geregechat.com'}
  const shops={}
  for(const id of ['A','B']){
    db.prepare("INSERT INTO shops (id,name,owner,catalog) VALUES(?,?,?,?)").run(id,id,id,
      JSON.stringify([{name:'gift',price:15000,fee:6000,free:3,bulk:6,discount:12000},{name:'other',price:12000,fee:null}]))
    shops[id]=db.prepare('SELECT * FROM shops WHERE id=?').get(id)
  }
  const call=async (tenant,path,b,status=200)=>{
    const r=await orders(new Request(env.APP_ORIGIN+path,{method:b?'POST':'GET'}),env,shops[tenant],b)
    assert.equal(r.status,status,path)
    return r.json()
  }
  let checks=0,invoices=0,callback,paid
  t.mock.method(globalThis,'fetch',async (url,request)=>{
    if(url.endsWith('/auth/token'))return Response.json({access_token:'token'})
    const data=JSON.parse(request.body)
    if(url.endsWith('/invoice')){
      invoices++
      callback=data.callback_url.slice(env.APP_ORIGIN.length)
      return Response.json({invoice_id:'inv'+invoices,qr_text:'qr'})
    }
    checks++
    assert.equal(data.object_id,'inv'+invoices)
    return Response.json({rows:[paid]})
  })
  const path='/api/orders'
  const b={id:'A',revision:0,name:'gift',qty:2,idempotency_key:'request-01',amount:1,status:'paid'}
  const {order}=await call('A',path,b)
  assert.equal(order.status,'pending')
  assert.equal(order.amount,36000)
  assert.equal((await call('A',path,b)).order.id,order.id)
  await call('A',path,{...b,qty:6},409)
  await call('A',path,{...b,name:'other',idempotency_key:'request-99'},422)
  assert.deepEqual((await call('B',path)).orders,[])
  const inv=path+'/'+order.id+'/invoice'
  await call('B',inv,{id:'B'},404)
  await call('A',inv,b,503)
  env.QPAY_ENABLED='true'
  env.QPAY_MERCHANTS=JSON.stringify({A:{username:'demo',password:'local',invoice_code:'inv'}})
  await call('A',inv,b)
  await call('A',inv,b)
  assert.equal(invoices,1)
  const good={payment_id:'p1',payment_status:'PAID',payment_currency:'MNT',payment_amount:'36000.00'}
  for(const bad of [{payment_status:'NEW'},{payment_currency:'USD'},{payment_amount:1},{object_id:'wrong'}]){
    paid={...good,...bad}
    await call(null,callback,{payment_status:'PAID'},409)
  }
  paid=good
  await call(null,callback)
  await call(null,callback)
  assert.equal(checks,5)
  assert.equal((await call('A',path)).orders[0].status,'paid')
  const next=(await call('A',path,{...b,idempotency_key:'request-02'})).order
  await call('A',path+'/'+next.id+'/invoice',b)
  await call(null,callback,null,409)
  assert.equal(db.prepare("SELECT COUNT(*) AS n FROM shop_orders WHERE status='paid'").get().n,1)
})
