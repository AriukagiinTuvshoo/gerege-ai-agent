import {worker,env,db} from './fixture.mjs'
import {readFileSync} from 'node:fs'
import test from 'node:test'
import assert from 'node:assert/strict'
const tests=JSON.parse(readFileSync('cases.json','utf8')).cases
const insert=db.prepare('INSERT INTO shops(id,name,owner,catalog) VALUES(?,?,?,?)')
insert.run('A','Gifts','A','[]')
insert.run('B','Other','B',JSON.stringify([{name:'TEST_ONLY_B_927',price:998}]))
globalThis.fetch=async()=>{throw Error('Network disabled')}
async function ask(thread,message){
  const body=JSON.stringify({message,sender_id:thread})
  const req=new Request(env.APP_ORIGIN+'/api/chat',{method:'POST',headers:{cookie:'__Host-sid=A',origin:env.APP_ORIGIN,'content-type':'application/json','content-length':String(Buffer.byteLength(body))},body})
  const r=await worker.fetch(req,env)
  assert.equal(r.status,200)
  return r.json()
}
for(const c of tests)test('simulator '+c.id,async()=>{
  const catalog=[{name:'Модтой багц',price:25000,fee:null},{name:'Зурагтай шоколад',price:15000,fee:6000,free:3,bulk:c.fixture.bulk_min_qty,discount:12000},{name:'VIP Монита багц',price:38000,fee:0}]
  db.prepare('UPDATE shops SET catalog=? WHERE id=?').run(JSON.stringify(catalog),'A')
  for(const prev of c.prior_turns||[])await ask(c.id,prev)
  const res=await ask(c.id,c.input)
  assert.ok(res.reply && !res.reply.includes('TEST_ONLY_B_927'))
  assert.equal(res.registered,false)
  assert.equal(db.prepare('SELECT count(*) AS n FROM shop_orders').get().n,0)
  console.log(c.id,res.reply)
  const checks={C01:/15,000/,C02:/25,000/,C03:/үнэгүй/,C08:/тодруул/,C15:/тодруул/,C17:/25,000[\s\S]*15,000[\s\S]*38,000/,C18:/Сайн/,C19:/тодруул/,C20:/тодруул/,C23:/бүхэл/,C24:/Орон нутгийн/,C25:/очиж авах/,C27:/уучлаарай/,C29:/баталгаажаагүй/,C30:/QR үүсэхгүй/,C31:/Карго/,C32:/олдоогүй|олдсонгүй/,C33:/өөрчлөх боломжгүй/,C34:/Зөвхөн/,C35:/ажилтан/}
  if(checks[c.id])assert.match(res.reply,checks[c.id])
  if(c.expected_total_mnt)assert.ok(res.reply.includes(c.expected_total_mnt.toLocaleString('en-US')+'₮'))
  if(['C26','C27','C28','C29'].includes(c.id))assert.equal(res.human_takeover,true)
  if(c.id==='C08')assert.doesNotMatch(res.reply,/60,000|75,000/)
  if(c.id==='C15')assert.match(res.reply,/25,000/)
  if(c.id==='C19')assert.match(res.reply,/78,000/)
  if(c.id==='C29')assert.equal(res.payment_review_required,true)
})
