import {test} from 'node:test'
import assert from 'node:assert/strict'
import {env,db} from './fixture.mjs'
import {pilotAllows} from './dispatch.mjs'
test('real trial is restricted to one Page, one post, one comment and the resulting Messenger recipient',async()=>{
 env.META_TRIAL_ONLY='true'
 db.exec("INSERT INTO shops(id,name,owner) VALUES('a','shop','A'); INSERT INTO pilot_targets(shop,page,post,expires) VALUES ('a','10','10_11',unixepoch()+3600)")
 const c={pageId:'10',postId:'10_11',kind:'comment',mid:'11_22',text:'Gerege test үнэ?',created:Math.floor(Date.now()/1000)}
 const ok=x=>pilotAllows(env,'a',{...c,...x})
 for(const bad of [{pageId:'20'},{postId:'10_12'},{text:'Үнэ?'},{kind:'message',sender:'24',text:'2ш'}])assert.equal(await ok(bad),false)
 assert.equal(await ok({}),true)
 assert.equal(await ok({mid:'11_23'}),false)
 db.prepare("INSERT INTO fb_dispatch(shop_id,page_id,kind,mid,sender,recipient_id,status,created) VALUES('a','10','comment','11_22','7','24','sent',?)").run(c.created)
 const step={kind:'message',sender:'24',text:'2ш'}
 assert.equal(await ok(step),true)
 assert.equal(await ok({...step,sender:'7'}),false)
 assert.equal(await ok({...step,text:'hello'}),false)
 db.exec("UPDATE pilot_targets SET expires=0")
 assert.equal(await ok(step),false)
})
