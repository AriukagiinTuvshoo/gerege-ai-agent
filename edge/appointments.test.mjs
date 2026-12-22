import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {DatabaseSync} from 'node:sqlite'
import {appointments} from './appointments.mjs'

test('D1 appointment lifecycle, tenant boundaries and double booking',async t=>{
  const db=new DatabaseSync(':memory:')
  t.after(()=>db.close())
  for(const name of ['0001','0009_appointments'])db.exec(readFileSync(new URL('migrations/'+name+'.sql',import.meta.url),'utf8'))
  db.exec("INSERT INTO shops(id,name,owner) VALUES('A','A','A'),('B','B','B')")
  const env={DB:{prepare(sql){
    const stmt=db.prepare(sql)
    return {bind(...args){return {first:()=>stmt.get(...args),all:()=>({results:stmt.all(...args)}),run:()=>({meta:stmt.run(...args)})}}}
  }}}
  const call=async(id,path,b,status=200)=>{
    const req=new Request('https://local.test/api/appointments'+path,{method:b?'POST':'GET'})
    const r=await appointments(req,env,{id},b)
    assert.equal(r.status,status,path)
    return r.json()
  }
  const a={customer_name:'Test',customer_phone:'00000000',appointment_date:'2032-02-29',appointment_time:'09:30'}
  await call('A','',{...a,appointment_date:'2031-02-29'},400)
  await call('A','',{...a,appointment_time:'24:00'},400)
  await call('A','',{...a,page_id:'B'},403)
  const {appointment}=await call('A','',a)
  const path='/'+appointment.id+'/status'
  await call('A','',a,409)
  await call('B','',a)
  await call('B',path,{status:'CANCELLED'},404)
  await call('A',path,{status:{}},400)
  await call('A',path,{status:'CANCELLED'})
  const other=(await call('A','',a)).appointment
  await call('A',path,{status:'CONFIRMED'},409)
  await call('A','/'+other.id+'/status',{status:'COMPLETED'})
  assert.equal((await call('A','?status=COMPLETED&date_str=2032-02-29')).count,1)
  assert.equal((await call('A','/summary')).total_completed,1)
  assert.equal((await call('B','/summary')).total_upcoming,1)
  await call('A','?page_id=B',null,403)
})
