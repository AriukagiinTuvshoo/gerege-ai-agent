import {test} from 'node:test'
import assert from 'node:assert/strict'
import {worker,env,db} from './fixture.mjs'
const catalog=[{name:'Шоколад',price:15000,fee:6000,free:3}]
for(const id of ['A','B'])db.prepare('INSERT INTO shops(id,name,owner,catalog) VALUES(?,?,?,?)').run(id,id,id,JSON.stringify(catalog))
async function call(data,who='A',path='/api/commerce'){
 const body=data&&JSON.stringify({id:who,...data})
 const headers={cookie:'__Host-sid='+who,origin:env.APP_ORIGIN}
 if(body)Object.assign(headers,{'content-type':'application/json','content-length':String(Buffer.byteLength(body))})
 return worker.fetch(new Request(env.APP_ORIGIN+path,{headers,body,method:body?'POST':'GET'}),env)
}
const view=async who=>(await (await call(null,who)).json())
test('CRM tenant roles, tracked stock, races, retry and cancellation',async()=>{
 assert.equal((await call(null,'unknown')).status,401)
 assert.equal((await call({id:'B',action:'stock',version:0,name:'Шоколад',remaining:2})).status,403)
 assert.equal((await call({action:'stock',version:0,name:'Шоколад',remaining:1})).status,200)
 assert.equal((await call({action:'stock',version:0,name:'Шоколад',remaining:5})).status,409)
 assert.equal((await call({action:'stock',version:1,name:'Шоколад',remaining:-1})).status,422)
 const q=await (await call({action:'quote',message:'Шоколад 2ш'})).json()
 assert.equal(q.quote.total,36000)
 assert.equal(q.remaining,1)
 const order=n=>call({name:'Шоколад',qty:1,revision:0,idempotency_key:'parallel_'+n},'A','/api/orders')
 const results=await Promise.all(Array.from({length:20},(_,i)=>order(i)))
 assert.equal(results.filter(x=>x.status===200).length,1)
 assert.equal(results.filter(x=>x.status===409).length,19)
 const winner=results.findIndex(x=>x.status===200)
 assert.equal((await order(winner)).status,200)
 const state=await view('A')
 assert.equal(state.stock[0].remaining,0)
 assert.equal(state.stats.orders,1)
 assert.equal(state.stats.revenue,0)
 assert.equal((await view('B')).orders.length,0)
 const id=state.orders[0].id
 const person={action:'person',kind:'staff',name:'Ажилтан',phone:'',version:0}
 for(const who of ['A','B'])assert.equal((await call(person,who)).status,200)
 const own=(await view('A')).people[0],other=(await view('B')).people[0]
 const assign={action:'assign',order:id,staff:other.id,customer:null,version:0}
 assert.equal((await call(assign)).status,409)
 assert.equal((await call(assign,'B')).status,409)
 assert.equal((await call({...assign,staff:own.id})).status,200)
 assert.equal((await call({...assign,staff:own.id})).status,409)
 assert.equal((await call({...assign,version:1,staff:null,customer:own.id})).status,409)
 assert.equal((await call({action:'archive',person:own.id,version:1})).status,409)
 assert.equal((await call({...assign,version:1,staff:null})).status,200)
 assert.equal((await call({action:'archive',person:own.id,version:1})).status,200)
 const cancel=()=>call({},'A','/api/orders/'+id+'/cancel')
 assert.equal((await cancel()).status,200)
 assert.equal((await cancel()).status,409)
 assert.equal((await view('A')).stock[0].remaining,1)
 assert.equal((await view('A')).stats.cancelled,1)
 assert.equal((await view('B')).stock.length,0)
})
