import {quoteChat,parsePost} from './catalog.mjs'

const headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'}
const json=(data,status=200)=>Response.json(data,{headers,status})
const invalid=()=>json({detail:'Утгаа шалгана уу.'},422)
const disabled=()=>json({success:false,sent:0,detail:'Автомат илгээлт идэвхгүй. Зөвхөн ноорог боломжтой.'},501)
const text=(x,n)=>typeof x==='string'&&x.trim()&&x.length<=n
const within=(x,n)=>Number.isInteger(x)&&x>=1&&x<=n
const xml=value=>String(value??'').replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g,'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')

async function registrations(sql,id,p,excel){
  const limit=Number(p.get('limit')??500),offset=Number(p.get('offset')??0)
  const stage=p.get('status')||'',query=(p.get('search')||'').trim()
  if(!within(limit,2000)||!Number.isSafeInteger(offset)||offset<0||stage.length>40||query.length>100)return invalid()
  const source=" FROM shop_orders o LEFT JOIN lead_details l ON o.id=l.order_id WHERE o.shop_id=? AND (?='' OR COALESCE(l.stage,'шинэ')=?) AND (?='' OR instr(lower(o.name),lower(?))>0 OR instr(lower(l.notes),lower(?))>0)"
  const args=[id,stage,stage,query,query,query]
  const {total}=await sql('SELECT COUNT(*) total'+source,...args).first()
  const {results:data}=await sql("SELECT o.id,o.name service,o.qty,o.amount,coalesce(l.stage,'шинэ') status,o.status payment_status,coalesce(l.notes,'') notes,datetime(o.created,'unixepoch') created_at"+source+' ORDER BY o.created DESC,o.id DESC LIMIT ? OFFSET ?',...args,limit,offset).all()
  if(!excel)return json({total,limit,offset,data})
  const cols=['id','service','qty','amount','status','payment_status','notes','created_at']
  const row=cells=>'<Row>'+cells.map(v=>'<Cell><Data ss:Type="'+(typeof v==='number'?'Number':'String')+'">'+xml(v)+'</Data></Cell>').join('')+'</Row>'
  const ns='urn:schemas-microsoft-com:office:spreadsheet'
  const sheet='<?xml version="1.0" encoding="UTF-8"?><?mso-application progid="Excel.Sheet"?><Workbook xmlns="'+ns+'" xmlns:ss="'+ns+'"><Worksheet ss:Name="Orders"><Table>'+row(cols)+data.map(x=>row(cols.map(k=>x[k]))).join('')+'</Table></Worksheet></Workbook>'
  return new Response(sheet,{headers:{...headers,'Content-Type':'application/xml; charset=utf-8','Content-Disposition':'attachment; filename="orders.xml"','X-Total-Count':String(total),'X-Next-Offset':offset+data.length<total?String(offset+data.length):''}})
}
export async function intelligence(req,env,shop,b={}){
  const {pathname:path,searchParams:p}=new URL(req.url)
  if(!/^\/api\/(retention\/|copilot\/|executive\/|analytics\/roi$|office\/events$|registrations$|export\/excel$)/.test(path))return null
  const id=shop?.id,get=req.method==='GET',post=req.method==='POST'
  if(!id||[p.get('page_id'),b.page_id,b.shop_id].some(v=>v!=null&&v!==id))return json({detail:'Эрхгүй.'},403)
  const sql=(s,...args)=>env.DB.prepare(s).bind(...args)
  const one=async(s,...args)=>sql(s,id,...args).first()
  const rows=async(s,...args)=>(await sql(s,id,...args).all()).results
  if(get&&(path==='/api/registrations'||path==='/api/export/excel'))return registrations(sql,id,p,path.endsWith('excel'))
  if(get&&path==='/api/office/events'){
    const cursor=p.get('cursor')||'0'
    if(!/^\d{1,16}$/.test(cursor)||!Number.isSafeInteger(Number(cursor)))return invalid()
    const events=await rows('SELECT id,action,created FROM office_activity WHERE shop=? AND id>? ORDER BY id LIMIT 50',Number(cursor))
    return json({events,next_cursor:String(events.at(-1)?.id??cursor)})
  }
  if(get&&path==='/api/analytics/roi'){
    const seconds=Number(p.get('seconds_per_reply')??30),wage=Number(p.get('hourly_wage_mnt')??15000)
    if(!(seconds>0&&seconds<=3600)||!Number.isInteger(wage)||wage<0||wage>10000000)return invalid()
    const orders=await one("SELECT count(invoice_id) invoices_created,count(case when status='paid' then 1 end) invoices_paid,coalesce(sum(case when status='paid' then amount end),0) paid_revenue_mnt FROM shop_orders WHERE shop_id=?")
    const {bot_messages}=await one("SELECT count(*) bot_messages FROM fb_replies WHERE shop_id=? AND status='sent'")
    const contacts=await one('SELECT count(distinct sender_id) unique_contacts FROM channel_messages WHERE shop=?')
    const links=await one('SELECT coalesce(sum(clicks),0) link_clicks FROM referral_links WHERE page_id=?')
    const rules=await one('SELECT count(*) automations_total,coalesce(sum(is_active),0) automations_active FROM comment_rules WHERE page_id=?')
    const hours=bot_messages*seconds/3600
    return json({page_id:id,...orders,...contacts,...links,...rules,bot_messages,comment_replies:null,total_interactions:bot_messages,seconds_per_reply_assumption:seconds,estimated_hours_saved:+hours.toFixed(3),estimated_cost_saved_mnt:Math.round(hours*wage),payment_conversion_pct:orders.invoices_created?+(100*orders.invoices_paid/orders.invoices_created).toFixed(2):0})
  }
  if(get&&path==='/api/executive/preview'||post&&path==='/api/executive/send-report'){
    const date=(post?b.date_str:p.get('date_str'))||new Date(Date.now()+28800000).toISOString().slice(0,10)
    if(!/^\d{4}-\d\d-\d\d$/.test(date)||!Number.isFinite(Date.parse(date))||new Date(date).toISOString().slice(0,10)!==date)return invalid()
    const start=Date.parse(date)/1000-28800
    const metrics=await one("SELECT count(case when created>=?2 and created<?3 then 1 end) orders,count(case when status='paid' and paid_at>=?2 and paid_at<?3 then 1 end) paid,coalesce(sum(case when status='paid' and paid_at>=?2 and paid_at<?3 then amount end),0) revenue FROM shop_orders WHERE shop_id=?1",start,start+86400)
    const more=await one("SELECT (SELECT count(distinct sender_id) FROM channel_messages WHERE shop=?1 AND created>=?2 AND created<?3) chats_count,(SELECT count(*) FROM cargo_packages WHERE page_id=?1 AND unixepoch(arrived_at)>=?2 AND unixepoch(arrived_at)<?3) cargo_arrived",start,start+86400)
    const text=date+' · Захиалга '+metrics.orders+' · Төлөгдсөн '+metrics.paid+' · Орлого '+metrics.revenue+'₮'
    if(get)return json({metrics:{...metrics,...more,date,leads_count:metrics.orders,paid_amount:metrics.revenue},report_text:text})
    const dest=JSON.parse(env.SHOP_REPORT_DESTINATIONS||'{}')[id]
    if(!dest||!/^\d{5,20}:[\w-]{24,128}$/.test(dest.token)||!/^[-]?\d{1,20}$/.test(dest.chat_id))return disabled()
    const existing=await one('SELECT chat_id FROM executive_settings WHERE shop=?')
    if(existing?.chat_id!==String(dest.chat_id))return json({detail:'Хүлээн авагч баталгаажаагүй.'},403)
    const claim=await sql("INSERT OR IGNORE INTO daily_dispatch(shop,day,state) VALUES(?,?,'sending')",id,date).run()
    if(!claim.meta.changes)return json({detail:'Илгээх оролдлого бүртгэгдсэн.'},409)
    let sent=false
    try{
      const r=await fetch('https://api.telegram.org/bot'+dest.token+'/sendMessage',{
        method:'POST',redirect:'manual',signal:AbortSignal.timeout(6000),headers:{'content-type':'application/json'},
        body:JSON.stringify({chat_id:dest.chat_id,text})})
      const out=await r.json()
      sent=r.ok&&out.ok===true&&String(out.result?.chat?.id)===String(dest.chat_id)
    }catch{}
    await sql('UPDATE daily_dispatch SET state=? WHERE shop=? AND day=?',sent?'sent':'review',id,date).run()
    return json({success:sent,sent,detail:sent?'Илгээгдсэн':'Илгээлтийг шалгана уу.'},sent?200:502)
  }
  if(path==='/api/executive/settings'&&(get||post)){
    const s=await one('SELECT * FROM executive_settings WHERE shop=?')
    if(post){
      if(b.telegram_bot_token||b.daily_report_enabled)return disabled()
      const time=b.daily_report_time??s?.report_time??'08:30',chat=b.telegram_manager_chat_id??s?.chat_id??''
      if(typeof time!=='string'||!/^([01]\d|2[0-3]):[0-5]\d$/.test(time)||typeof chat!=='string'||!/^(-?\d{1,20})?$/.test(chat))return invalid()
      await sql('INSERT INTO executive_settings VALUES(?,?,?) ON CONFLICT(shop) DO UPDATE SET report_time=excluded.report_time,chat_id=excluded.chat_id',id,time,chat).run()
      return json({success:true,daily_report_enabled:false})
    }
    return json({telegram_bot_token_masked:'',has_bot_token:false,daily_report_enabled:false,daily_report_time:s?.report_time??'08:30',telegram_manager_chat_id:s?.chat_id??''})
  }
  if(post&&path==='/api/retention/broadcast'){
    if(b.draft_only!==true)return disabled()
    const {title,message,target_segment='all',channel='all'}=b
    if(!text(title,120)||!text(message,2000)||!text(target_segment,60)||!text(channel,40))return invalid()
    await sql('INSERT INTO campaign_drafts(shop,title,message,target_segment,channel) VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING',id,title,message,target_segment,channel).run()
    return json({status:'draft',sent:0})
  }
  if(get&&path==='/api/retention/campaigns'){
    const limit=Number(p.get('limit')??20)
    return within(limit,200)?json(await rows("SELECT *, 'draft' status FROM campaign_drafts WHERE shop=? ORDER BY id DESC LIMIT ?",limit)):invalid()
  }
  if(get&&path==='/api/retention/summary'){
    const audience=await one('SELECT count(distinct sender_id) total_audience FROM channel_messages WHERE shop=?')
    return json({...audience,...await one('SELECT count(*) total_campaigns FROM campaign_drafts WHERE shop=?'),total_broadcast_sent:0,total_followups_sent:0,delivery_enabled:false})
  }
  if(post&&path==='/api/retention/trigger-checks'){
    const stats=await rows("SELECT r.rule_type,count(c.thread) eligible FROM retention_rules r LEFT JOIN conversations c ON c.shop=r.shop AND c.takeover=0 AND c.updated<=unixepoch()-r.delay_hours*3600 WHERE r.shop=? AND r.is_active=1 GROUP BY r.rule_type")
    return json({page_id:id,stats,dry_run:true,sent:0})
  }
  if(post&&path==='/api/copilot/build-automation'){
    if(b.auto_publish)return disabled()
    if(!text(b.prompt,1500)||b.prompt.trim().length<3)return invalid()
    return json({status:'preview',page_id:id,draft:{name:b.prompt.slice(0,60),public_reply_text:'Сайн байна уу! Дэлгэрэнгүй мэдээллийг чатаар авна уу.',dm_message_text:'Ямар бараа сонирхож байна вэ?',is_active:false},source:'template'})
  }
  if(post&&path==='/api/copilot/bootstrap-master-bot'){
    if(!text(b.business_brief,12000))return invalid()
    return json({status:'preview',page_id:id,draft:parsePost(b.business_brief)})
  }
  if(post&&path==='/api/copilot/draft-reply'){
    if(!text(b.sender_id,200))return invalid()
    const history=await rows('SELECT message FROM channel_messages WHERE shop=? AND sender_id=? ORDER BY created DESC,event_id DESC LIMIT 2',b.sender_id)
    if(!history.length)return json({detail:'Яриа олдсонгүй.'},404)
    const quote=quoteChat(JSON.parse(shop.catalog),history[0].message,history[1]?.message)
    return json({page_id:id,sender_id:b.sender_id,draft_reply:quote?.reply??'Сайн байна уу! Асуултаа тодруулж өгнө үү.',source:'smart_fallback'})
  }
  if(get&&path==='/api/copilot/triage-inbox'){
    const triage=await rows("WITH ranked AS (SELECT *,row_number() OVER(PARTITION BY sender_id ORDER BY created DESC,event_id DESC) seq FROM channel_messages WHERE shop=?) SELECT m.sender_id,m.provider channel,m.message last_message,coalesce(c.takeover,0) is_human_takeover,coalesce(c.takeover,0)*50 priority_score,m.created FROM ranked m LEFT JOIN conversations c ON c.shop=m.shop AND c.thread=m.sender_id WHERE seq=1 ORDER BY priority_score DESC,m.created DESC LIMIT 200")
    return json({page_id:id,total_sessions:triage.length,urgent_count:triage.filter(x=>x.priority_score).length,top_priority:triage.slice(0,5),all_sessions_triage:Object.fromEntries(triage.map(x=>[x.sender_id,x])),limit:200})
  }
  if(get&&path==='/api/copilot/insights'){
    const messages=await rows('SELECT message FROM channel_messages WHERE shop=? ORDER BY created DESC LIMIT 200')
    const topics=new Map()
    for(const {message} of messages){
      const topic=/үнэ|une|хэд/iu.test(message)?'Үнэ':/хүргэлт|hurgelt/iu.test(message)?'Хүргэлт':/захиал/iu.test(message)?'Захиалга':'Бусад'
      topics.set(topic,(topics.get(topic)||0)+1)
    }
    return json({page_id:id,total_questions_analyzed:messages.length,topic_clusters:[...topics].map(([topic,count])=>({topic,count})),source:'keyword',limit:200})
  }
  return null
}