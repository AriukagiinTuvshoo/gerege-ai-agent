import test from 'node:test'
import assert from 'node:assert/strict'
import {db,env} from './fixture.mjs'
import {admin} from './admin.mjs'

test('Admin scope, bounded revisions, redacted output and manual retries',async()=>{
  db.exec("INSERT INTO shops(id,owner,name) VALUES('A','A','A'),('B','B','B')")
  db.exec("INSERT INTO sync_events VALUES('A','private-event-id','sheets','review',1),('B','other-id','sheets','sent',1)")
  for(let i=1;i<=23;i++){
    db.prepare("UPDATE shops SET catalog=?,revision=revision+1 WHERE id='A'").run(JSON.stringify([{name:'Private-item',price:i}]))
  }
  async function call(path,b,status=200,id='A'){
    const req=new Request('https://local.test/api/admin/'+path,{method:b?'POST':'GET'})
    const r=await admin(req,{...env,META_APP_SECRET:'private-key'}, {id},b)
    assert.equal(r.status,status,path)
    const data=await r.json()
    assert.doesNotMatch(JSON.stringify(data),/private/i)
    return data
  }
  assert.equal((await call('worker/health')).database,true)
  assert.equal((await call('backups')).backups.length,20)
  assert.equal((await call('backups/verify',{filename:'catalog-22.json'})).valid,true)
  await call('backups/verify',{filename:'catalog-22.json'},404,'B')
  await call('backups/verify',{filename:'catalog-0.json'},404)
  await call('backups/verify',{filename:'../catalog-22.json'},422)
  await call('metrics?page_id=B',undefined,403)
  assert.equal((await call('metrics')).pending_review,1)
  assert.equal((await call('queue/stats')).total,1)
  assert.equal((await call('queue/failed')).jobs.length,1)
  await call('queue/process',{},501)
  assert.equal((await call('audit-logs?limit=2')).logs.length,2)
  assert.equal((await call('webhook-diagnostics')).meta_app_secret_configured,true)
})