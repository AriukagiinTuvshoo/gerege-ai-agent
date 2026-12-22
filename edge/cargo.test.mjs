import test from 'node:test'
import assert from 'node:assert/strict'
import {DatabaseSync} from 'node:sqlite'
import {readFileSync} from 'node:fs'
import {cargo} from './cargo.mjs'

test('cargo isolation, atomic import, retry and delivery',async t=>{
  const db=new DatabaseSync(':memory:')
  t.after(()=>db.close())
  for(const f of ['0001','0010_cargo'])db.exec(readFileSync(new URL('migrations/'+f+'.sql',import.meta.url),'utf8'))
  db.exec("INSERT INTO shops(id,owner,name) VALUES('A','A','A'),('B','B','B')")
  const env={DB:{prepare(s){
    const q=db.prepare(s)
    return {bind(...p){return {all:()=>({results:q.all(...p)}),first:()=>q.get(...p),run:()=>({meta:q.run(...p)})}}}
  }}}
  async function call(id,path,b,status=200){
    const req=new Request('https://local.test/api/cargo/'+path,{method:b?'POST':'GET'})
    const r=await cargo(req,env,{id},b)
    assert.equal(r.status,status,path)
    return r.json()
  }
  const row={tracking_code:'abc',price_amount:4000,weight_kg:2.3}
  await call('A','scan',{...row,page_id:'B'},403)
  await call('B','summary?page_id=A',undefined,403)
  await call('A','import-manifest',{rows:[row,{tracking_code:'a',weight_kg:-1}]},422)
  assert.equal((await call('A','summary')).total_packages,0)
  const manifest={rows:[row]}
  assert.equal((await call('A','import-manifest',manifest)).inserted_count,1)
  await call('A','abc/deliver',{},409)
  await call('A','scan',{tracking_code:'abc',price_amount:0},409)
  assert.equal((await call('A','scan',{tracking_code:'abc'})).package.price_amount,4000)
  assert.equal((await call('A','scan',row)).duplicate,true)
  assert.equal((await call('A','import-manifest',manifest)).inserted_count,0)
  assert.equal((await call('A','summary')).pending_payment_amount,4000)
  assert.equal((await call('B','packages')).length,0)
  await call('A','abc/deliver',{status:'PAID'},409)
  await call('B','abc/deliver',{},404)
  await call('B','scan',{tracking_code:'ABC',price_amount:0})
  assert.equal((await call('B','abc/deliver',{})).package.status,'DELIVERED')
  assert.equal((await call('B','abc/deliver',{})).duplicate,true)
  await call('B','scan',row,409)
  assert.equal((await call('A','packages?status=ARRIVED_UB')).length,1)
})
