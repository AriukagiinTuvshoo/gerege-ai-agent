import { DatabaseSync } from 'node:sqlite'
import { readFileSync,readdirSync } from 'node:fs'
import { createHash } from 'node:crypto'
import worker from './worker.mjs'

  const db=new DatabaseSync(':memory:')

  for(const f of readdirSync(new URL('migrations/',import.meta.url)).sort())db.exec(readFileSync(new URL('migrations/'+f,import.meta.url),'utf8'))
  const env={APP_ORIGIN:'https://pilot.geregechat.com',DB:{
    prepare(sql){
      const query=db.prepare(sql)
      const statement={bind(...args){return {
        first:()=>query.get(...args),all:()=>({results:query.all(...args)}),
        batchResult:()=>query.columns().length?{results:query.all(...args)}:{meta:query.run(...args)},run:()=>({meta:query.run(...args)})
      }}}
      return {...statement,...statement.bind()}
    },async batch(stmts){db.exec('BEGIN')
      try{const result=stmts.map(s=>s.batchResult());db.exec('COMMIT');return result}
      catch(e){db.exec('ROLLBACK');throw e}}
  }}
  for(const name of ['A','B']){
    const hash=createHash('sha256').update(name).digest('hex')
    db.prepare('INSERT INTO sessions VALUES(?,?,?)').run(hash,name,Math.floor(Date.now()/1000)+60)
  }

export {worker,env,db}
