import {test} from 'node:test'
import assert from 'node:assert/strict'
import {DatabaseSync} from 'node:sqlite'
import {readFileSync} from 'node:fs'
import {convert} from './convert.mjs'
test('approved shop identities and prices only, no secrets, no overwrites',()=>{
 const s={page_id:'org_A',name:"A's shop",confirmed:true,google_subject:'a'.repeat(64),_integrations:{token:'privatefixture'},services:[{name:'item',confirmed:true,unit_price_mnt:21000,always_free_delivery:true}]}
 const db=new DatabaseSync(':memory:')
 db.exec(readFileSync('migrations/0001.sql','utf8'))
 const sql=convert([s])
 assert.ok(!sql.includes('privatefixture'))
 db.exec(sql)
 assert.equal(JSON.parse(db.prepare('SELECT catalog FROM shops').get().catalog)[0].fee,0)
 assert.throws(()=>db.exec(sql))
 assert.throws(()=>convert([s,s]))
 assert.throws(()=>convert([{...s,confirmed:false}]))
 db.close()
})
