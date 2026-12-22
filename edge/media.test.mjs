import {test} from 'node:test'
import assert from 'node:assert/strict'
import {env,db} from './fixture.mjs'
import {media} from './media.mjs'
test('isolated PDF preview and voice quote, tenant and quota checks',async t=>{
  const origin=env.APP_ORIGIN,shop={id:'A',catalog:'[]',revision:3}
  const pdf='/api/knowledge/import-pdf',voice='/api/chat/voice'
  const upload=async(path,owner='A',content)=>{
    const f=new FormData()
    f.append('page_id',owner)
    f.append('auto_train','true')
    f.append(path===pdf?'file':'audio_file',new Blob([content??(path===pdf?'%PDF-1.7 example bytes':'OggS example bytes')],{type:path===pdf?'application/pdf':'audio/ogg'}),path===pdf?'catalog.pdf':'test.ogg')
    const r=new Request(origin+path,{method:'POST',headers:{origin},body:f})
    r.headers.set('content-length',String((await r.clone().arrayBuffer()).byteLength))
    return media(r,env,shop)
  }
  const net=t.mock.method(globalThis,'fetch',()=>assert.fail('external'))
  let calls=0
  env.AI={toMarkdown:async()=>{calls++;return {format:'markdown',data:'Шоколад 15,000₮'}},
    run:async()=>{calls++;return {text:'Үнэ хэд вэ?'}}}
  assert.equal((await upload(pdf)).status,503)
  assert.equal((await upload(voice)).status,503)
  env.ENABLE_PDF_IMPORT=env.ENABLE_VOICE='true'
  assert.equal((await upload(pdf,'B')).status,403)
  assert.equal((await upload(voice,'B')).status,403)
  assert.equal((await upload(voice,'A','<html>fake media</html>')).status,415)
  assert.equal((await upload(voice,'A','OggS'+'z'.repeat(524288))).status,413)
  assert.equal(calls,0)
  const preview=await (await upload(pdf)).json()
  assert.equal(preview.saved,false)
  assert.equal(preview.revision,3)
  assert.equal((await (await upload(voice)).json()).transcript,'Үнэ хэд вэ?')
  assert.equal(calls,2)
  db.exec("UPDATE usage_limits SET count=10 WHERE bucket='voice:A'")
  assert.equal((await upload(voice)).status,429)
  assert.equal(calls,2)
  assert.equal(net.mock.callCount(),0)
})
