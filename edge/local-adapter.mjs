import {worker,env} from './fixture.mjs'
import {readFileSync} from 'node:fs'
import {createInterface} from 'node:readline'
env.ASSETS={fetch:async r=>{
 const path=new URL(r.url).pathname
 const file=path==='/'?'/index.html':path.includes('.')?path:path+'.html'
 const mime=file.endsWith('.css')?'text/css':file.endsWith('.woff2')?'font/woff2':file.endsWith('.js')?'application/javascript':'text/html; charset=utf-8'
 try{return new Response(readFileSync('public'+file),{headers:{'content-type':mime}})}
 catch{return new Response(null,{status:404})}
}}
env.DB.prepare('INSERT INTO shops(id,owner,name) VALUES(?,?,?)').bind('B','B','Admin QA').run()
globalThis.fetch=async()=>{throw Error('Network disabled')}
for await(const line of createInterface({input:process.stdin})){
 const {path,method,body,admin}=JSON.parse(line)
 env.ADMIN_SUBJECTS='B'
 const headers={cookie:'__Host-sid='+(admin?'B':'A'),origin:env.APP_ORIGIN}
 if(body){headers['content-type']='application/json';headers['content-length']=String(Buffer.byteLength(body))}
 const r=await worker.fetch(new Request(env.APP_ORIGIN+path,{method,body,headers}),env)
 console.log(JSON.stringify([r.status,Object.fromEntries(r.headers),Buffer.from(await r.arrayBuffer()).toString('base64')]))
}
