import {autopilot} from './autopilot.mjs'
import {channels} from './channels.mjs'
import {clarify} from './assistant.mjs'

const json=(data,status=200)=>Response.json(data,{status,headers:{'cache-control':'private, no-store'}})
const fail=(detail,status)=>json({detail},status)
const now=()=>Math.floor(Date.now()/1000)
const hold=/гомдол|буцаа|хүнтэй|цуцал|оператор|шилжүүл|төлсөн|гүйлгээ|луйвар|төлбөр|тийм|авъя|авья|tiim|tulsun|operator|refund|cancel|stop|yes/iu

// No prompts, tokens or customer messages sent to the model on page load.
export async function operator(req,env,shop,b){
  if(!shop?.id)return fail('Дахин нэвтэрнэ үү.',401)
  const approve=new URL(req.url).pathname==='/api/operator/approve'
  const get=req.method==='GET'
  if(approve&&get||!get&&req.method!=='POST')return fail('Хүсэлтийн арга буруу.',405)
  if(!get&&req.headers.get('origin')!==env.APP_ORIGIN)return fail('Эрхгүй.',403)
  const db=env.DB
  const info=await db.prepare(`SELECT p.page_id AS page,p.name AS label,s.revision,COALESCE(f.active,1) AS active,
    h.status,h.messages,h.feed,h.checked,
    (SELECT max(created) FROM fb_comments WHERE shop_id=s.id AND page_id=p.page_id) AS lastComment,
    (SELECT max(created) FROM fb_inbox WHERE shop_id=s.id AND page_id=p.page_id) AS lastMessage
    FROM shops s LEFT JOIN fb_pages p ON p.shop_id=s.id AND p.status='active'
    LEFT JOIN shop_profiles f ON f.shop=s.id LEFT JOIN page_checks h ON h.id=(
      SELECT max(id) FROM page_checks WHERE shop=s.id AND page=p.page_id AND checked IS NOT NULL AND status!='checking')
    WHERE s.id=?`).bind(shop.id).first()
  if(!info)return fail('Дэлгүүр олдсонгүй.',404)
  const stale=()=>fail('Мэдээлэл шинэчлэгдсэн байна. Дахин ачаална уу.',409)
  const blocked=!info.page?'Facebook хуудсаа холбоно уу.':!info.active?'Дэлгүүр түр хаалттай.':
    env.META_TRIAL_ONLY==='true'?'Хязгаарласан туршилтад гараар илгээхгүй.':
    env.META_OUTBOUND_ENABLED!=='true'?'Messenger илгээлт унтраалттай. Нооргоо хянаж болно.':
    env.META_CHECKS_ENABLED==='true'&&(!info.messages||info.status!=='app_ready'||!(info.checked>=now()-86400))?
      'Автоматжуулалт хэсгээс Meta холболтоо дахин шалгана уу.':''
  if(!get){
    if(!info.page||b?.shop_id!==shop.id||b.page!==info.page||b.revision!==info.revision||typeof b.mid!=='string'||!b.mid||b.mid.length>512)return stale()
    if(approve&&blocked)return fail(blocked,403)
  }
  const threads=info.page?(await db.prepare(`WITH ranked AS (
     SELECT mid,sender,text,created,rowid AS seq,
      row_number() OVER(PARTITION BY sender ORDER BY created DESC,rowid DESC) AS rank
     FROM fb_inbox WHERE shop_id=? AND page_id=? AND created>unixepoch()-86400 AND created<=unixepoch())
   SELECT i.mid,i.sender,i.text,i.created,r.status,m.content
   FROM ranked i LEFT JOIN fb_replies r ON r.page_id=? AND r.mid=i.mid AND r.shop_id=?
   LEFT JOIN operator_messages m ON m.shop=? AND m.mid=i.mid AND m.sender=i.sender
   WHERE i.rank=1 ORDER BY i.created DESC,i.seq DESC LIMIT 25`)
   .bind(shop.id,info.page,info.page,shop.id,shop.id).all()).results:[]
  if(get)return json({shop:shop.name,id:shop.id,...info,blocked,threads})
  const item=threads.find(t=>t.mid===b.mid)
  if(!item||item.status||item.created<=now()-86370)return stale()
  if(!approve){
    if(!item.text.trim()||item.text.length>2000||hold.test(item.text))return json({draft:'',source:'manual'})
    const preview=await autopilot(new Request(env.APP_ORIGIN+'/api/autopilot/preview',{method:'POST'}),env,shop,{text:item.text})
    const plan=await preview.json()
    // Operator approval does not create an automatic order or confirmation prompt.
    if(plan.reply)return json({draft:plan.reply.replace(/ Захиалгаа батлах бол “Тийм” гэж бичээрэй\.$/u,''),source:'catalog'})
    const trace={}
    const draft=await clarify(env,db,shop,item.text.toLowerCase().trim(),null,trace)
    return json({draft,source:trace.model?'ai':'template'})
  }
  if(b.approved!==true||typeof b.text!=='string'||!b.text.trim()||b.text.length>2000)return fail('Хариугаа шалгаж батална уу.',422)
  const response=await channels(new Request(env.APP_ORIGIN+'/api/signup/facebook/reply',
    {method:'POST',headers:{origin:env.APP_ORIGIN}}),env,shop,
    {mid:item.mid,text:b.text,reviewVersion:info.revision,reviewPage:info.page})
  if(!response.ok){
    if([404,409].includes(response.status))return stale()
    if(response.status===502)return fail('Хүрсэн эсэх тодорхойгүй. Дахин илгээхгүй, Messenger-ээс шалгана уу.',502)
    return fail('Messenger холболтын тохиргоог шалгана уу.',response.status)
  }
  await db.prepare('INSERT INTO operator_messages(shop,sender,mid,content) VALUES(?,?,?,?)')
    .bind(shop.id,item.sender,item.mid,b.text.trim()).run()
  return json({status:'sent'})
}
