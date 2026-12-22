import {test} from 'node:test'
import assert from 'node:assert/strict'
import {createHmac} from 'node:crypto'
import {DatabaseSync} from 'node:sqlite'
import {readFileSync,readdirSync} from 'node:fs'
const db=new DatabaseSync(':memory:')
for(const file of readdirSync(new URL('migrations/',import.meta.url)).filter(x=>x.endsWith('.sql')).sort())db.exec(readFileSync(new URL('migrations/'+file,import.meta.url),'utf8'))
const env={APP_ORIGIN:'https://pilot.geregechat.com',DB:{prepare(sql){
  const s=db.prepare(sql)
  return {bind(...args){return {first:()=>s.get(...args),run:()=>({meta:s.run(...args)}),all:()=>({results:s.all(...args)})}}}
}}}
import {channels,readPost} from './channels.mjs'
import {dispatch} from './dispatch.mjs'

test('outbound is gated, bound to signed inbound, and never repeats an ambiguous send',async t=>{
  db.exec("INSERT INTO shops(id,name,owner) VALUES('a','test','A')")
  const key=Buffer.alloc(32),iv=Buffer.alloc(12)
  const aes=await crypto.subtle.importKey('raw',key,'AES-GCM',false,['encrypt'])
  const cipher=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:Buffer.from('page:a:44')},aes,Buffer.from('"testtoken"'))
  const secret=iv.toString('base64')+'.'+Buffer.from(cipher).toString('base64')
  db.prepare("INSERT INTO fb_pages VALUES('a','44','page',?,'active')").run(secret)
  Object.assign(env,{META_APP_ID:'8',META_APP_SECRET:'mock',META_VERIFY_TOKEN:'fake_test_verify_token',
    FB_ENCRYPTION_KEY:key.toString('base64'),META_FEED_ENABLED:'true',META_OUTBOUND_ENABLED:'true'})
  let mode='ok',allow=true
  const posts=[]
  t.mock.method(globalThis,'fetch',async(url,opts)=>{
    assert.equal(opts.headers.authorization,'Bearer testtoken')
    if(url.includes('/44_123?'))return Response.json({id:'44_123',from:{id:'44'},message:'post text'})
    if(url.includes('subscribed_apps'))return Response.json({data:[{id:'8',subscribed_fields:mode==='deny'?[]:['feed','messages']}]})
    posts.push(JSON.parse(opts.body))
    if(mode==='timeout')throw Error('timeout')
    if(mode==='error')return Response.json({error:{}},{status:403})
    if(url.endsWith('/comments'))return Response.json({id:'99'})
    return Response.json({message_id:'abc',recipient_id:'21'})
  })
  const event={kind:'comment',pageId:'44',mid:'123_7',postId:'44_123',sender:'101',text:'hello',created:Math.floor(Date.now()/1000)}
  const engine={planReply:async()=>({reply:'private',publicReply:'public',ruleId:1}),canSend:async()=>allow}
  const submit=(mid,changes={})=>dispatch(env,'a',{...event,mid,...changes},async()=>({token:'testtoken',base:'https://graph.facebook.com/v22.0/'}),engine)
  const lookup=mid=>db.prepare('SELECT * FROM fb_dispatch WHERE mid=?').get(mid)
  await submit('1')
  assert.equal(lookup('1'),undefined)
  env.META_AUTO_REPLY_ENABLED='true'
  assert.equal(await readPost(env,'b','44','44_123'),'')
  assert.equal(await readPost(env,'a','44','45_123'),'')
  assert.equal(await readPost(env,'a','44','44_123'),'post text')
  await submit('2',{created:1})
  await submit('3',{sender:'44'})
  allow=false
  await submit('4')
  allow=true
  mode='deny'
  await submit('5')
  mode='ok'
  db.exec("INSERT INTO conversations(shop,thread,takeover,updated) VALUES('a','facebook:101',1,1)")
  await submit('6')
  assert.equal(lookup('6').status,'skipped')
  assert.equal(posts.length,0)
  db.exec('DELETE FROM conversations')
  await Promise.all([submit('7'),submit('7')])
  assert.equal(posts.length,2)
  assert.deepEqual(posts[0].recipient,{comment_id:'7'})
  assert.equal(posts[1].message,'public')
  assert.equal(lookup('7').recipient_id,'21')
  assert.equal(lookup('7').public_status,'sent')
  mode='timeout'
  await submit('8')
  await submit('8')
  assert.equal(lookup('8').status,'unconfirmed')
  assert.equal(posts.length,3)
  mode='error'
  await submit('9')
  assert.equal(lookup('9').status,'failed')
  assert.equal(posts.length,4)
  mode='ok'
  await submit('10',{kind:'message',sender:'21'})
  assert.deepEqual(posts[4].recipient,{id:'21'})
  assert.equal(posts.length,5)
  const raw=JSON.stringify({object:'page',entry:[{id:'44',messaging:[{timestamp:Date.now(),sender:{id:'21'},recipient:{id:'44'},message:{mid:'signed',text:'hello'}}]}]})
  const signature='sha256='+createHmac('sha256','mock').update(raw).digest('hex')
  const webhook=()=>channels(new Request(env.APP_ORIGIN+'/webhook',{method:'POST',body:raw,headers:{'x-hub-signature-256':signature}}),env,null,null)
  await webhook()
  await webhook()
  assert.equal(lookup('signed').shop_id,'a')
  assert.equal(posts.length,5)
})
