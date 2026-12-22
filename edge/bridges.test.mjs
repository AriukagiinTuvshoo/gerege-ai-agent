import test from 'node:test'
import assert from 'node:assert/strict'
import {DatabaseSync} from 'node:sqlite'
import {readFileSync} from 'node:fs'
import {bridges} from './bridges.mjs'

test('inbound shop credentials, deduplication, local quotes and operator takeover',async t=>{
  const db=new DatabaseSync(':memory:')
  t.after(()=>db.close())
  for(const f of ['0001','0004_operations','0005_bridges','0016_console']){
    db.exec(readFileSync(new URL('./migrations/'+f+'.sql',import.meta.url),'utf8'))
  }
  const keys={A:{telegram:'a'.repeat(40),manychat:'b'.repeat(40)},B:{telegram:'c'.repeat(40)}}
  const env={APP_ORIGIN:'https://pilot.test',BRIDGE_SECRETS_JSON:JSON.stringify(keys),
    DB:{prepare(sql){
      const q=db.prepare(sql)
      return {bind(...params){return {first:()=>q.get(...params),run:()=>({meta:q.run(...params)})}}}
    }}}
  for(const id of ['A','B']){
    const price=id==='A'?15000:20000
    db.prepare('INSERT INTO shops(id,owner,name,catalog) VALUES(?,?,?,?)').run(id,id,id,
      JSON.stringify([{name:'Шоколад',price,fee:6000,free:3}]))
  }
  async function call(path,headers,obj,status=200){
    const body=JSON.stringify(obj)
    const r=await bridges(new Request(env.APP_ORIGIN+path,{method:'POST',body,
      headers:{'Content-Type':'application/json','content-length':String(Buffer.byteLength(body)),...headers}}),env)
    assert.equal(r.status,status)
    return r.json()
  }
  const a='/telegram/webhook/A', b='/telegram/webhook/B',mc='/api/manychat'
  const tg={'X-Telegram-Bot-Api-Secret-Token':keys.A.telegram}
  const m={'Authorization':'Bearer '+keys.A.manychat,'X-Gerege-Shop':'A'}
  const data={update_id:101,message:{chat:{id:8,type:'private'},text:'2 шоколад'}}
  await call(a,{},data,403)
  await call(a+'?token=x',tg,data,403)
  await call(b,tg,data,403)
  assert.match((await call(a,tg,data)).reply,/36,000₮/)
  assert.equal((await call(a,tg,data)).duplicate,true)
  assert.match((await call(b,{'X-Telegram-Bot-Api-Secret-Token':keys.B.telegram},data)).reply,/46,000₮/)
  const msg={event_id:'101',subscriber_id:'8',text:'2 шоколад'}
  await call(mc,m,{...msg,page_id:'B'},403)
  await call(mc,m,{...msg,event_id:null},422)
  assert.match((await call(mc,m,msg)).reply,/36,000₮/)
  assert.equal((await call(mc,m,msg)).duplicate,true)
  assert.match((await call(mc,m,{...msg,event_id:'102',text:'6 болгоё'})).reply,/90,000₮/)
  db.exec("INSERT INTO conversations(shop,thread,takeover,updated) VALUES('A','manychat:8',1,0)")
  assert.equal((await call(mc,m,{...msg,event_id:'103'})).reply,null)
  env.BRIDGE_SECRETS_JSON=JSON.stringify({A:keys.A,B:keys.A})
  await call(a,tg,data,403)
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM bridge_events').get().n,5)
})
