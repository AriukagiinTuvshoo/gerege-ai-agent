import test from 'node:test'
import assert from 'node:assert/strict'
import {imports} from './imports.mjs'
import {DatabaseSync} from 'node:sqlite'
import {readFileSync} from 'node:fs'
const db=new DatabaseSync(':memory:')
for(const name of ['0001','0014_integrations','0017_admin'])db.exec(readFileSync(new URL('migrations/'+name+'.sql',import.meta.url),'utf8'))
const env={DB:{prepare(sql){
  const statement=db.prepare(sql)
  return {bind(...args){return {first:()=>statement.get(...args)}}}
}}}
test('catalog import tenant scope, stale revisions, preview, conflict, merge',async()=>{
  const shops=['A','B'].map(id=>({id,owner:id,catalog:JSON.stringify([{name:'Сүү',price:1000,fee:500},{name:'Талх',price:3000}]),revision:0}))
  for(const s of shops)db.prepare('INSERT INTO shops(id,owner,name,catalog) VALUES(?,?,?,?)').run(s.id,s.id,s.id,s.catalog)
  const body={id:'A',revision:0,sources:[{type:'post',text:'Шоколад 15,000₮ (5-аас дээш 12,000₮)'},{type:'csv',text:'нэр,үнэ\nСүү,"2,000"\nСүү,2000\nЦай,3000'},{type:'tsv',text:'name\tprice\nЦай\t5000'}]}
  async function call(mode,payload,status=200,shop=shops[0]){
    const r=await imports(new Request('https://local.test/api/imports/'+mode,{method:'POST'}),env,shop,payload)
    assert.equal(r.status,status)
    return r.json()
  }
  await call('preview',{...body,id:'B'},403)
  await call('preview',{...body,sources:[{type:'json',text:'[{"name":"A","price":-5}]'}]},422)
  db.prepare("INSERT INTO shop_sheets(id,shop,title,data) VALUES('q','A','x',?)").run('[["name","price"],["Сүү","1234"]]')
  const sheet={...body,sources:[{type:'sheet',sheet_id:'q'}]}
  await call('preview',sheet)
  await call('preview',{...sheet,id:'B'},422,shops[1])
  const p=await call('preview',body)
  assert.deepEqual(p.diff.map(x=>x.action),['conflict','update','conflict'])
  assert.equal(p.diff[1].variants[0].fee,500)
  assert.equal(p.diff[2].variants.length,2)
  assert.equal(db.prepare('SELECT sum(revision) n FROM shops').get().n,0)
  const commit={...body,preview_id:p.preview_id,confirmed:true,resolutions:p.diff.map(x=>({index:x.index,choice:'save',row:x.variants[0]}))}
  await call('confirm',commit,422)
  commit.resolutions[0].row.bulk=6
  commit.resolutions[2].choice='skip'
  await call('confirm',{...commit,id:'B'},409,shops[1])
  await call('confirm',{...commit,sources:body.sources.slice(0,2)},409)
  const result=await call('confirm',commit)
  assert.equal(result.count,3)
  assert.equal(result.revision,1)
  await call('confirm',commit,409)
  assert.equal(db.prepare("SELECT revision FROM shops WHERE id='B'").get().revision,0)
})
