import test from 'node:test'
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {db,worker,env} from './fixture.mjs'
import {qrMatrix} from './public/storefront-qr.js'

test('QR matrix matches independent qrcode 4L mask 0 reference',()=>{
  const m=qrMatrix('https://app.geregechat.com/s/12345678-1234-1234-1234-123456789012')
  assert.equal(createHash('sha256').update(JSON.stringify(m)).digest('hex'),'41036df8fbed7296cfa7e3d79c0e39e27d58064324bc674704c16572f70cd0a1')
  assert.throws(()=>qrMatrix('x'.repeat(79)))
})
test('storefront publication, scoped chat, pending checkout, atomic stock and disabling',async()=>{
  const catalog=JSON.stringify([{name:'Шоколад',price:15000,fee:6000,free:3,bulk:5,discount:12000,secret:'redacted'}])
  for(const id of ['A','B'])db.prepare('INSERT INTO shops(id,name,owner,catalog) VALUES(?,?,?,?)').run(id,'Test '+id,id,catalog)
  db.prepare('INSERT INTO crm_stock(shop_id,name,remaining) VALUES(?,?,?)').run('A','Шоколад',2)
  const call=(path,body,cookie='A',origin=env.APP_ORIGIN)=>{
    const payload=body?JSON.stringify(body):undefined
    return worker.fetch(new Request(env.APP_ORIGIN+path,{method:body?'POST':'GET',body:payload,headers:{
      cookie:'__Host-sid='+cookie,origin,'content-type':'application/json','content-length':String(Buffer.byteLength(payload||''))}}),env)
  }
  const path='/api/storefront'
  const setting={id:'A',enabled:true,site:'https://example.com',version:0}
  assert.equal((await call(path,setting,'B')).status,403)
  assert.equal((await call(path,{...setting,site:'https://fake.test/;*'})).status,422)
  const {slug}= (await (await call(path,setting)).json()).store
  assert.equal((await call(path,setting)).status,409)
  const base='/api/store/'+slug
  assert.match((await call('/s/'+slug)).headers.get('content-security-policy'),/frame-ancestors https:\/\/example\.com$/)
  const data=await (await call(base,null,'B')).json()
  assert.equal(data.name,'Test A')
  assert.equal(data.items[0].remaining,2)
  assert.ok(!JSON.stringify(data).includes('redacted'))
  assert.equal((await (await call(base+'/chat',{message:'Шоколад 2ш'})).json()).total,36000)
  const body={name:'Шоколад',qty:2,key:crypto.randomUUID(),amount:36000,revision:0,confirmed:true,channel:'qr',customer:'Test',phone:'99999999'}
  const order=base+'/order'
  assert.equal((await call(order,body,'B','https://wrong.test')).status,403)
  assert.equal((await call(order,{...body,amount:1})).status,409)
  assert.equal((await call(order,{...body,confirmed:false})).status,422)
  const created=await (await call(order,body,'B')).json()
  assert.equal(created.amount,36000)
  assert.deepEqual(await (await call(order,body)).json(),created)
  assert.equal((await call(order,{...body,key:crypto.randomUUID()})).status,409)
  assert.equal(db.prepare('SELECT count(*) n FROM shop_orders').get().n,1)
  assert.equal(db.prepare('SELECT status FROM shop_orders').get().status,'pending')
  assert.equal(db.prepare('SELECT shop_id FROM store_contacts').get().shop_id,'A')
  assert.equal(db.prepare('SELECT remaining FROM crm_stock').get().remaining,0)
  assert.equal((await call(path,{...setting,enabled:false,version:1})).status,200)
  assert.equal((await call(base)).status,404)
})
