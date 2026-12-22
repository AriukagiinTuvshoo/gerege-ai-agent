import {test} from 'node:test'
import assert from 'node:assert/strict'
import {DatabaseSync} from 'node:sqlite'
import {readFileSync} from 'node:fs'
import {automations} from './automations.mjs'

test('automation ownership, no outbound, trusted redirects and counters',async t=>{
  const db=new DatabaseSync(':memory:')
  t.after(()=>db.close())
  for(const file of ['0001','0011_automation'])db.exec(readFileSync(new URL('./migrations/'+file+'.sql',import.meta.url),'utf8'))
  db.exec("INSERT INTO shops(id,owner,name) VALUES('a','a','a'),('b','b','b')")
  const origin='https://pilot.geregechat.com'
  const env={APP_ORIGIN:origin,DB:{prepare(sql){const st=db.prepare(sql);return {bind(...values){return{
    first:()=>st.get(...values),run:()=>({meta:st.run(...values)}),all:()=>({results:st.all(...values)})
  }}}}}}
  const outbound=t.mock.method(globalThis,'fetch',()=>assert.fail('outbound'))
  const call=(id,p,b,method=b?'POST':'GET')=>automations(new Request(origin+'/api/automations/'+p,{method,headers:{origin}}),env,{id},b)
  const go=code=>automations(new Request(origin+'/r/'+code),env,null)
  const body={name:'Gift',dm_message_text:'hello'}
  const {automation}=await (await call('a','comments',body)).json()
  const path='comments/'+automation.id
  assert.equal((await call('a',path,{...body,name:'edited'})).status,200)
  assert.equal((await call('b',path,body)).status,404)
  assert.equal((await call('b',path+'/toggle',{})).status,404)
  assert.equal((await call('b',path,null,'DELETE')).status,404)
  assert.equal((await (await call('a',path+'/toggle',{})).json()).automation.is_active,1)
  assert.equal((await call('b','comments?page_id=a')).status,403)
  assert.deepEqual((await (await call('b','comments')).json()).automations,[])
  const link={target_url:'/signup',code:'gift',automation_id:automation.id}
  for(const target_url of ['//host.invalid','/\\host.invalid','javascript:void(0)','https://geregechat.com@evil.invalid','/api/signup','/r/gift']){
    assert.equal((await call('a','links',{...link,target_url})).status,422)
  }
  assert.equal((await call('b','links',link)).status,409)
  assert.equal((await call('a','links',link)).status,200)
  assert.equal((await call('a','links',link)).status,409)
  assert.equal((await go('gift')).headers.get('location'),origin+'/signup')
  assert.equal((await (await call('a','links')).json()).links[0].clicks,1)
  assert.equal((await call('a',path+'/delete',{})).status,200)
  assert.equal((await go('gift')).status,404)
  assert.equal(outbound.mock.callCount(),0)
})
