import test from 'node:test'
import assert from 'node:assert/strict'
import { DatabaseSync } from 'node:sqlite'
import { readFileSync,readdirSync } from 'node:fs'
import { createHash } from 'node:crypto'
import worker from './worker.mjs'

// SQLite contract check, no network or remote D1 access.
test('owner isolation, revision control and delivery boundaries', async t => {
  const db=new DatabaseSync(':memory:')
  t.after(()=>db.close())
  for(const f of readdirSync(new URL('migrations/',import.meta.url)).sort())db.exec(readFileSync(new URL('migrations/'+f,import.meta.url),'utf8'))
  const env={APP_ORIGIN:'https://pilot.geregechat.com',DB:{
    prepare(sql){
      const query=db.prepare(sql)
      const statement={bind(...args){return {
        first:()=>query.get(...args),all:()=>({results:query.all(...args)}),
        batchResult:()=>query.columns().length?{results:query.all(...args)}:{meta:query.run(...args)},run:()=>({meta:query.run(...args)})
      }}}
      return {...statement,...statement.bind()}
    },async batch(stmts){return stmts.map(s=>s.batchResult())}
  }}
  for(const name of ['A','B']){
    const hash=createHash('sha256').update(name).digest('hex')
    db.prepare('INSERT INTO sessions VALUES(?,?,?)').run(hash,name,Math.floor(Date.now()/1000)+60)
  }
  async function call(who,path,body,status=200,origin=env.APP_ORIGIN){
    const headers={origin,cookie:'__Host-sid='+who}
    const options={headers}
    if(body){
      headers['content-type']='application/json'
      options.body=JSON.stringify(body)
      headers['content-length']=String(Buffer.byteLength(options.body))
      options.method='POST'
    }
    const r=await worker.fetch(new Request(env.APP_ORIGIN+'/api/'+path,options),env)
    assert.equal(r.status,status,path)
    return r.json()
  }
  const savedFetch=globalThis.fetch
  t.after(()=>{globalThis.fetch=savedFetch})
  const calls=[]
  globalThis.fetch=async(url,options)=>{
    url=String(url)
    calls.push(url)
    if(url==='https://oauth2.googleapis.com/token')return Response.json({access_token:'synthetic'})
    if(url==='https://openidconnect.googleapis.com/v1/userinfo')return Response.json({sub:'G',email:'test@example.invalid',email_verified:true})
    if(url==='https://sync.invalid/webhook'||url.startsWith('https://sheets.googleapis.com/'))return Response.json({ok:true})
    throw Error('Unmocked request blocked')
  }
  assert.equal((await call('A','ready')).database,true)
  Object.assign(env,{GOOGLE_CLIENT_ID:'fake',GOOGLE_CLIENT_SECRET:'fixture',PILOT_EMAILS:'test@example.invalid'})
  const go=(path,cookie='')=>worker.fetch(new Request(env.APP_ORIGIN+'/api/signup/google/'+path,{headers:{cookie}}),env)
  const start=await go('start')
  const state=new URL(start.headers.get('location')).searchParams.get('state')
  const cookie=start.headers.get('set-cookie').split(';')[0]
  assert.match((await go('callback?code=test&state=wrong',cookie)).headers.get('location'),/error/)
  assert.equal(calls.length,0)
  const login=await go('callback?code=test&state='+state,cookie)
  assert.equal(login.headers.get('location'),'/signup')
  assert.match(login.headers.get('set-cookie'),/HttpOnly/)
  assert.equal(calls.length,2)
  await call('unknown','signup/me',null,401)
  await call('A','signup/workspace',{name:'shop'},403,'https://other.invalid')
  for(const who of ['A','B'])await call(who,'signup/workspace',{name:'shop '+who},201)
  await call('A','signup/workspace',{name:'dup'},409)
  await call('A','chat',{message:'test',sender_id:'1',page_id:'B'},403)
  await call('A','knowledge?page_id=other',null,403)
  await call('A','overview?page_id=other',null,403)
  await call('unknown','overview',null,401)
  const {id}= (await call('A','signup/me')).shop
  const catalog=[{name:'Шоколад',price:15000,free:3,fee:6000,bulk:6,discount:12000},{name:'Багц',price:25000}]
  const draft={id,revision:0,catalog}
  await call('B','catalog',draft,403)
  await call('A','catalog',{...draft,catalog:[]},422)
  await call('A','catalog',draft)
  await call('A','catalog',draft,409)
  assert.deepEqual((await call('B','signup/me')).shop.catalog,[])
  const q={id,revision:1,name:'Шоколад',qty:2}
  await call('B','quote',q,403)
  await call('A','quote',{...q,qty:0},422)
  for(const [qty,value] of [[1,21000],[2,36000],[3,45000],[5,75000],[6,72000]]){
    assert.equal((await call('A','quote',{...q,qty})).total,value)
  }
  assert.deepEqual(await call('A','quote',{...q,name:'Багц',qty:1}),{subtotal:25000,delivery:null,total:null})
  const msg={sender_id:'demo',message:'Зурагтай шоколад 2 ширхэг авъя.'}
  assert.match((await call('A','chat',msg)).reply,/36,000/)
  assert.match((await call('A','chat',{...msg,message:'Үгүй ээ 6 болгочихъё.'})).reply,/72,000/)
  assert.equal((await call('A','chat',{...msg,message:'Мөнгөө буцааж авъя!'})).human_takeover,true)
  assert.equal((await call('B','chat',msg)).human_takeover,false)
  await call('A','chat/resume',msg)
  await call('A','orders',{...q,idempotency_key:'test_123456'},200)
  assert.equal((await call('B','orders')).orders.length,0)
  assert.equal((await call('A','orders')).orders.length,1)
  assert.equal((await call('A','signup/facebook/status')).enabled,false)
  assert.deepEqual((await call('A','inbox')).messages,[])
  const config={revision:0,enabled:false,tone:'friendly',emoji:true}
  await call('A','assistant',config)
  await call('A','assistant',config,409)
  assert.equal((await call('B','assistant')).emoji,0)
  const preview=await call('A','knowledge/auto-onboard',{preview:true,raw_text:'Багц — 25,000₮'})
  assert.equal(preview.catalog[0].price,25000)
  assert.equal((await call('A','knowledge')).revision,1)
  const order_id=(await call('A','orders')).orders[0].id
  const sync={order_id,provider:'n8n'}
  await call('B','sync',sync,503)
  env.SHOP_SYNC_CONFIG=JSON.stringify({[id]:{n8n:{url:'https://sync.invalid/webhook',token:'fake'},sheets:{spreadsheet_id:'fixture_of_16_chars',client_id:'fake',client_secret:'fake',refresh_token:'fake'}}})
  await call('A','sync',sync,404)
  db.prepare("INSERT INTO shop_orders(id,shop_id,request_key,revision,name,qty,amount,status,invoice_id,payment_id,paid_at) VALUES('paid1',?,'unique1',1,'test',2,36000,'paid','inv1','payment1',unixepoch())").run(id)
  sync.order_id='paid1'
  assert.equal((await call('A','sync',sync)).state,'sent')
  await call('A','sync',sync,409)
  assert.equal((await call('A','sync',{...sync,provider:'sheets'})).state,'sent')
  assert.equal((await call('A','sync')).events.length,2)
  assert.equal((await call('B','sync')).events.length,0)
  assert.equal(calls.length,5)
  const mock=globalThis.fetch
  const attempt=async()=>go('callback?code=test&state='+state,cookie)
  globalThis.fetch=async()=>{throw Error('private detail')}
  assert.equal((await attempt()).headers.get('location'),'/signup?error=google_token')
  let retries=0
  globalThis.fetch=async(url,opts)=>{
    if(String(url).endsWith('/userinfo') && !retries++)throw Error('timeout')
    return mock(url,opts)
  }
  assert.equal((await attempt()).headers.get('location'),'/signup')
  assert.equal(retries,2)
  globalThis.fetch=mock
  env.PILOT_EMAILS='other@example.invalid'
  assert.equal((await attempt()).headers.get('location'),'/signup?error=google_pilot')
  env.PILOT_EMAILS='test@example.invalid'

  assert.equal(calls.length,9)
  db.prepare("INSERT INTO bridge_events VALUES(?,'telegram','1','123','test','reply',unixepoch())").run(id)
  assert.equal((await call('A','sessions')).total,1)
  assert.equal((await call('B','sessions')).total,0)
  await call('B','sessions/telegram:123/takeover',{takeover:true},404)
  await call('A','sessions/telegram:123/takeover',{takeover:true})
  assert.equal((await call('A','sessions/telegram:123/messages')).is_human_takeover,true)
  assert.equal((await call('A','fintech/summary')).revenue,36000)
  assert.equal((await call('B','fintech/summary')).revenue,0)
  const home=await call('A','overview')
  assert.equal(home.chats,1)
  assert.equal(home.daily.length,14)
  assert.equal(home.daily.at(-1),36000)
  assert.equal(home.latest[0].amount,36000)
  assert.deepEqual((await call('B','overview')).latest,[])
  await call('A','retention/rules',{rule_type:'reminder',message:'hello',is_active:false,delay_hours:24})
  assert.equal((await call('B','retention/rules')).rules.length,0)
  assert.equal((await call('A','pages')).data[0].page_id,id)
  for(const url of ['cargo/summary','appointments/summary','automations/comments','automations/links']){
    await call('A',url)
    await call('B',url+'?page_id='+id,null,403)
  }
  await call('A','logout',{})
  await call('A','signup/me',null,401)
  db.exec('DROP VIEW channel_messages')
  await call('A','ready',null,503)
})
