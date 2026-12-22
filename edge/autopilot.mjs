import {usage,increment} from './usage.mjs'
import {pricing,offers} from './offers.mjs'
import * as channel from './channels.mjs'
import {quoteChat} from './catalog.mjs'
import {clarify} from './assistant.mjs'
import {consume} from './operations.mjs'

const json=(v,status=200)=>Response.json(v,{status,headers:{'Cache-Control':'no-store'}})
const now=()=>Math.floor(Date.now()/1000)
const flags=env=>env.META_OUTBOUND_ENABLED==='true' && env.META_AUTO_REPLY_ENABLED==='true'
const select=(env,id)=>env.DB.prepare(`SELECT s.*,p.page_id,COALESCE(f.active,1) active,f.data,
 a.draft,a.enabled,a.page,a.excluded,a.revision AS version,a.since
 FROM shops s LEFT JOIN fb_pages p ON s.id=p.shop_id AND p.status='active'
 LEFT JOIN autopilot a ON s.id=a.shop LEFT JOIN shop_profiles f ON s.id=f.shop WHERE s.id=?`).bind(id).first()

export async function autopilot(req,env,shop,b){
 const db=env.DB
 if(new URL(req.url).pathname.endsWith('/offers'))return offers(req,env,shop,b)
 const s=await select(env,shop.id)
 if(new URL(req.url).pathname.endsWith('/check')){
   if(req.method!=='POST')return json({detail:'POST хүсэлт хэрэгтэй.'},405)
   if(!s.page_id)return json({detail:'Эхлээд Facebook Page холбоно уу.'},409)
   if(!await consume(db,'check:'+s.id,60,3))return json({detail:'Түр хүлээгээд дахин шалгана уу.'},429)
   const ok=await channel.runPageCheck(env,s.id,s.page_id)
   return json({ok},ok?200:409)
 }
 if(new URL(req.url).pathname.endsWith('/thread')){
   if(req.method!=='POST'||typeof b.sender!=='string'||!/^\d{1,32}$/.test(b.sender)||typeof b.takeover!=='boolean')
     return json({detail:'Яриагаа шалгана уу.'},422)
   const saved=await db.prepare(`INSERT INTO conversations(shop,thread,takeover,reason,updated)
     SELECT ?,?,?,?,unixepoch() WHERE EXISTS(SELECT 1 FROM fb_inbox WHERE shop_id=? AND page_id=? AND sender=?)
     ON CONFLICT(shop,thread) DO UPDATE SET takeover=excluded.takeover,reason=excluded.reason,updated=unixepoch()`)
     .bind(s.id,'facebook:'+b.sender,+b.takeover,b.takeover?'operator':'resumed',s.id,s.page_id??'',b.sender).run()
   if(saved.meta.changes&&b.takeover)await increment(db,s.id,'handoffs')
   return saved.meta.changes?json({ok:true}):json({detail:'Яриа олдсонгүй.'},404)
 }
 if(new URL(req.url).pathname.endsWith('/preview')){
   if(req.method!=='POST'||typeof b.text!=='string'||!b.text.trim()||b.text.length>2000||
     (b.postText!=null&&(typeof b.postText!=='string'||b.postText.length>10000)))return json({detail:'Жишээ асуултаа шалгана уу.'},422)
   const plan=answer(s,b.text,b.postText||'',null,!!b.postText)
   return json({reply:plan?.reply??null,publicReply:plan?.publicReply})
 }
 const connected=!!s.page_id,feed=env.META_FEED_ENABLED==='true',outbound=env.META_OUTBOUND_ENABLED==='true'
 const health=connected?await db.prepare(`SELECT status,messages,feed,checked,
 (SELECT max(created) FROM fb_inbox WHERE shop_id=? AND page_id=?) AS last_message,
 (SELECT max(created) FROM fb_comments WHERE shop_id=? AND page_id=?) AS last_comment
 FROM page_checks WHERE shop=? AND page=? AND checked IS NOT NULL AND status!='checking'
 ORDER BY id DESC LIMIT 1`).bind(s.id,s.page_id,s.id,s.page_id,s.id,s.page_id).first():null
 if(health){
   health.token=/^(?:app_|sub_|photo_|post_|verified|not_subscribed)/.test(health.status)&&!health.status.endsWith('_expired')?true:
     /(?:expired|key_error|page_mismatch)/.test(health.status)?false:null
   health.callback=health.status==='app_ready'?'ready':/^app_(?:vercel|other|missing|disabled|messages_missing|feed_missing)$/.test(health.status)?'other':'unknown'
 }
 const catalogCount=JSON.parse(s.catalog).length
 const verified=env.META_CHECKS_ENABLED!=='true'||(health?.callback==='ready'&&health?.messages&&health?.feed&&health.checked>=now()-86400)
 const ready=!!(verified&&connected&&flags(env)&&s.active&&catalogCount&&/^\d{1,32}$/.test(env.META_APP_ID||'')&&env.META_APP_SECRET&&/^[A-Za-z0-9+/]{43}=$/.test(env.FB_ENCRYPTION_KEY||'')&&env.META_VERIFY_TOKEN?.length>=16)
 if(req.method==='POST'){
   if((b.draftMode!=null&&typeof b.draftMode!=='boolean')||(b.draftMode&&b.enabled)||typeof b.enabled!=='boolean'||!Number.isSafeInteger(b.revision)||b.revision<0||
     !Array.isArray(b.excluded)||b.excluded.length>100||b.excluded.some(x=>typeof x!=='string'||!/^\d{1,32}(_\d{1,32})?$/.test(x)))
      return json({detail:'Постын дугаарыг шалгана уу.'},422)
   if(b.enabled&&!ready)return json({detail:'Сувгийн эрх болон каталогийг шалгана уу.'},409)
   const value=[s.page_id||'',Number(!!b.draftMode),+b.enabled,JSON.stringify([...new Set(b.excluded)])]
   const result=b.revision===0?
     await db.prepare('INSERT OR IGNORE INTO autopilot(shop,page,draft,enabled,excluded) VALUES(?,?,?,?,?)').bind(s.id,...value).run():
     await db.prepare(`UPDATE autopilot SET page=?,draft=?,enabled=?,excluded=?,revision=revision+1,since=unixepoch()
       WHERE shop=? AND revision=?`).bind(...value,s.id,b.revision).run()
   if(!result.meta.changes)return json({detail:'Тохиргоо өөрчлөгдсөн. Дахин ачаална уу.'},409)
   Object.assign(s,await select(env,s.id))
 }
 const stats=await db.prepare(`SELECT count(*) FILTER(WHERE status='sent') accepted,
 count(*) FILTER(WHERE status='failed' OR public_status='failed') failed,
 count(*) FILTER(WHERE status='unconfirmed' OR public_status='unconfirmed'
 OR (updated<unixepoch()-120 AND (status='pending' OR public_status='pending'))) AS unknown
 FROM fb_dispatch WHERE shop_id=? AND updated>=unixepoch()-86400`).bind(s.id).first()
 const posts=(await db.prepare(`SELECT c.post_id AS post,
 COUNT(*) AS comments,COUNT(*) FILTER(WHERE d.status='sent') AS accepted,
 COUNT(*) FILTER(WHERE d.status='failed' OR d.public_status='failed') AS failed,
 COUNT(*) FILTER(WHERE d.status='unconfirmed' OR d.public_status='unconfirmed') AS unknown
 FROM fb_comments c LEFT JOIN fb_dispatch d ON d.page_id=c.page_id AND d.shop_id=c.shop_id AND d.kind='comment' AND d.mid=c.comment_id
 WHERE c.shop_id=? AND c.page_id=? AND c.created>=unixepoch()-86400 GROUP BY c.post_id ORDER BY max(c.created) DESC LIMIT 10`)
 .bind(s.id,s.page_id??'').all()).results
 const threads=(await db.prepare(`WITH recent AS (
 SELECT max(rowid) last FROM fb_inbox WHERE shop_id=? AND page_id=? GROUP BY sender ORDER BY last DESC LIMIT 10)
 SELECT i.sender,i.text,c.takeover,c.reason,q.post,
 CASE WHEN d.status='sent' THEN q.reply END reply,o.id order_id,o.status
 FROM recent JOIN fb_inbox i ON i.rowid=recent.last
 LEFT JOIN conversations c ON c.shop=i.shop_id AND c.thread='facebook:'||i.sender
 LEFT JOIN bot_quotes q ON q.shop=i.shop_id AND q.page=i.page_id AND q.mid=i.mid AND q.kind='message'
 LEFT JOIN fb_dispatch d ON d.shop_id=i.shop_id AND d.page_id=i.page_id AND d.kind='message' AND d.mid=i.mid
 LEFT JOIN shop_orders o ON o.shop_id=i.shop_id AND o.id=q.order_id ORDER BY recent.last DESC`)
 .bind(s.id,s.page_id??'').all()).results.map(t=>({...t,takeover:!!t.takeover}))
 const draftMode=!!s.draft&&!s.enabled&&s.page===s.page_id
 if(draftMode){
   for(const t of threads){
     if(!t.takeover){
       const proposal=answer(s,t.text||'','',null,false)
       if(proposal&&!proposal.hold)t.draft=proposal.reply
     }
   }
 }
 return json({health,draftMode,usage:await usage(env,s.id),trial:env.META_TRIAL_ONLY==='true',posts,threads,enabled:!!s.enabled&&s.page===s.page_id,ready,connected,feed,outbound,shop:s.name,catalogCount,
  revision:s.version||0,excluded:JSON.parse(s.excluded||'[]'),stats})
}

