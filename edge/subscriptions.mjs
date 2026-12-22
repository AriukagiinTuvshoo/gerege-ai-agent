const base='/api/signup/billing',prices={plus:59000,pro:149000,ultra:349000},limits={free:100,plus:1500,pro:6000,ultra:15000}
const json=(body,status=200)=>Response.json(body,{status,headers:{'Cache-Control':'no-store'}})
const fail=(code=409)=>json({detail:'Төлөв болон тохиргоогоо шалгана уу.'},code)
const now=()=>Math.floor(Date.now()/1000)
const enabled=e=>e.BILLING_ENABLED==='1'&&['USERNAME','PASSWORD','INVOICE_CODE'].every(k=>!!e['BILLING_QPAY_'+k]?.trim())
const last=(db,id)=>db.prepare("SELECT * FROM plan_invoices WHERE shop=? AND state='paid' ORDER BY ends DESC LIMIT 1").bind(id).first()
const pending=(db,id)=>db.prepare("SELECT * FROM plan_invoices WHERE shop=? AND state!='paid'").bind(id).first()
async function meter(db,id){
 const active=await db.prepare("SELECT plan,starts FROM plan_invoices WHERE shop=? AND starts<=? AND ends>?").bind(id,now(),now()).first()
 const plan=active?.plan||'free',limit=limits[plan],start=active?.starts??Math.floor(new Date().setUTCDate(1)/86400000)*86400
 const {used}=await db.prepare("SELECT (SELECT COUNT(*) FROM fb_replies WHERE shop_id=? AND status='sent' AND created>=?)+(SELECT COUNT(*) FROM bridge_events WHERE shop=? AND provider='telegram' AND reply IS NOT NULL AND created>=?) used").bind(id,start,id,start).first()
 return {plan,limit,used,warning:[100,95,80].find(n=>used*100>=limit*n)||0}
}
async function overview(e,s){
 const clean=row=>{if(!row)return null;const {provider_invoice,payment_id,shop,...data}=row;return {...data,links:[]}}
 return json({company:s.name,enabled:enabled(e),scheduler:!!e.CRON_SECRET,prices,limits,now:now(),
  last:clean(await last(e.DB,s.id)),pending:clean(await pending(e.DB,s.id)),usage:await meter(e.DB,s.id)})
}
async function qpay(e,path,body){
 const request=async (route,authorization,payload)=>{
  const res=await fetch('https://merchant.qpay.mn/v2/'+route,{method:'POST',headers:{authorization,'Content-Type':'application/json'},
    body:payload?JSON.stringify(payload):undefined,redirect:'manual',signal:AbortSignal.timeout(7000)})
  if(!res.ok)throw Error('Provider unavailable')
  return res.json()
 }
 const token=await request('auth/token','Basic '+btoa(e.BILLING_QPAY_USERNAME+':'+e.BILLING_QPAY_PASSWORD))
 if(!token.access_token)throw Error('Token unavailable')
 return request(path,'Bearer '+token.access_token,body)
}
async function issue(e,id,plan,auto=false){
 if(!enabled(e)||typeof plan!=='string'||!Object.hasOwn(prices,plan))return false
 const l=await last(e.DB,id)
 if(l?.ends>now()+259200||(auto&&(!l?.auto_invoice||l.refund_requested||l.plan!==plan)))return false
 const ref=crypto.randomUUID().replaceAll('-','')
 const lock=await e.DB.prepare(`INSERT OR IGNORE INTO plan_invoices(reference,shop,plan,amount,state,created,auto_invoice)
 SELECT ?,?,?,?,'creating',?,? WHERE NOT EXISTS(SELECT 1 FROM plan_invoices WHERE shop=? AND ends>?)
 AND (?=0 OR EXISTS(SELECT 1 FROM plan_invoices WHERE reference=? AND auto_invoice=1 AND refund_requested IS NULL))`)
 .bind(ref,id,plan,prices[plan],now(),+auto,id,now()+259200,+auto,l?.reference??null).run()
 if(!lock.meta.changes)return false
 try{
  const r=await qpay(e,'invoice',{invoice_code:e.BILLING_QPAY_INVOICE_CODE,sender_invoice_no:ref,invoice_receiver_code:'terminal',
   invoice_description:'Gerege AI '+plan+' 30 days',amount:prices[plan],callback_url:e.APP_ORIGIN+base+'/callback?ref='+ref})
  if(typeof r.invoice_id!=='string'||!r.invoice_id.trim())throw Error('Incomplete invoice')
  const image=typeof r.qr_image==='string'?r.qr_image.replace(/^data:image\/png;base64,/,''):''
  const qr=/^iVBORw0KGgo[A-Za-z0-9+/=]+$/.test(image)&&image.length<=180000?'data:image/png;base64,'+image:null
  await e.DB.prepare("UPDATE plan_invoices SET state='pending',provider_invoice=?,qr=? WHERE reference=?").bind(r.invoice_id,qr,ref).run()
  return true
 }catch{
  await e.DB.prepare("UPDATE plan_invoices SET state='review' WHERE reference=? AND state='creating'").bind(ref).run()
  return false
 }
}
const exact=(n,m)=>n===m||(typeof n==='string'&&/^\d+(\.0+)?$/.test(n)&&Number(n)===m)
async function verify(e,row){
 if(!row)return false
 if(row.state==='paid')return true
 if(row.state!=='pending'||!enabled(e))return false
 const data=await qpay(e,'payment/check',{object_type:'INVOICE',object_id:row.provider_invoice,offset:{page_number:1,page_limit:10}})
 const paid=data.rows?.filter(p=>p.payment_status==='PAID')||[], p=paid[0]
 if(paid.length!==1||!exact(p.payment_amount,row.amount)||p.payment_currency!=='MNT'||
    (data.paid_amount!=null&&!exact(data.paid_amount,row.amount))||
    (p.object_type!=null&&p.object_type!=='INVOICE')||
    [p.object_id,p.invoice_id].some(v=>v!=null&&v!==row.provider_invoice)||
    !(typeof p.payment_id==='string'||Number.isSafeInteger(p.payment_id))||
    !/^(?!MOCK_|SIMULATED_)[a-z0-9_-]{1,128}$/i.test(String(p.payment_id)))return false
 const start=Math.max(now(),(await last(e.DB,row.shop))?.ends||0)
 const updated=await e.DB.prepare("UPDATE OR IGNORE plan_invoices SET payment_id=?,starts=?,ends=?,qr=NULL,state='paid' WHERE reference=? AND state='pending'").bind(String(p.payment_id),start,start+2592000,row.reference).run()
 return !!updated.meta.changes
}
async function receipt(req,s){
 if(!req.headers.get('content-type')?.startsWith('multipart/form-data')||!(Number(req.headers.get('content-length'))>0&&Number(req.headers.get('content-length'))<=1500000))return fail(413)
 const form=await req.formData().catch(()=>null),file=form?.get('file')
 if(form?.has('page_id')&&form.get('page_id')!==s.id)return fail(403)
 if(!file?.size||!['image/jpeg','image/png'].includes(file.type))return fail(422)
 const bytes=new Uint8Array(await file.slice(0,8).arrayBuffer())
 const sig=file.type==='image/jpeg'?[255,216,255]:[137,80,78,71,13,10,26,10]
 if(!sig.every((n,i)=>n===bytes[i]))return fail(422)
 return json({verified:false,paid:false,stored:false,payment_review_required:true,reply:'Зураг төлбөрийг батлахгүй. Оператор гүйлгээг шалгах шаардлагатай.'})
}
export async function subscriptions(req,e,s,b={}){
 const {pathname:path,searchParams:q}=new URL(req.url),get=req.method==='GET', db=e.DB
 try{
  if(path===base+'/callback'){
   if(!['GET','POST'].includes(req.method))return fail(405)
   const ref=q.get('ref')||''
   if(!/^[a-f0-9]{32}$/.test(ref))return fail(400)
   const success=await verify(e,await db.prepare('SELECT * FROM plan_invoices WHERE reference=?').bind(ref).first())
   return new Response(success?'SUCCESS':'NOT_CONFIRMED',{status:success?200:503,headers:{'Cache-Control':'no-store'}})
  }
  if(path===base+'/renew'){
   if(!get||!e.CRON_SECRET||req.headers.get('authorization')!=='Bearer '+e.CRON_SECRET)return fail(403)
   if(!enabled(e))return json({issued:0})
   const due=await db.prepare(`SELECT shop,plan FROM plan_invoices p WHERE auto_invoice=1 AND state='paid'
     AND ends BETWEEN ? AND ? AND refund_requested IS NULL AND NOT EXISTS
     (SELECT 1 FROM plan_invoices WHERE shop=p.shop AND (state!='paid' OR ends>p.ends)) ORDER BY ends LIMIT 4`)
    .bind(now()-259200,now()+259200).all()
   let issued=0
   for(const row of due.results)if(await issue(e,row.shop,row.plan,true))issued++
   return json({issued,due:due.results.length})
  }
  if(path.startsWith('/pay/')){
   const key=path.slice(5)
   if(!get||!/^[a-f0-9-]{36}$/.test(key))return fail(404)
   const invoice=await db.prepare("SELECT amount,status,qr_text FROM shop_orders WHERE id=? AND status IN ('invoiced','paid')").bind(key).first()
   if(!invoice)return fail(404)
   const code=(invoice.qr_text||'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')
   return new Response('<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width"><h1>Гэрэгэ · '+invoice.amount+'₮</h1><p>'+(invoice.status==='paid'?'Төлөгдсөн':'QPay QR өгөгдөл')+'</p><textarea readonly>'+code+'</textarea>',{headers:{'Content-Type':'text/html;charset=utf-8','Content-Security-Policy':"default-src 'none'; frame-ancestors 'none'",'Cache-Control':'no-store','Referrer-Policy':'no-referrer'}})
  }
  if(path.endsWith('/simulate-pay'))return fail(403)
  if(!s?.id)return null
  if([q.get('page_id'),b?.page_id,b?.id].some(v=>v!=null&&v!==s.id))return fail(403)
  if(path==='/api/upload-receipt')return req.method==='POST'?await receipt(req,s):fail(405)
  if(path==='/api/fintech/settings'||path==='/api/fintech/funnel'){
   const m=JSON.parse(e.QPAY_MERCHANTS||'{}')[s.id]
   const configured=!!(m?.username&&m.password&&m.invoice_code&&e.QPAY_ENABLED==='true')
   if(path.endsWith('/settings'))return get?json({configured,managed_by:'worker_secrets'}):json({success:false,detail:'Merchant тохиргоог Worker secrets-д хадгална.'},403)
   const days=Number(q.get('days')??7)
   if(!get||![7,30,90].includes(days))return fail(400)
   const since=now()-86400*days
   const data=await db.prepare(`SELECT COUNT(*) leads,COUNT(invoice_id) invoiced,COUNT(CASE WHEN status='paid' THEN 1 END) paid,
    COALESCE(SUM(CASE WHEN status='paid' THEN amount END),0) revenue,0 refunded,
    COUNT(CASE WHEN status='invoiced' THEN 1 END) pending,
    (SELECT COUNT(DISTINCT sender_id) FROM channel_messages WHERE shop=? AND created>=?) chats
    FROM shop_orders WHERE shop_id=? AND created>=?`).bind(s.id,since,s.id,since).first()
   return json({...data,meter:await meter(db,s.id),configured})
  }
  if(!path.startsWith(base))return null
  if(get&&path===base)return await overview(e,s)
  if(req.method!=='POST')return fail(405)
  if(path===base+'/issue'){
   if(!await issue(e,s.id,b.plan))return fail()
  }else if(path===base+'/check'){
   await verify(e,await pending(db,s.id))
  }else if(path===base+'/automatic'){
   const l=await last(db,s.id)
   if(typeof b.enabled!=='boolean'||!l||(b.enabled&&(!e.CRON_SECRET||!enabled(e)||l.refund_requested||l.ends<=now())))return fail()
   await db.prepare("UPDATE plan_invoices SET auto_invoice=? WHERE shop=? AND (reference=? OR state!='paid') AND refund_requested IS NULL").bind(+b.enabled,s.id,l.reference).run()
  }else if(path===base+'/refund-request'){
   const ref=q.get('ref')||''
   const change=await db.prepare(`UPDATE plan_invoices SET auto_invoice=0,refund_requested=CASE WHEN reference=? THEN COALESCE(refund_requested,?) ELSE refund_requested END
    WHERE shop=? AND (reference=? OR state!='paid') AND EXISTS(SELECT 1 FROM plan_invoices WHERE shop=? AND state='paid' AND reference=?)`).bind(ref,now(),s.id,ref,s.id,ref).run()
   if(!change.meta.changes)return fail(404)
  }else return null
  return await overview(e,s)
 }catch{return fail(503)}
}