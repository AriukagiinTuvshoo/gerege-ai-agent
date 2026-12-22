import {test} from 'node:test'
import assert from 'node:assert/strict'
import {DatabaseSync} from 'node:sqlite'
import {readFileSync} from 'node:fs'
import {createHmac} from 'node:crypto'
import {channels} from './channels.mjs'

test('Facebook state, owner selection, encryption, signature and delivery dedup',async t=>{
  const d=new DatabaseSync(':memory:')
  t.after(()=>d.close())
  for(const file of ['0001','0002_channels','0006_fb_replies'])d.exec(readFileSync(new URL('./migrations/'+file+'.sql',import.meta.url),'utf8'))
  d.exec("INSERT INTO shops(id,owner,name) VALUES('a','a','one'),('b','b','two')")
  const origin='https://pilot.geregechat.com'
  const env={APP_ORIGIN:origin,META_APP_ID:'21',META_LOGIN_CONFIG_ID:'45',META_VERIFY_TOKEN:'test-token-123456789',META_APP_SECRET:'dummy',
    FB_ENCRYPTION_KEY:Buffer.alloc(32).toString('base64'),
    DB:{prepare(sql){const stmt=d.prepare(sql);return {bind(...args){return {run:()=>({meta:stmt.run(...args)}),first:()=>stmt.get(...args)}}}}}}
  const token='test-page-token'
  let requests=0
  let failedRoute=''
  t.mock.method(globalThis,'fetch',async (u,options)=>{
    const path=new URL(u).pathname.split('/').slice(2).join('/')
    if(path===failedRoute)return Response.json({error:{message:'sensitive fixture'}},{status:400})
    if(path==='44/messages'){
      requests++
      assert.equal(options.headers.Authorization,'Bearer '+token)
      assert.equal(JSON.parse(options.body.get('recipient')).id,'100')
      if(requests>1)throw Error('timeout')
      return Response.json({message_id:'response1',recipient_id:'100'})
    }
    return Response.json({
      'oauth/access_token':{access_token:'dummy'},
      'me/permissions':{data:['pages_show_list','pages_messaging','pages_manage_metadata','pages_read_engagement'].map(permission=>({permission,status:'granted'}))},
      'me/accounts':{data:[{id:'44',name:'page',tasks:['MANAGE'],access_token:token}]},
      me:{id:'44'},'44/subscribed_apps':{success:true}
    }[path])
  })
  async function pair(id){
    const call=(path,cookie='',body)=>channels(new Request(origin+'/api/signup/facebook/'+path,{headers:{cookie,origin},method:body?'POST':'GET'}),env,{id},body)
    for(const [route,stage] of [['oauth/access_token','exchange'],['me/permissions','permissions'],['me/accounts','accounts']]){
      failedRoute=route
      const flow=await call('start')
      const cookie=flow.headers.get('set-cookie').split(';')[0]
      const state=new URL(flow.headers.get('location')).searchParams.get('state')
      const result=await call('callback?code=abc&state='+state,cookie)
      assert.equal(result.headers.get('location'),'/signup?error=fb_'+stage)
    }
    failedRoute=''
    const start=await call('start')
    const cookie=start.headers.get('set-cookie').split(';')[0]
    const path='callback?code=abc&state='+new URL(start.headers.get('location')).searchParams.get('state')
    assert.match((await call(path,'')).headers.get('location'),/expired/)
    assert.equal((await call(path,cookie)).headers.get('location'),'/signup?step=facebook')
    assert.match((await call(path,cookie)).headers.get('location'),/expired/)
    assert.deepEqual(await (await call('pages',cookie)).json(),{pages:[{id:'44',name:'page'}]})
    assert.ok(!d.prepare('SELECT choices FROM fb_flow WHERE shop_id=?').get(id).choices.includes(token))
    return call('connect',cookie,{page_id:'44'})
  }
  assert.equal((await pair('a')).status,200)
  assert.equal((await pair('b')).status,409)
  assert.ok(!d.prepare('SELECT secret FROM fb_pages').get().secret.includes(token))
  env.META_FEED_ENABLED='true'
  const body=JSON.stringify({object:'page',entry:[{id:'44',
    changes:[{field:'feed',value:{item:'comment',verb:'add',from:{id:'99'},comment_id:'12_34',post_id:'44_12',message:'hey'}}],
    messaging:[{timestamp:Date.now(),recipient:{id:'44'},sender:{id:'100'},message:{mid:'m1',text:'hi'}}]}]})
  const sig='sha256='+createHmac('sha256','dummy').update(body).digest('hex')
  const send=signature=>channels(new Request(origin+'/webhook',{method:'POST',body,headers:{'x-hub-signature-256':signature}}),env,null)
  assert.equal((await send('sha256='+'0'.repeat(64))).status,403)
  assert.equal((await send(sig)).status,200)
  assert.equal((await send(sig)).status,200)
  assert.deepEqual(d.prepare('SELECT shop_id FROM fb_inbox').all().map(x=>x.shop_id),['a'])
  assert.deepEqual(d.prepare('SELECT shop_id FROM fb_comments').all().map(x=>x.shop_id),['a'])
  const sample={item:'comment',verb:'add',post_id:'44_12',message:'private sample'}
  const changes=[{sender_id:'98765',comment_id:1240},{sender_id:'44'},{},{from:{id:'44'},sender_id:'98765'},
    {from:{id:'99'},message:''},{sender_id:'98765',post_id:'bad'},{verb:'remove'}]
    .map((extra,i)=>({field:'feed',value:{...sample,comment_id:'12_'+(40+i),...extra}}))
  const raw=JSON.stringify({object:'page',entry:[{id:'44',changes}]})
  const signed='sha256='+createHmac('sha256','dummy').update(raw).digest('hex')
  const info=t.mock.method(console,'info',()=>{})
  const result=await channels(new Request(origin+'/webhook',{method:'POST',body:raw,headers:{'x-hub-signature-256':signed}}),env,null)
  assert.equal(result.status,200)
  assert.deepEqual(info.mock.calls[0].arguments,['meta_feed_counts',{invalidPage:0,disabled:0,other:1,missingSender:2,self:1,invalidTarget:1,empty:1,accepted:1}])
  info.mock.restore()
  assert.equal(d.prepare('SELECT count(*) AS n FROM fb_comments').get().n,2)
  assert.equal(d.prepare("SELECT sender FROM fb_comments WHERE comment_id='1240'").get().sender,'98765')
  const reply=(id,mid='m1')=>channels(new Request(origin+'/api/signup/facebook/reply',{headers:{origin},method:'POST'}),env,{id},{mid,text:'test'})
  assert.equal((await reply('a')).status,403)
  env.META_OUTBOUND_ENABLED='true'
  assert.equal((await reply('b')).status,404)
  assert.equal((await reply('a','12_34')).status,404)
  d.exec("INSERT INTO fb_inbox VALUES('a','44','old','100','hello',1),('a','44','m2','100','hello',unixepoch())")
  assert.equal((await reply('a','old')).status,404)
  assert.equal(requests,0)
  assert.equal((await reply('a')).status,200)
  assert.equal((await reply('a')).status,409)
  assert.equal((await reply('a','m2')).status,502)
  assert.equal((await reply('a','m2')).status,409)
  assert.equal(requests,2)
  assert.equal(d.prepare("SELECT status FROM fb_replies WHERE mid='m2'").get().status,'unconfirmed')
})