const confirm=/^(?:тийм|захиалъя|авъя|авья|баталъя|батлах|tiim|zahi avya|avya|yes)[.! ]*$/iu
const complaint=/гомдол|ирсэнгүй|оператор|хүнтэй|эвдэр|буцаа|төлсөн|шилжүүл|tulsun|operator|гүйлгээ|луйвар|хүлээж байна|буцаалт/iu
const reject=/^үгүй(?:\s|$)|боль|цуцал|авахгүй|авмааргүй|үнэтэй байна|хямдруулж|болих|захиалахгүй|үнэгүй өг|хямдарвал|avahgui|boliyo|tsutsal|stop|хэрэггүй|аваагүй/iu
const fmt=n=>n.toLocaleString('en-US')+'₮'
function answer(s,raw,post,prior,comment){
 const text=raw.toLowerCase().trim()
 if(!text||text.length>2000||complaint.test(text)||reject.test(text))return null
 const catalog=JSON.parse(s.catalog)
 const data=JSON.parse(s.data||'{}')
 if(!comment){
   if(/ажлын цаг|хэдээс нээ|ажиллах цаг|ajliin tsag/.test(text)&&data.company?.working_hours)return {reply:data.company.working_hours}
   const faq=data.faqs?.find(x=>x.question?.toLowerCase()===text)
   if(faq?.answer)return {reply:faq.answer}
 }
 const request=/үнэ(?!тэй)|хэд|худалд|захиа|авъя|авья|хүргэлт|une|hed|avya|ib\b|price|захих|сонирх|мэдээлэл|зарах|авах/.test(text)
 if(comment&&!request)return null
 const direct=quoteChat(catalog,text)
 const named=direct?.item
 const selected=named||(!direct&&prior?.product)
 let product=catalog.find(i=>i.name===selected)
 if(comment){
   const matches=catalog.filter(i=>post.toLowerCase().includes(i.name.toLowerCase()))
   if(!product&&matches.length===1)product=matches[0]
   if(!matches.includes(product)||matches.length>1&&!named)product=null
 }
 const pub=comment?{publicReply:'Дэлгэрэнгүйг чатаар илгээлээ 😊'}:{}
 if(!product&&comment){
   const names=catalog.filter(i=>post.toLowerCase().includes(i.name.toLowerCase())).slice(0,5).map(i=>i.name)
   return {reply:names.length>1?'Аль барааг сонирхож байна вэ? '+names.join(' · ')+'. Нэрийг нь бичээрэй.':'Ямар бараа сонирхож байна вэ? Нэрийг нь бичээрэй.',...pub}
 }
 if(!product)return null
 if(product.requires_confirmation)return {reply:'Барааны нөхцөлийг ажилтнаас тодруулъя.',hold:true}
 if(post){
   // A price from another product line must not override this product.
   const rows=post.split(/\r?\n/)
   const belongs=line=>catalog.filter(i=>line.toLowerCase().includes(i.name.toLowerCase()))
   const relevant=rows.filter(line=>{
     const owners=belongs(line)
     return !owners.length||owners.includes(product)
   }).join('\n')
   const amounts=[...relevant.matchAll(/(\d[\d ,]*)\s*₮/g)].map(m=>Number(m[1].replace(/[ ,]/g,'')))
   if(amounts.some(n=>![product.price,product.base,product.offer?.price,product.fee,product.discount].includes(n)))
     return {reply:'Постын үнийг нягтлах шаардлагатай байна. Ажилтнаас тодруулъя.',hold:true}
 }
 const quantity=text.match(/^(\d{1,5})\s*(?:ширхэг|ш|sh|shirheg)?(?:\s*(?:авъя|авья|болго|avya|bolgo|хэд вэ|хэд))?[?.!]*$/u)
 const qty=named?direct.qty:quantity?Number(quantity[1]):null
 if(!named&&!quantity&&!request&&!comment)return null
 if(!named&&!quantity&&!comment&&!/^(?:үнэ|une|хэд|hed|хүргэлт|hurgelt)(?:\s+(?:хэд|нь|вэ|бэ|hed|ve|be|юм|бэ))*[?.! ]*$/iu.test(text))return null
 if(named&&/\d/.test(text)&&!/(^|\s)\d{1,5}(?:\s*(?:ширхэг|ш|sh|shirheg|шоколад|модтой|vip|зурагтай|shokolad|modtoi)|$)/iu.test(text))return {reply:'Тоо ширхгээ тодруулна уу.'}
 if((/\d/.test(text)&&!qty)||qty>10000)return {reply:'Барааны тоог нэг бүхэл тоогоор бичнэ үү.'}
 const notice=product.offer&&!product.base?(now()>=product.offer.ends?'Урамшуулал дууссан. ':'Урамшуулал эхлээгүй. '):''
 const emoji=/бэлэг|шоколад|гар урлал/i.test(s.name+' '+product.name)?' 😊':''
 if(!qty)return {reply:notice+product.name+' · '+fmt(product.price)+(product.fee===0||product.free===1?' · Хүргэлт үнэгүй':'')+emoji+' Хэдэн ширхэг сонирхож байна вэ?',product:product.name,...pub}
 const q=quoteChat([product],qty+'ш '+product.name)
 if(q?.total==null)return {reply:'Хүргэлт болон нийт дүнг ажилтнаас тодруулъя.',hold:true}
 return {reply:notice+q.reply+emoji+' Захиалгаа батлах бол “Тийм” гэж бичээрэй.',product:product.name,qty,amount:q.total,...pub}
}

