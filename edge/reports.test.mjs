import test from 'node:test'
import assert from 'node:assert/strict'
import {DatabaseSync} from 'node:sqlite'
import {readFileSync} from 'node:fs'
import {reports} from './reports.mjs'

test('reports separate tenants, leads, money and neutralize CSV formulas',async t=>{
  const db=new DatabaseSync(':memory:')
  t.after(()=>db.close())
  for(const name of ['0001','0003_orders','0007_reports'])db.exec(readFileSync(new URL('migrations/'+name+'.sql',import.meta.url),'utf8'))
  const env={DB:{prepare(sql){
    const stmt=db.prepare(sql)
    return {bind(...args){return {first:()=>stmt.get(...args),all:()=>({results:stmt.all(...args)}),run:()=>({meta:stmt.run(...args)})}}}
  },batch:stmts=>stmts.map(s=>s.all())}}
  for(const id of ['A','B']){
    db.prepare('INSERT INTO shops(id,owner,name) VALUES(?,?,?)').run(id,id,id)
    db.prepare(`INSERT INTO shop_orders(id,shop_id,request_key,revision,name,qty,amount,status,invoice_id,payment_id,paid_at)
      VALUES(?,?,?,0,?,1,100,'paid',?,?,1)`).run(id,id,id,'=1+1','inv'+id,'pay'+id)
  }
  db.exec("INSERT INTO shop_orders(id,shop_id,request_key,revision,name,qty,amount) VALUES('X','A','X',1,'test',1,300)")
  const call=async (path,body,status=200)=>{
    const r=await reports(new Request('https://example.org/api/'+path,{method:body?'POST':'GET'}),env,{id:'A'},body)
    assert.equal(r.status,status,path)
    return path==='export/csv'?r.text():r.json()
  }
  await call('leads?page_id=B',null,403)
  await call('leads/B/status',{status:'closed'},404)
  await call('leads/X/status',{status:'paid'},422)
  await call('leads/X/status',{status:'contacted',notes:'  @danger,"x"'})
  await call('leads/X/status',{status:'closed'})
  assert.equal((await call('leads?status=closed')).data[0].notes,'  @danger,"x"')
  assert.equal((await call('leads?limit=1')).total,2)
  const csv=await call('export/csv')
  assert.ok(csv.includes("'=1+1")&&csv.includes("'  @danger"))
  assert.equal((await call('analytics/orders')).paid_mnt,'100')
  assert.equal((await call('fintech/invoices?status=PAID')).length,1)
  await call('fintech/invoices/invB/status',null,404)
  assert.equal((await call('fintech/invoices/invA/status')).status,'PAID')
})
