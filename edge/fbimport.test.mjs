import {test} from 'node:test'
import assert from 'node:assert/strict'
import {DatabaseSync} from 'node:sqlite'
import {readFileSync} from 'node:fs'
import {selection} from './fbimport.mjs'
import {imports} from './imports.mjs'
test('Verified image-to-story, scope, stale caption, temporary price and explicit consent',async t=>{
  const db=new DatabaseSync(':memory:')
  t.after(()=>db.close())
  for(const file of ['0001','0002_channels'])db.exec(readFileSync(new URL('./migrations/'+file+'.sql',import.meta.url),'utf8'))
  const shop={id:'A',owner:'owner',catalog:'[]',revision:0}
  db.exec("INSERT INTO shops(id,name,owner) VALUES('A','Store','owner')")
  const env={META_APP_ID:'123',FB_ENCRYPTION_KEY:Buffer.alloc(32).toString('base64'),DB:{prepare(s){
    const q=db.prepare(s)
    return {bind(...args){return {first:()=>q.get(...args)}}}
  }}}
  const iv=Buffer.alloc(12)
  const k=await crypto.subtle.importKey('raw',Buffer.alloc(32),'AES-GCM',false,['encrypt'])
  const secret=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:Buffer.from('page:A:44')},k,Buffer.from(JSON.stringify('test-only')))
  db.prepare("INSERT INTO fb_pages VALUES('A','44','Page',?,'active')").run(iv.toString('base64')+'.'+Buffer.from(secret).toString('base64'))
  let message='Шоколад 15,000₮\nМонита 38,000₮',page='44'
  t.mock.method(globalThis,'fetch',async(url,opts)=>{
    assert.equal(opts.headers.authorization,'Bearer test-only')
    const u=new URL(url)
    assert.equal(u.hostname,'graph.facebook.com')
    const id=u.pathname.split('/').at(-1)
    return Response.json(id==='81'?{id,from:{id:page},page_story_id:'44_99'}:{id,from:{id:page},message})
  })
  assert.throws(()=>selection('https://fake.test/photo.php?fbid=81','photo','44'))
  assert.throws(()=>selection('55_99','story','44'))
  assert.equal(selection('https://www.facebook.com/44/posts/99','story','44').value,'99')
  const b={id:'A',revision:0,sources:[{type:'facebook',kind:'story',text:'https://www.facebook.com/photo.php?fbid=81'}]}
  const call=(name,body=b)=>imports(new Request('https://local.test/api/imports/'+name,{method:'POST'}),env,shop,body)
  page='55'
  assert.equal((await call('preview')).status,422)
  page='44'
  const preview=await (await call('preview')).json()
  assert.equal(preview.facebook.post,'44_99')
  assert.equal(preview.diff.length,2)
  assert.equal(JSON.stringify(preview).includes('test-only'),false)
  const body={...b,confirmed:true,preview_id:preview.preview_id,resolutions:preview.diff.map(x=>({index:x.index,choice:'save',row:x.variants[0]}))}
  assert.equal((await call('confirm',body)).status,422)
  body.resolutions.forEach(x=>x.price_confirmed=true)
  const original=message
  message+='\n2027-01-10 хүртэл'
  assert.equal((await call('confirm',body)).status,409)
  const promo=await (await call('preview')).json()
  assert.equal(promo.facebook.temporary,true)
  assert.equal((await call('confirm',{...body,preview_id:promo.preview_id})).status,422)
  message=original
  assert.equal((await call('confirm',body)).status,200)
})