function open(s,e){
 return s?.enabled===1&&s.active===1&&s.page===e.pageId&&s.page_id===s.page&&s.since<=e.created&&
 !JSON.parse(s.excluded).some(id=>id===e.postId||s.page+'_'+id===e.postId)
}
async function stopped(env,id,e){
 return !!await env.DB.prepare('SELECT 1 FROM conversations WHERE shop=? AND thread=? AND takeover=1').bind(id,'facebook:'+e.sender).first()
}
export async function canSend(env,id,e,plan){
 const s=await select(env,id)
 return (!plan.until||now()<plan.until)&&flags(env)&&open(s,e)&&plan.version===s.version&&plan.revision===s.revision&&!(await stopped(env,id,e))
}
export async function planReply(env,id,e){
 let s=await select(env,id)
 if(!flags(env)||!open(s,e)||await stopped(env,id,e))return null
 const db=env.DB, comment=e.kind==='comment'
 const text=e.text.trim()
 const thread='facebook:'+e.sender
 const handoff=async reason=>{await db.prepare(`INSERT INTO conversations(shop,thread,takeover,reason,updated)
 VALUES(?,?,1,?,unixepoch()) ON CONFLICT(shop,thread) DO UPDATE SET takeover=1,reason=excluded.reason,updated=unixepoch()`).bind(id,thread,reason).run()
   await increment(db,id,'handoffs')
 }
 if(complaint.test(text)){
   if(!comment)await handoff('operator')
   return null
 }
 if(comment&&(!e.postId||reject.test(text)))return null
 const prior=comment?null:await db.prepare(`SELECT q.*,d.status,d.created FROM fb_dispatch d LEFT JOIN bot_quotes q
 ON d.shop_id=q.shop AND d.page_id=q.page AND d.kind=q.kind AND d.mid=q.mid
 WHERE d.shop_id=? AND d.page_id=? AND (d.recipient_id=? OR (d.kind='message' AND d.sender=?))
 AND d.created>=? AND d.created>COALESCE((SELECT updated FROM conversations WHERE shop=d.shop_id AND thread='facebook:'||d.recipient_id),0) AND NOT(d.kind=? AND d.mid=?) ORDER BY d.created DESC,d.rowid DESC LIMIT 1`)
 .bind(id,e.pageId,e.sender,e.sender,Math.max(s.since,now()-86400),e.kind,e.mid).first()
 if(prior?.created>e.created)return null
 const valid=prior?.status==='sent'&&prior.product&&open(s,{...e,postId:prior.post})
 if(comment){
   const recent=await db.prepare(`SELECT 1 FROM fb_dispatch d JOIN fb_comments c ON d.shop_id=c.shop_id AND d.page_id=c.page_id AND d.mid=c.comment_id
    WHERE d.shop_id=? AND d.page_id=? AND d.sender=? AND c.post_id=? AND d.kind='comment'
    AND d.status IN ('pending','sent','unconfirmed') AND d.created>=? AND d.rowid <
    (SELECT rowid FROM fb_dispatch WHERE shop_id=? AND page_id=? AND kind='comment' AND mid=?) LIMIT 1`)
    .bind(id,e.pageId,e.sender,e.postId,now()-3600,id,e.pageId,e.mid).first()
   if(recent)return null
 }
 const post=comment?await channel.readPost(env,id,e.pageId,e.postId):''
 if(comment&&!post)throw Error('unavailable_post')
 const sourcePost=e.postId??(prior?.status==='sent'&&prior.post&&open(s,{...e,postId:prior.post})?prior.post:null)
 s=await pricing(db,s,sourcePost,now())
 let plan
 const change=valid&&text.match(/^(?:үгүй ээ |өө больё )?(\d{1,5})\s*(?:ш\s*)?(?:л\s*)?(?:болго|bolgo)[\p{L} ]*[.!]?$/iu)
 if(change)plan=answer(s,change[1]+'ш','',prior,false)
 else if(!comment&&reject.test(text))plan={reply:'Ойлголоо. Шинэ захиалга бүртгээгүй.'}
 else if(!comment&&confirm.test(text)&&valid&&prior.amount){
   const q=answer(s,prior.qty+'ш '+prior.product,'',null,false)
   if(!q?.amount||q.amount!==prior.amount||prior.revision!==s.revision){
     plan=q?.amount?{...q,reply:'Каталог өөрчлөгдлөө. '+q.reply}:{reply:'Барааны мэдээлэл өөрчлөгдлөө. Нэр, тоогоо дахин бичнэ үү.'}
   }else{
     const key='bot-'+e.pageId+'-'+prior.kind+'-'+prior.mid
     const order=await db.prepare(`INSERT INTO shop_orders(id,shop_id,request_key,revision,name,qty,amount)
      SELECT ?,s.id,?,s.revision,?,?,? FROM shops s JOIN autopilot a ON a.shop=s.id
      JOIN fb_pages p ON p.shop_id=s.id AND p.page_id=a.page AND p.status='active'
      WHERE s.id=? AND s.revision=? AND a.enabled=1 AND a.revision=? AND a.page=?
      AND NOT EXISTS(SELECT 1 FROM conversations WHERE shop=s.id AND thread=? AND takeover=1)
      AND NOT EXISTS(SELECT 1 FROM bot_offers o WHERE o.shop=s.id AND o.page=a.page AND o.product=? AND o.post=? AND o.revision=s.revision AND ((o.starts<=unixepoch() AND unixepoch()<o.ends)<>?))
      AND NOT EXISTS(SELECT 1 FROM shop_profiles WHERE shop=s.id AND active=0)
      ON CONFLICT(shop_id,request_key) DO NOTHING RETURNING id`)
      .bind(crypto.randomUUID(),key,q.product,q.qty,q.amount,id,s.revision,s.version,e.pageId,thread,q.product,sourcePost,Number(!!JSON.parse(s.catalog).find(x=>x.name===q.product)?.base)).first()
     if(!order)return null
     plan={reply:q.product+' × '+q.qty+' · '+fmt(q.amount)+' захиалгыг бүртгэлээ. Төлбөр хүлээгдэж байна.',order:order.id}
   }
 }else plan=answer(s,text,post||'',valid?prior:null,comment)
 if(!plan&&!comment&&sourcePost&&!valid&&/^\d+\s*(?:ш|sh|ширхэг)?$/iu.test(text))
    plan={reply:'Тоо ширхгийг авлаа. Аль барааг сонгосноо нэрээр нь бичнэ үү.'}
 if(!plan&&!comment&&/төлбөр|qpay|qr|данс|гүйлгээ/iu.test(text)){
   await handoff('payment')
   return null
 }
 if(!plan&&!comment)plan={reply:await clarify(env,db,s,text.toLowerCase(),consume)}
 if(plan?.hold){
   if(!comment)await handoff('price')
   else throw Error('post_price_review')
   return null
 }
 if(!plan)return null
 if(plan.product&&sourcePost){
  const offer=JSON.parse(s.catalog).find(x=>x.name===plan.product)?.offer
  if(offer)plan.until=now()<offer.starts?offer.starts:now()<offer.ends?offer.ends:null
 }
 await db.prepare(`INSERT INTO bot_quotes(shop,page,kind,mid,product,qty,amount,revision,post,order_id,reply)
 VALUES(?,?,?,?,?,?,?,?,?,?,?)`).bind(id,e.pageId,e.kind,e.mid,plan.product??null,plan.qty??null,plan.amount??null,
 s.revision,comment||plan.product||plan.order?sourcePost:null,plan.order??null,plan.reply).run()
 return {...plan,version:s.version,revision:s.revision}
}
