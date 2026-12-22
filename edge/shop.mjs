const json=(data,status=200)=>Response.json(data,{status,headers:{'Cache-Control':'no-store'}})
const bad=(status=422)=>json({detail:'Мэдээлэл болон эрхээ шалгана уу.'},status)
export async function shopRoutes(req,env,shop,b){
  const {pathname:path,searchParams:q}=new URL(req.url)
  const get=req.method==='GET', id=shop.id
  const query=(sql,...params)=>env.DB.prepare(sql).bind(id,...params)
  if(get&&(path==='/api/pages'||path==='/api/pages/detail'||path==='/api/pages/'+id)){
    const page={page_id:id,name:shop.name,revision:shop.revision}
    return json(path==='/api/pages'?{total:1,data:[page]}:page)
  }
  if(get&&path==='/api/sessions'){
    const limit=Number(q.get('limit')??200),offset=Number(q.get('offset')??0)
    if(!Number.isSafeInteger(limit)||limit<1||limit>1000||!Number.isSafeInteger(offset)||offset<0)return bad()
    const {total}=await query('SELECT COUNT(DISTINCT sender_id) total FROM channel_messages WHERE shop=?').first()
    const {results}=await query('SELECT m.sender_id,m.shop AS page_id,MAX(m.created) AS last_updated,COALESCE(c.takeover,0) AS is_human_takeover FROM channel_messages m LEFT JOIN conversations c ON m.shop=c.shop AND m.sender_id=c.thread WHERE m.shop=? GROUP BY m.sender_id ORDER BY last_updated DESC,m.sender_id LIMIT ? OFFSET ?',limit,offset).all()
    return json({total,limit,offset,data:results})
  }
  const session=path.match(/^\/api\/sessions\/([^/]+)\/(messages|takeover)$/)
  if(session){
    const sender=decodeURIComponent(session[1])
    if(!/^(facebook|telegram|manychat):[a-zA-Z0-9_-]{1,100}$/.test(sender))return bad()
    const msgs=await query('SELECT provider,event_id,message,created FROM channel_messages WHERE shop=? AND sender_id=? ORDER BY created DESC,event_id DESC LIMIT 100',sender).all()
    if(!msgs.results.length)return bad(404)
    if(get&&session[2]==='messages'){
      const state=await query('SELECT takeover FROM conversations WHERE shop=? AND thread=?',sender).first()
      const replies=await query("SELECT created,content,'agent' sender_type FROM operator_messages WHERE shop=? AND sender=? ORDER BY created DESC LIMIT 100",sender).all()
      const incoming=msgs.results.reverse().map(m=>({...m,content:m.message,sender_type:'user'}))
      return json({sender_id:sender,page_id:id,is_human_takeover:!!state?.takeover,messages:incoming.concat(replies.results.reverse()).sort((a,b)=>a.created-b.created).slice(-100)})
    }
    if(get||session[2]!=='takeover'||typeof b.takeover!=='boolean')return bad()
    await query("INSERT INTO conversations(shop,thread,takeover,reason,updated) VALUES(?,?,?,'manual',unixepoch()) ON CONFLICT(shop,thread) DO UPDATE SET takeover=excluded.takeover,reason='manual',updated=unixepoch()",sender,Number(b.takeover)).run()
    return json({status:'success',page_id:id,is_human_takeover:b.takeover})
  }
  if(path==='/api/retention/rules'){
    if(get)return json({rules:(await query('SELECT rule_type,message,delay_hours,is_active FROM retention_rules WHERE shop=?',).all()).results,delivery_enabled:false})
    if(!/^[a-z_]{2,48}$/.test(b.rule_type||'')||typeof b.message!=='string'||!b.message.trim()||b.message.length>1500||
      !Number.isInteger(b.delay_hours)||b.delay_hours<1||b.delay_hours>720||typeof b.is_active!=='boolean')return bad()
    await query('INSERT INTO retention_rules VALUES(?,?,?,?,?) ON CONFLICT(shop,rule_type) DO UPDATE SET delay_hours=excluded.delay_hours,message=excluded.message,is_active=excluded.is_active',b.rule_type,b.delay_hours,b.message.trim(),Number(b.is_active)).run()
    return json({saved:true,delivery_enabled:false})
  }
  if(get&&['/api/n8n/config','/api/sheets-sync/config'].includes(path)){
    const provider=path.includes('n8n')?'n8n':'sheets'
    return json({configured:!!JSON.parse(env.SHOP_SYNC_CONFIG||'{}')[id]?.[provider],provider})
  }
  if(get&&path==='/api/meta/webhook-config'){
    const page=await query('SELECT page_id,status FROM fb_pages WHERE shop_id=?').first()
    return json({webhook_url:env.APP_ORIGIN+'/webhook',connected:page?.status==='active',page_id:page?.page_id??null})
  }
  if(get&&path==='/api/fintech/summary'){
    const totals=await query("SELECT COUNT(*) order_count, COUNT(CASE WHEN status='invoiced' THEN 1 END) pending_count, COALESCE(SUM(CASE WHEN status='paid' AND date(paid_at,'unixepoch','+8 hours')=date('now','+8 hours') THEN amount END),0) today_revenue,COUNT(CASE WHEN status='paid' THEN 1 END) paid_count,COALESCE(SUM(CASE WHEN status='paid' THEN amount END),0) revenue FROM shop_orders WHERE shop_id=?").first()
    return json({...totals,total_revenue:totals.revenue,issued_count:0})
  }
  return null
}
