import {test} from 'node:test'
import assert from 'node:assert/strict'
import {DatabaseSync} from 'node:sqlite'
import {readFileSync,readdirSync} from 'node:fs'
import {bridges} from './bridges.mjs'
import {telegramSettings} from './telegram.mjs'

test('Telegram owner connection, rejection, local test, chat, takeover, dedup, stale quote, payment pending, disconnect',async t=>{
  const d=new DatabaseSync(':memory:')
  t.after(()=>d.close())
  const dir=new URL('./migrations/',import.meta.url)
  for(const name of readdirSync(dir).filter(f=>f.endsWith('.sql')).sort())d.exec(readFileSync(new URL(name,dir),'utf8'))
  const env={APP_ORIGIN:'https://shop.test',FB_ENCRYPTION_KEY:Buffer.alloc(32,9).toString('base64'),DB:{prepare(s){
    const q=d.prepare(s)
    return {bind(...args){return {first:()=>q.get(...args),run:()=>({meta:q.run(...args)})}}}
  }}}
  const catalog=[{name:'Шоколад',price:15000,fee:6000,free:3}]
  for(const id of ['A','B'])d.prepare('INSERT INTO shops(id,owner,name,catalog) VALUES(?,?,?,?)').run(id,id,id,JSON.stringify(catalog))
  const botToken='1234567:'+'Q'.repeat(35),sent=[]
  let webhook='',secret,timeout=false,calls=0
  t.mock.method(globalThis,'fetch',async(url,options)=>{
    calls++
    assert.ok(url.startsWith('https://api.telegram.org/bot'+botToken+'/'))
    assert.equal(options.redirect,'manual')
    const payload=JSON.parse(options.body)
    let result
    switch(url.split('/').at(-1)){
      case 'getMe': result={id:1234567,is_bot:true,username:'mock_bot'};break
      case 'getWebhookInfo': result={url:webhook,pending_update_count:0};break
      case 'setWebhook': webhook=payload.url;secret=payload.secret_token;result=true;break
      case 'deleteWebhook': webhook='';result=true;break
      case 'sendMessage':
        assert.equal(payload.chat_id,'8')
        sent.push(payload.text)
        if(timeout)throw Error('network')
        result={message_id:sent.length};break
      default:throw Error('unexpected')
    }
    return Response.json({ok:true,result})
  })
  const manage=(action,data={},id='A')=>telegramSettings(new Request(env.APP_ORIGIN+'/api/telegram',{method:action?'POST':'GET'}),
    env,{id,name:id,catalog:JSON.stringify(catalog)},{id,action,...data})
  const options={token:botToken,confirm:true}
  assert.equal((await manage('connect',{...options,id:'B'})).status,403)
  assert.match((await (await manage('preview',{text:'2 шоколад'})).json()).reply,/36,000₮/)
  assert.equal(calls,0)
  webhook='https://other.test/active'
  assert.equal((await manage('connect',options)).status,409)
  webhook=''
  assert.equal((await manage('connect',options)).status,200)
  assert.equal(webhook,env.APP_ORIGIN+'/telegram/webhook/A')
  assert.equal((await manage('connect',options,'B')).status,409)
  assert.ok((await (await manage('check')).json()).connected)
  const raw=JSON.stringify(d.prepare('SELECT * FROM telegram_bots').get())
  assert.ok(!raw.includes(secret)&&!raw.includes(botToken))
  const status=await (await manage()).text()
  assert.ok(!status.includes(secret)&&!status.includes(botToken))
  const send=async(n,text,shop='A',key=secret)=>{
    const body=JSON.stringify({update_id:n,message:{chat:{type:'private',id:8},from:{id:8},text,date:Math.floor(Date.now()/1000)}})
    return bridges(new Request(env.APP_ORIGIN+'/telegram/webhook/'+shop,{method:'POST',body,headers:{
      'content-type':'application/json','content-length':String(Buffer.byteLength(body)),'x-telegram-bot-api-secret-token':key}}),env)
  }
  assert.equal((await send(1,'hello','B')).status,403)
  assert.equal((await send(1,'hello','A','tg_'+'a'.repeat(32))).status,403)
  await send(1,'/start')
  assert.match(sent.at(-1),/Шоколад/)
  await send(2,'2 шоколад')
  assert.match(sent.at(-1),/36,000₮/)
  assert.equal((await (await send(2,'2 шоколад')).json()).duplicate,true)
  await send(3,'Тийм')
  assert.match(sent.at(-1),/бүртгэгдлээ/)
  assert.equal((await (await send(3,'Тийм')).json()).duplicate,true)
  await send(4,'Тийм')
  assert.match(sent.at(-1),/санал алга/)
  const order=d.prepare('SELECT * FROM shop_orders').get()
  assert.equal(order.shop_id,'A');assert.equal(order.amount,36000);assert.equal(order.status,'pending')
  assert.ok(order.request_key.startsWith('telegram:8:'))
  await send(5,'2 шоколад')
  d.exec("UPDATE shops SET revision=revision+1 WHERE id='A'")
  await send(6,'Тийм')
  assert.match(sent.at(-1),/санал алга/)
  timeout=true
  await send(7,'2 шоколад')
  assert.equal((await (await manage()).json()).last.status,'unknown')
  timeout=false
  await send(8,'Тийм')
  assert.equal(d.prepare('SELECT count(*) n FROM shop_orders').get().n,1)
  d.exec("INSERT INTO crm_stock(shop_id,name,remaining) VALUES('A','Шоколад',1)")
  await send(9,'2 шоколад')
  await send(10,'Тийм')
  assert.match(sent.at(-1),/үлдэгдэл хүрэлцэхгүй/)
  assert.equal(d.prepare("SELECT remaining FROM crm_stock WHERE shop_id='A'").get().remaining,1)
  assert.equal(d.prepare('SELECT count(*) n FROM shop_orders').get().n,1)
  await send(11,'1 шоколад')
  await send(12,'Тийм')
  assert.equal(d.prepare("SELECT remaining FROM crm_stock WHERE shop_id='A'").get().remaining,0)
  assert.equal(d.prepare('SELECT count(*) n FROM shop_orders').get().n,2)
  d.exec("INSERT INTO conversations(shop,thread,takeover,updated) VALUES('A','telegram:8',1,0)")
  const before=sent.length
  await send(13,'2 шоколад')
  assert.equal(sent.length,before)
  assert.equal((await manage('disconnect',{confirm:true})).status,200)
  assert.equal(webhook,'')
  assert.equal((await send(14,'/menu')).status,403)
})
