import {drainJobs} from './jobs.mjs'
import {autopilot} from './autopilot.mjs'
import {imports} from './imports.mjs'
import {sample} from './assistant.mjs'
import {overview} from './overview.mjs'
import {commerce} from './commerce.mjs'
import {storefront,storeSettings} from './storefront.mjs'
import {operator} from './operator.mjs'
import {telegramSettings} from './telegram.mjs'
import {widget} from './widget.mjs'
import {admin} from './admin.mjs'
import {media} from './media.mjs'
import {consoleRoutes} from './console.mjs'
import {intelligence} from './intelligence.mjs'
import {integrations} from './integrations.mjs'
import {subscriptions} from './subscriptions.mjs'
import {automations} from './automations.mjs'
import {cargo} from './cargo.mjs'
import {appointments} from './appointments.mjs'
import {shopRoutes} from './shop.mjs'
import {bridges} from './bridges.mjs'
import {reports} from './reports.mjs'
import {channels} from './channels.mjs'
import {orders} from './orders.mjs'
import {operations,consume} from './operations.mjs'
import {validateCatalog} from './catalog.mjs'
const response = (data,status=200,extra={}) => Response.json(data,{status,headers:{
 'cache-control':'no-store','referrer-policy':'no-referrer','x-content-type-options':'nosniff',...extra}})
