import {db,env} from './fixture.mjs'
import test from 'node:test'
import assert from 'node:assert/strict'
import {intelligence} from './intelligence.mjs'

test('Scoped reporting, retention drafts and local copilot',async()=>{
  const catalog=JSON.stringify([{name:'Шоколад',price:15000,fee:6000}])
  for(const id of ['A','B'])db.prepare('INSERT INTO shops(id,name,owner,catalog) VALUES(?,?,?,?)').run(id,id,id,catalog)
  const call=async(path,b,status=200,id='A')=>{
    const r=await intelligence(new Request('https://local.test/api/'+path,{method:b?'POST':'GET'}),env,{id,catalog},b)
    assert.equal(r.status,status,path)
    return path==='export/excel'?r.text():r.json()
  }
  db.exec("INSERT INTO shop_orders(id,shop_id,request_key,revision,name,qty,amount) VALUES('a','A','request',0,'<abc>',1,200),('b','B','request',0,'private',1,500)")
  db.exec("INSERT INTO fb_inbox VALUES('A','p','m1','8','2 шоколад хэд вэ?',unixepoch())")
  assert.equal((await call('registrations')).total,1)
  const excel=await call('export/excel')
  assert.match(excel,/&lt;abc&gt;/)
  assert.doesNotMatch(excel,/private/)
  assert.equal((await call('office/events')).events.length,1)
  assert.equal((await call('analytics/roi')).paid_revenue_mnt,0)
  assert.equal((await call('executive/preview')).metrics.orders,1)
  await call('executive/settings',{daily_report_time:'08:31'})
  assert.equal((await call('executive/settings')).daily_report_time,'08:31')
  await call('executive/send-report',{},501)
  await call('registrations?page_id=B',undefined,403)
  await call('retention/broadcast',{title:'a',message:'b'},501)
  await call('retention/broadcast',{title:'a',message:'b',draft_only:true})
  assert.equal((await call('retention/campaigns')).length,1)
  assert.equal((await call('retention/summary')).total_audience,1)
  assert.equal((await call('retention/trigger-checks',{})).sent,0)
  assert.equal((await call('copilot/triage-inbox')).total_sessions,1)
  assert.equal((await call('copilot/insights')).total_questions_analyzed,1)
  assert.match((await call('copilot/draft-reply',{sender_id:'facebook:8'})).draft_reply,/36,000/)
  await call('copilot/draft-reply',{sender_id:'facebook:8'},404,'B')
  assert.equal((await call('copilot/build-automation',{prompt:'ship'})).status,'preview')
  assert.equal((await call('copilot/bootstrap-master-bot',{business_brief:'Багц 1500₮'})).status,'preview')
})