import {env,db} from './fixture.mjs'
import {integrations} from './integrations.mjs'
import test from 'node:test'
import assert from 'node:assert/strict'
test('integration scope, managed credentials, mock probes, sheet list, flags',async t=>{
  db.exec("INSERT INTO shops(id,owner,name) VALUES('a','a','one'),('b','b','two')")
  const origin=env.APP_ORIGIN
  const call=(id,path,b,method=b?'POST':'GET')=>integrations(new Request(origin+'/api/'+path,{method,headers:{origin}}),env,{id},b)
  const sid='synthetic_sheet_id'
  env.SHOP_SYNC_CONFIG=JSON.stringify({a:{n8n:{url:'https://mock.invalid/test',token:'hidden'},sheets:{spreadsheet_id:sid,refresh_token:'abc',client_id:'cid',client_secret:'hidden'}}})
  const mock=t.mock.method(globalThis,'fetch',async url=>{
    if(String(url)==='https://mock.invalid/test')return Response.json({})
    if(url==='https://oauth2.googleapis.com/token')return Response.json({access_token:'x'})
    if(url.startsWith('https://sheets.googleapis.com/'))return Response.json({sheets:[{properties:{title:'Orders'}}]})
    throw Error('unrecognized')
  })
  assert.equal((await call('a','n8n/config',{n8n_webhook_url:'https://other.invalid'})).status,422)
  assert.equal((await call('a','pages/b/sheets')).status,403)
  assert.equal((await call('a','pages/a/sheets/add',{url:'other_sheet_value'})).status,403)
  assert.equal((await call('b','sheets-sync/test',{})).status,503)
  assert.equal((await call('a','meta/verify-connection',{})).status,503)
  assert.equal((await call('a','meta/inspect-token',{token:'test'})).status,422)
  assert.equal(mock.mock.callCount(),0)
  assert.equal((await call('a','n8n/test',{})).status,200)
  assert.equal((await call('a','sheets-sync/test',{})).status,200)
  assert.equal(mock.mock.callCount(),3)
  const saved=await (await call('a','pages/a/sheets/add',{url:sid})).json()
  assert.ok(saved.id)
  assert.equal((await call('b','pages/b/sheets/'+saved.id,null,'DELETE')).status,404)
  assert.equal((await (await call('a','pages/a/sheets')).json()).sheets.length,1)
  assert.equal((await call('a','pages/a/sheets/'+saved.id,null,'DELETE')).status,200)
  assert.equal((await call('a','pages/a/sheets/upload',{rows:[['example']]})).status,200)
  assert.equal((await call('a','n8n/action',{action:'ping'})).status,200)
  assert.equal((await call('a','n8n/config',{enabled:false})).status,200)
  assert.equal((await call('a','sync',{provider:'n8n',order_id:'o'})).status,503)
  assert.equal((await call('a','sheets-sync/retry/o',{})).status,404)
  assert.equal((await call('a','n8n/config')).status,200)
  assert.ok(!(await (await call('a','n8n/config')).text()).includes('hidden'))
  assert.equal(mock.mock.callCount(),3)
})