const fail = (status,detail) => response({detail},status)
const id = () => crypto.randomUUID()
const cookie = (name,val,seconds) => '__Host-'+name+'='+val+'; Secure; HttpOnly; SameSite=Lax; Path=/; Max-Age='+seconds
const hash = async s => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(s))),v=>v.toString(16).padStart(2,'0')).join('')
const redirect = (location,c) => new Response(null,{status:303,headers:{location,'set-cookie':c,'cache-control':'no-store','referrer-policy':'no-referrer'}})
// This pilot uses a separate Google callback and database. No production fallback.
const callback='/api/signup/google/callback'
async function google(url,env,read,now) {
 const cancel=(reason='google')=>redirect('/signup?error='+reason,cookie('state','',0))
 if (!env.GOOGLE_CLIENT_ID || !env.GOOGLE_CLIENT_SECRET || !env.PILOT_EMAILS) return cancel('google_config')
 const params={client_id:env.GOOGLE_CLIENT_ID.trim(),redirect_uri:env.APP_ORIGIN+callback}
 if(url.pathname.endsWith('/start')){
   const state=id()
   const query=new URLSearchParams({...params,response_type:'code',scope:'openid email',state})
   return redirect('https://accounts.google.com/o/oauth2/v2/auth?'+query,cookie('state',state,300))
 }
 const code=url.searchParams.get('code')
 if(!code || !read('state') || read('state')!==url.searchParams.get('state')) return cancel()
 let stage='google_token'
 try {
   const token=await fetch('https://oauth2.googleapis.com/token',{
     method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},
     body:new URLSearchParams({...params,code,grant_type:'authorization_code',client_secret:env.GOOGLE_CLIENT_SECRET.trim()}).toString(),
     redirect:'manual',signal:AbortSignal.timeout(12000)})
   const result=await token.json()
   if(!token.ok || !result.access_token) return cancel(result.error==='invalid_client'?'google_config':stage)
   stage='google_profile'
   let user
   for(let attempt=0;attempt<2;attempt++){
     try{
       const info=await fetch('https://openidconnect.googleapis.com/v1/userinfo',{
         headers:{Authorization:'Bearer '+result.access_token},redirect:'manual',signal:AbortSignal.timeout(7000)})
       if(info.status>=500 && !attempt)continue
       if(!info.ok)return cancel(stage)
       user=await info.json()
       break
     }catch{if(attempt)return cancel(stage)}
   }
   if(!user?.sub || !user.email || user.email_verified!==true)return cancel(stage)
   if(!env.PILOT_EMAILS.toLowerCase().split(',').map(x=>x.trim()).includes(user.email.toLowerCase()))return cancel('google_pilot')
   stage='google_session'
   const session=id()
   await env.DB.prepare('INSERT INTO sessions(hash,subject,expires) VALUES(?,?,?)')
     .bind(await hash(session),await hash(user.sub),now+28800).run()
   const r=redirect('/signup',cookie('sid',session,28800))
   r.headers.append('set-cookie',cookie('state','',0))
   return r
 } catch { return cancel(stage) }
}
const integer=(n,min=1)=>Number.isSafeInteger(n)&&n>=min&&n<=1000000000
async function handle(req,env,ctx){
 const u=new URL(req.url), path=u.pathname, now=Math.floor(Date.now()/1000)
 if(env.PILOT_ORIGIN&&u.origin===env.PILOT_ORIGIN&&req.method==='GET'&&['/','/login','/signup','/dashboard','/billing'].includes(path)){
   return Response.redirect(env.APP_ORIGIN+path,302)
 }
 if(u.origin!==env.APP_ORIGIN || u.protocol!=='https:') return fail(403,'Origin')
 const read=name=>req.headers.get('cookie')?.split(/; */).find(x=>x.startsWith('__Host-'+name+'='))?.split('=')[1]
 const get=req.method==='GET'
 if(path.startsWith('/s/')||path.startsWith('/api/store/'))return storefront(req,env,consume,hash)
 if(path==='/api/widget/chat')return widget(req,env,consume,hash)
 if(get&&path==='/api/manychat')return response({method:'POST',authentication:'required'})
 if(path==='/telegram/webhook'){
   const tenant=req.headers.get('x-gerege-shop')
   if(!/^[\w-]{1,100}$/.test(tenant||''))return fail(400,'Дэлгүүрээ заана уу.')
   return bridges(new Request(u.origin+path+'/'+tenant,req),env)
 }
 if(path.startsWith('/telegram/webhook/')||path==='/api/manychat')return (await bridges(req,env))||fail(404,'Олдсонгүй.')
 if(get&&path.startsWith('/r/'))return (await automations(req,env,null,null))||fail(404,'Олдсонгүй.')
 if(['/api/signup/billing/callback','/api/signup/billing/renew'].includes(path)||path.startsWith('/pay/'))return await subscriptions(req,env,null,{})||fail(404,'Олдсонгүй.')
 if(path==='/webhook')return channels(req,env,null,null,ctx)
 if(path==='/api/fintech/qpay/callback')return orders(req,env,null,null)
 if(get && (['/','/login','/signup','/dashboard','/billing','/scanner','/widget.js','/pilot.js','/automation','/automation.js','/automation.css','/imports','/imports.js','/offers.js',
   '/commerce','/commerce.js','/commerce.css','/operator','/operator.js','/operator.css',
   '/storefront','/storefront.js','/storefront-qr.js','/storefront.css','/telegram','/telegram.js'].includes(path)||/^\/static\/dashboard-ui\/[\w.-]+\.(css|woff2|txt)$/.test(path))){
   const legacy=['/dashboard','/billing','/scanner'].includes(path)
   const asset=await env.ASSETS.fetch(new Request(new URL(['/','/login','/signup'].includes(path)?'/':path,u)))
   const out=new Response(asset.body,asset)
   out.headers.set('Content-Security-Policy',(legacy?"script-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; ":"")+"default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
   out.headers.set('Referrer-Policy','no-referrer')
   return out
 }
 if(path==='/api/demo/greeting'&&req.method==='POST'&&req.headers.get('origin')===env.APP_ORIGIN)return sample(env,consume)
 if(get && path==='/api/signup/providers')return response({google:Boolean(env.GOOGLE_CLIENT_ID&&env.GOOGLE_CLIENT_SECRET&&env.PILOT_EMAILS)})
 if(get && path==='/api/live')return response({status:'ok'})
 if(get && ['/api/ready','/api/health'].includes(path)){
   const required=['sessions','shops','fb_flow','fb_pages','fb_inbox','shop_orders','conversations','sync_events','usage_limits','bridge_events','fb_replies','fb_comments','lead_details','assistant_settings','appointments','cargo_packages','comment_rules','referral_links','retention_rules','channel_messages','plan_invoices','integration_flags','shop_sheets','executive_settings','campaign_drafts','office_activity','shop_profiles','operator_messages','catalog_snapshots','daily_dispatch','fb_dispatch','autopilot','bot_quotes','bot_offers','page_checks','usage_daily','pilot_targets','fb_jobs','fb_ingress','crm_links','crm_stock','crm_reserved','crm_people','store_contacts','storefronts','telegram_quotes','telegram_bots','telegram_delivery']
   const rows=await env.DB.prepare("SELECT name FROM sqlite_master WHERE type IN ('table','view')").all()
   const present=new Set(rows.results.map(r=>r.name))
   if(required.some(name=>!present.has(name)))return fail(503,'D1 schema incomplete')
   return response({database:true,mode:'pilot'})
 }
 if(get && [callback,'/api/signup/google/start'].includes(path)){
   const ip=req.headers.get('cf-connecting-ip')||'unknown'
   if(!await consume(env.DB,'oauth:'+await hash(ip),60,20))return fail(429,'Түр хүлээнэ үү.')
   const result=await google(u,env,read,now)
   if(result.headers.get('location')==='/signup' && ctx?.waitUntil){
     ctx.waitUntil(env.DB.prepare('DELETE FROM sessions WHERE expires<=?').bind(now).run().catch(()=>{}))
   }
   return result
 }
 const remove=req.method==='DELETE'&&(path==='/api/pages'||path.startsWith('/api/pages/')||/^\/api\/automations\/(comments|links)\/\d+$/.test(path))
 const upload=['/api/upload-receipt','/api/chat/voice','/api/knowledge/import-pdf'].includes(path)
 if(!get && (req.headers.get('origin')!==u.origin||(!remove&&(req.method!=='POST'||!upload&&req.headers.get('content-type')?.split(';')[0]!=='application/json'))))return fail(403,'Origin')
 const sid=read('sid')
 const digest=sid&&await hash(sid)
 const auth=sid&&await env.DB.prepare('SELECT subject FROM sessions WHERE hash=? AND expires>?').bind(digest,now).first()
 if(get&&['/privacy','/terms','/data-deletion','/sales/demo'].includes(path))return Response.redirect('https://geregechat.com'+path,302)
 if(get&&path==='/admin')return Response.redirect(u.origin+(auth?'/dashboard':'/signup'),303)
 if(path==='/api/auth/login'&&!get)return fail(410,'Google бүртгэлээр нэвтэрнэ үү.')
 if(!auth) return fail(401,'Дахин нэвтэрнэ үү.')
 if(!get&&['/api/logout','/api/auth/logout'].includes(path)){
   await env.DB.prepare('DELETE FROM sessions WHERE hash=?').bind(digest).run()
   return response({},200,{'set-cookie':cookie('sid','',0)})
 }
 const isAdmin=(env.ADMIN_SUBJECTS||'').split(',').includes(auth.subject)&&!!auth.subject
 const shop=await env.DB.prepare('SELECT id,name,revision,catalog FROM shops WHERE owner=?').bind(auth.subject).first()
 if(get&&['/api/signup/me','/api/auth/me'].includes(path)) return response({authenticated:!!shop,signed_in:true,workspace_id:shop?.id,role:isAdmin?'admin':'client',page_id:shop?.id,page_name:shop?.name,shop:shop?{...shop,catalog:JSON.parse(shop.catalog)}:null})
 if(get&&/^\/(?:b\/)?[\w-]+$/.test(path)&&shop&&path.split('/').pop()===shop.id)return Response.redirect(u.origin+'/dashboard',303)
 if(!shop&&path!=='/api/signup/workspace'&&path!=='/api/pages')return fail(403,'Дэлгүүрээ үүсгэнэ үү.')
 if(!await consume(env.DB,'owner:'+auth.subject,60,60)){
   const row=await env.DB.prepare('SELECT expires FROM usage_limits WHERE bucket=?').bind('owner:'+auth.subject).first()
   const delay=Math.max(1,Math.min(60,(row?.expires??now+60)-now))
   return response({detail:delay+' секундын дараа дахин оролдоно уу.'},429,{'Retry-After':String(delay)})
 }
 if(shop&&['page_id','shop_id','workspace_id'].some(k=>u.searchParams.getAll(k).some(v=>v!==shop.id)))return fail(403,'Эрхгүй.')
 let b={}
 if(!get&&!remove&&!upload){
 if(!req.headers.has('content-length')||Number(req.headers.get('content-length'))>48000)return fail(413,'Мэдээлэл хэт урт.')
 b=await req.json().catch(()=>null)
 if(!b||typeof b!=='object'||Array.isArray(b))return fail(400,'JSON')
 }
 if(shop && [b.shop_id,b.workspace_id].some(v=>v!=null&&v!==shop.id))return fail(403,'Эрхгүй.')
 if(shop && get && path==='/api/overview')return response(await overview(env.DB,shop.id,now))
 if(shop && path.startsWith('/api/signup/facebook/'))return channels(req,env,shop,b)
 if(shop && b.page_id!=null&&b.page_id!==shop.id)return fail(403,'Эрхгүй.')
 if(shop && path.startsWith('/api/orders'))return (await orders(req,env,{...shop,owner:auth.subject},b))||fail(404,'Олдсонгүй.')
 if(shop){
   if((b.id!=null && b.id!==shop.id)||(b.page_id!=null && b.page_id!==shop.id))return fail(403,'Эрхгүй.')
   if(path==='/api/commerce')return commerce(req,env,shop,b)
   if(path==='/api/storefront')return storeSettings(req,env,shop,b)
   if(path==='/api/telegram')return telegramSettings(req,env,shop,b)
   if(path==='/api/operator'||path==='/api/operator/approve')return operator(req,env,shop,b)
   if(path.startsWith('/api/imports/'))return (await imports(req,env,{...shop,owner:auth.subject},b))||fail(404,'Олдсонгүй.')
   if(['/api/autopilot','/api/autopilot/offers','/api/autopilot/check','/api/autopilot/thread','/api/autopilot/preview'].includes(path))return autopilot(req,env,shop,b)
   if(path.startsWith('/api/admin/'))return isAdmin?(await admin(req,env,shop,b)||fail(404,'Олдсонгүй.')):fail(403,'Эрхгүй.')
   if(upload&&path!=='/api/upload-receipt')return await media(req,env,shop)||fail(405,'Аргаа шалгана уу.')
   if(path.startsWith('/api/automations/'))return (await automations(req,env,shop,b))||fail(404,'Олдсонгүй.')
   if(path.startsWith('/api/cargo/'))return (await cargo(req,env,shop,b))||fail(404,'Олдсонгүй.')
   if(path.startsWith('/api/appointments'))return (await appointments(req,env,shop,b))||fail(404,'Олдсонгүй.')
   const handled=await consoleRoutes(req,env,shop,b,isAdmin)||await integrations(req,env,shop,b)||await subscriptions(req,env,shop,b)||await intelligence(req,env,shop,b)||await shopRoutes(req,env,shop,b)||await reports(req,env,shop,b)||await operations(req,env,shop,b)
   if(handled)return handled
 }
 if(get)return fail(404,'Туршилтад байхгүй.')
 if(path==='/api/signup/workspace'||path==='/api/pages'){
   if(typeof b.name!=='string'||b.name.trim().length<2||b.name.length>80)return fail(422,'Нэрээ шалгана уу.')
   const r=await env.DB.prepare('INSERT INTO shops(id,owner,name) VALUES(?,?,?) ON CONFLICT(owner) DO NOTHING').bind(id(),auth.subject,b.name.trim()).run()
   return r.meta.changes===1?response({created:true},201):fail(409,'Байгууллага бүртгэлтэй.')
 }
 if(!shop||b.id!==shop.id)return fail(403,'Эрхгүй.')
 if(b.revision!==shop.revision)return fail(409,'Каталог өөрчлөгдсөн. Дахин ачаална уу.')
 if(path==='/api/catalog'){
   const rows=validateCatalog(b.catalog)
   if(!rows)return fail(422,'Барааны нэр, үнэ, давхардал, хямдралын нөхцөлөө шалгана уу.')
   const result=await env.DB.prepare('UPDATE shops SET catalog=?,revision=revision+1 WHERE id=? AND owner=? AND revision=? RETURNING revision').bind(JSON.stringify(rows),shop.id,auth.subject,b.revision).first()
   return result?.revision===b.revision+1?response({revision:result.revision}):fail(409,'Дахин ачаална уу.')
 }
 if(path==='/api/quote'){
   const item=JSON.parse(shop.catalog).find(s=>s.name===b.name)
   if(!item||!integer(b.qty)||b.qty>10000)return fail(422,'Тоо ширхэг, барааг шалгана уу.')
   const subtotal=(item.bulk&&b.qty>=item.bulk?item.discount:item.price)*b.qty
   const delivery=item.free&&b.qty>=item.free?0:item.fee
   return response({subtotal,delivery,total:delivery==null?null:subtotal+delivery})
 }
 return fail(404,'Энэ үйлдэл туршилтад байхгүй.')
}
export default {
 async scheduled(controller,env){
   if(env.META_AUTO_REPLY_ENABLED==='true'&&env.META_OUTBOUND_ENABLED==='true')await drainJobs(env)
 },
 async fetch(req,env,ctx){try{return await handle(req,env,ctx)}catch{
 if(new URL(req.url).pathname===callback)return redirect('/signup?error=google_service',cookie('state','',0))
 return fail(503,'Түр алдаа гарлаа. Дахин оролдоно уу.')}}}
