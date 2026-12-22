import {validateCatalog} from './catalog.mjs'
import {channels} from './channels.mjs'
import {orders} from './orders.mjs'
const json=(body,status=200)=>Response.json(body,{status,headers:{'cache-control':'no-store'}})
const fail=(detail='Мэдээллээ шалгана уу.',status=422)=>json({detail},status)
const pick=(o,keys)=>Object.fromEntries(keys.map(k=>[k,typeof o?.[k]==='string'?o[k].trim().slice(0,1500):'']))
async function knowledge(db,s,b){
 const old=JSON.parse(s.catalog)
 if(!b){
   const profile=await db.prepare('SELECT data FROM shop_profiles WHERE shop=?').bind(s.id).first()
   const data=JSON.parse(profile?.data||'{}')
   const services=old.map(v=>({name:v.name,price:v.price,description:data.descriptions?.find(d=>d.name===v.name)?.description||''}))
   return json({...data,revision:s.revision,catalog:old,services})
 }
 if(b.revision!==s.revision)return fail('Мэдээлэл өөрчлөгдсөн. Дахин ачаална уу.',409)
 const links=pick(b.links,['facebook_group','telegram_group'])
 for(const v of Object.values(links))if(v&&(!URL.canParse(v)||new URL(v).protocol!=='https:'))return fail()
 if(!Array.isArray(b.services)||!Array.isArray(b.faqs||[])||b.faqs?.length>100)return fail()
 const rows=b.services.map(v=>({...old.find(o=>o.name===v?.name),name:v?.name,price:Number(String(v?.price).replace(/[,₮\s]/g,''))}))
 const clean=!rows.length&&!old.length?[]:validateCatalog(rows)
 if(!clean)return fail('Үнэ, нэр, хямдрал болон тоо ширхгийг шалгана уу.')
 const data={company:pick(b.company,['name','phone','working_hours','address','description']),links,
   bank:pick(b.bank,['bank_name','account_number','account_name','instruction']),
   descriptions:b.services.map(v=>pick(v,['name','description'])),faqs:(b.faqs||[]).map(v=>pick(v,['question','answer']))}
 const [,saved]=await db.batch([
   db.prepare('INSERT INTO shop_profiles(shop,data) SELECT id,? FROM shops WHERE id=? AND revision=? ON CONFLICT(shop) DO UPDATE SET data=excluded.data').bind(JSON.stringify(data),s.id,b.revision),
   db.prepare('UPDATE shops SET catalog=?,revision=revision+1 WHERE id=? AND revision=?').bind(JSON.stringify(clean),s.id,b.revision)])
 return saved.meta.changes?json({status:'success',revision:b.revision+1}):fail('Дахин ачаална уу.',409)
}
export async function consoleRoutes(req,env,s,b,isAdmin){
 const u=new URL(req.url),p=u.pathname,post=req.method==='POST',db=env.DB
 if(p==='/api/knowledge')return knowledge(db,s,post?b:null)
 if(p==='/api/signup/activate'&&post){
   if(typeof b.active!=='boolean')return fail()
   await db.prepare('INSERT INTO shop_profiles(shop,active) VALUES(?,?) ON CONFLICT(shop) DO UPDATE SET active=excluded.active').bind(s.id,Number(b.active)).run()
   return json({active:b.active})
 }
 if(post&&p==='/api/fintech/create-invoice'){
   if(typeof b.lead_id!=='string'||!/^[-a-f0-9]{36}$/.test(b.lead_id))return fail('Бүртгэлтэй захиалгаа сонгоно уу.')
   const row=await db.prepare('SELECT amount FROM shop_orders WHERE id=? AND shop_id=?').bind(b.lead_id,s.id).first()
   if(!row||row.amount!==b.amount)return fail('Захиалгын дүн тохирохгүй байна.',409)
   const result=await orders(new Request(u.origin+'/api/orders/'+b.lead_id+'/invoice',{method:'POST'}),env,s,{id:s.id})
   return result.ok?json({success:true,pay_url:'/pay/'+b.lead_id}):result
 }
 const msg=p.match(/^\/api\/sessions\/([^/]+)\/send$/)
 if(post&&msg){
   const sender=decodeURIComponent(msg[1])
   if(!/^facebook:\d+$/.test(sender))return fail('Зөвхөн холбогдсон Facebook чатаар хариулах боломжтой.')
   const row=await db.prepare('SELECT mid FROM fb_inbox WHERE shop_id=? AND sender=? ORDER BY created DESC,rowid DESC LIMIT 1').bind(s.id,sender.slice(9)).first()
   if(!row)return fail('Яриа олдсонгүй.',404)
   const result=await channels(new Request(u.origin+'/api/signup/facebook/reply',{method:'POST',headers:{origin:u.origin}}),env,s,{mid:row.mid,text:b.message})
   if(result.ok)await db.prepare('INSERT INTO operator_messages(shop,sender,mid,content) VALUES(?,?,?,?)').bind(s.id,sender,row.mid,b.message.trim()).run()
   return result
 }
 const page=p.match(/^\/api\/pages\/([^/]+)(?:\/(.*))?$/)
 if(page&&!['detail','credentials','gemini_key'].includes(page[1])&&decodeURIComponent(page[1])!==s.id)return fail('Эрхгүй.',403)
 if(p==='/api/update-keys'||/\/api\/pages\/(?:[^/]+\/)?(?:gemini_key|credentials)$/.test(p))
   return fail('Нууц түлхүүрийг зөвхөн Worker Secrets дээр тохируулна.',403)
 if(req.method==='DELETE'&&(p==='/api/pages'||p==='/api/pages/'+s.id))
   return fail('Устгах үйлдэл хаалттай. Автомат хариултыг түр зогсоож болно.',405)
 return null
}
