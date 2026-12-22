// Offline migration and transaction checks for Windows hosts without workerd.
import { DatabaseSync } from 'node:sqlite'
import { readdirSync,readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
const dir=new URL('migrations/',import.meta.url)
const db=new DatabaseSync(':memory:')
db.exec('PRAGMA foreign_keys=ON')
const files=readdirSync(dir).filter(n=>n.endsWith('.sql')).sort()
for(const file of files){
 db.exec('BEGIN')
 try{
   db.exec(readFileSync(new URL(file,dir),'utf8'))
   if(file==='0018_reports.sql'){
     db.exec("INSERT INTO shops(id,owner,name) VALUES('sample','sample','Sample')")
     db.exec("INSERT INTO shop_orders(id,shop_id,request_key,revision,name,qty,amount) VALUES('old','sample','example1',0,'Chocolate',2,36000)")
   }
   db.exec('COMMIT')
 }catch(e){db.exec('ROLLBACK');throw e}
}
assert.equal(db.prepare("SELECT amount FROM shop_orders WHERE id='old'").get().amount,36000)
assert.deepEqual(db.prepare('PRAGMA foreign_key_check').all(),[])
assert.equal(db.prepare('PRAGMA integrity_check').get().integrity_check,'ok')
for(const name of ['bot_quotes','bot_offers','fb_dispatch','autopilot','page_checks'])
 assert.ok(db.prepare("SELECT name FROM sqlite_master WHERE name=? AND type='table'").get(name))
console.log(files.length,'migrations passed SQLite integrity and upgrade checks. Does not run workerd.')
db.close()
