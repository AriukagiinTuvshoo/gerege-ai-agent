const root='/api/appointments'
const statuses=new Set(['CONFIRMED','COMPLETED','CANCELLED'])
const json=(data,status=200)=>Response.json(data,{status,headers:{'Cache-Control':'private, no-store'}})
const fail=(status,message)=>json({success:false,written:false,message,detail:message},status)
const busy=()=>fail(409,'Энэ цагт өөр захиалга байна.')
function validDate(s){
  if(typeof s!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(s))return false
  const date=new Date(s+'T00:00:00Z')
  return Number.isFinite(+date)&&date.toISOString().slice(0,10)===s
}
const clean=(s,max)=>typeof s==='string' && s.length<=max && !s.includes('\0')?s.trim():null

export async function appointments(req,env,shop,b={}){
  const {pathname:path,searchParams:p}=new URL(req.url)
  const edit=path.match(/^\/api\/appointments\/([1-9]\d*)\/status$/)
  const summary=path===root+'/summary'
  if(!edit&&!summary&&path!==root)return null
  if(!shop?.id||[p.get('page_id'),b?.page_id,b?.id].some(v=>v!=null&&v!==shop.id))return fail(403,'Эрхгүй.')
  const db=env.DB
  if(req.method==='GET'&&!edit){
    // Preserve the dashboard contract. total_upcoming counts all still-confirmed slots.
    if(summary)return json(await db.prepare(`SELECT COUNT(*) AS total_all,
      COUNT(CASE WHEN status='CONFIRMED' AND appointment_date=date('now','+8 hours') THEN 1 END) AS today_confirmed,
      COUNT(CASE WHEN status='CONFIRMED' THEN 1 END) AS total_upcoming,
      COUNT(CASE WHEN status='COMPLETED' THEN 1 END) AS total_completed
      FROM appointments WHERE page_id=?`).bind(shop.id).first())
    const date=p.get('date_str')||'',status=p.get('status')||'',limit=Number(p.get('limit')??50)
    if((date&&!validDate(date))||(status&&!statuses.has(status))||!Number.isInteger(limit)||limit<1||limit>500)
      return fail(422,'Шүүлтийн утгаа шалгана уу.')
    const {results}=await db.prepare(`SELECT * FROM appointments WHERE page_id=?
       AND (?='' OR appointment_date=?) AND (?='' OR status=?)
       ORDER BY appointment_date, appointment_time, id LIMIT ?`)
      .bind(shop.id,date,date,status,status,limit).all()
    return json({count:results.length,data:results})
  }
  if(req.method!=='POST'||summary)return fail(405,'Арга тохирохгүй байна.')
  if(edit){
    const id=Number(edit[1]),status=clean(b?.status,16)
    if(!Number.isSafeInteger(id)||!statuses.has(status))return fail(400,'Захиалгын төлөв буруу байна.')
    // The partial unique index also guards against concurrent re-confirmations.
    const change=await db.prepare('UPDATE OR IGNORE appointments SET status=? WHERE page_id=? AND id=?')
      .bind(status,shop.id,id).run()
    if(change.meta.changes)return json({success:true,written:true,status})
    const exists=await db.prepare('SELECT 1 FROM appointments WHERE page_id=? AND id=?').bind(shop.id,id).first()
    return exists?busy():fail(404,'Цаг захиалга олдсонгүй.')
  }
  const name=clean(b?.customer_name,120),phone=clean(b?.customer_phone,32)
  const service=clean(b?.service_name??'',160),notes=clean(b?.notes??'',1500)
  const date=b?.appointment_date,time=clean(b?.appointment_time,5)
  if(!name||!phone||service===null||notes===null||!validDate(date)||!/^([01]\d|2[0-3]):[0-5]\d$/.test(time))
    return fail(400,'Нэр, утас, огноо, цаг болон тэмдэглэлээ шалгана уу.')
  const row=await db.prepare(`INSERT INTO appointments(page_id,customer_name,customer_phone,service_name,appointment_date,appointment_time,notes)
    VALUES(?,?,?,?,?,?,?) ON CONFLICT DO NOTHING RETURNING *`)
    .bind(shop.id,name,phone,service||'Үйлчилгээ',date,time,notes).first()
  return row?json({success:true,appointment:row}):busy()
}
