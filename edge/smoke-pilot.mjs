import {execFileSync} from 'node:child_process'
import {isIPv4} from 'node:net'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {createHash} from 'node:crypto'

const origin=process.argv[2]||''
if(origin!=="https://app.geregechat.com")assert.match(origin,/^https:\/\/gerege-pilot-[a-z0-9-]+\.[a-z0-9-]+\.workers\.dev$/)
const resolved=process.argv[3]
if(resolved)assert.ok(isIPv4(resolved)&&origin==='https://app.geregechat.com')
async function probe(path){
 if(!resolved)return fetch(origin+path,{redirect:'manual',signal:AbortSignal.timeout(12000)})
 const raw=execFileSync('curl',['--silent','--show-error','--max-time','15','--noproxy','*','--resolve','app.geregechat.com:443:'+resolved,'-i',origin+path],{maxBuffer:3000000})
 const split=raw.indexOf('\r\n\r\n')
 assert.ok(split>0)
 const [status,...lines]=raw.subarray(0,split).toString().split('\r\n')
 const headers=new Headers()
 for(const h of lines){const i=h.indexOf(':');if(i>0)headers.append(h.slice(0,i),h.slice(i+1).trim())}
 return new Response(raw.subarray(split+4),{status:Number(status.split(' ')[1]),headers})
}
const checks=[
 ['/api/live',200,{status:'ok'}],
 ['/api/ready',200,{database:true,mode:'pilot'}],
 ['/dashboard',200,'dashboard.html'],['/signup',200,'index.html'],
 ['/billing',200,'billing.html'],['/scanner',200,'scanner.html'],
 ['/static/dashboard-ui/dashboard.css',200,'static/dashboard-ui/dashboard.css'],
 ['/widget.js',200,'widget.js'],['/pilot.js',200,'pilot.js'],
 ...['/api/admin/metrics','/api/signup/me','/api/auth/me','/api/pages','/api/orders','/api/leads','/api/knowledge','/api/signup/billing','/api/sessions','/api/fintech/invoices'].map(path=>[path,401])
]
const digest=data=>createHash('sha256').update(data).digest('hex')
let errors=0
for(const [path,status,expected] of checks){
 try{
  const r=await probe(path)
  assert.equal(r.status,status)
  if(typeof expected==='string')assert.equal(digest(new Uint8Array(await r.arrayBuffer())),digest(readFileSync(new URL('./public/'+expected,import.meta.url))))
  else if(expected)assert.deepEqual(await r.json(),expected)
  if(path.startsWith('/api/'))assert.match(r.headers.get('cache-control')||'',/no-store/)
  console.log('PASS',path,status)
 }catch(e){
  errors++
  console.log('FAIL',path,e.code||e.name,typeof e.actual==='number'?e.actual:'')
 }
}
if(errors)process.exitCode=1
