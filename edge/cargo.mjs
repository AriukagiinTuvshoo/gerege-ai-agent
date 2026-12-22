// Owner-only handler. No external notifications or payment side effects.
const json=(body,status=200)=>Response.json(body,{status,headers:{'cache-control':'no-store'}})
const fail=(status,detail)=>json({success:false,detail},status)
const tracking=s=>typeof s==='string'&&/^[a-zA-Z0-9_-]{1,80}$/.test(s.trim())?s.trim().toUpperCase():null
const validText=(v,n)=>v==null||typeof v==='string'&&v.length<=n&&!/[\u0000-\u001f]/.test(v)
function parse(row,shop){
  if(!row||row.page_id!=null&&row.page_id!==shop||row.shop_id!=null&&row.shop_id!==shop)return null
  const code=tracking(row.tracking_code),weight=row.weight_kg,price=row.price_amount
  if(!code||!validText(row.customer_name,120)||!validText(row.phone,32)||!validText(row.location,150)||
    weight!=null&&(!Number.isFinite(weight)||weight<0||weight>1000000)||
    price!=null&&(!Number.isSafeInteger(price)||price<0||price>1000000000))return null
  return {code,name:row.customer_name?.trim()||'',phone:row.phone?.trim()||'',
    location:row.location?.trim()||'',weight:weight??null,price:price??null}
}

export async function cargo(req,env,shop,b={}){
  const {pathname:path,searchParams:q}=new URL(req.url)
  if(!path.startsWith('/api/cargo/'))return null
  const pid=shop?.id
  if(!pid||[q.get('page_id'),b?.page_id,b?.shop_id].some(id=>id!=null&&id!==pid))return fail(403,'Эрхгүй.')
  const sql=(stmt,...args)=>env.DB.prepare(stmt).bind(...args)
  const find=code=>sql('SELECT * FROM cargo_packages WHERE page_id=? AND tracking_code=?',pid,code).first()
  if(req.method==='GET'&&path==='/api/cargo/summary'){
    return json(await sql("SELECT COUNT(*) total_packages, COUNT(CASE WHEN status='ARRIVED_UB' THEN 1 END) arrived_packages, COUNT(CASE WHEN status='DELIVERED' THEN 1 END) delivered_packages, COUNT(CASE WHEN status='ARRIVED_UB' AND price_amount>0 THEN 1 END) pending_payment_count, COALESCE(SUM(CASE WHEN status='ARRIVED_UB' THEN price_amount END),0) pending_payment_amount FROM cargo_packages WHERE page_id=?",pid).first())
  }
  if(req.method==='GET'&&path==='/api/cargo/packages'){
    const status=q.get('status')||null,limit=Number(q.get('limit')??50)
    if(!Number.isInteger(limit)||limit<1||limit>500)return fail(422,'Хязгаар 1–500 байна.')
    const rows=await sql('SELECT * FROM cargo_packages WHERE page_id=? AND (? IS NULL OR status=?) ORDER BY id DESC LIMIT ?',pid,status,status,limit).all()
    return json(rows.results)
  }
  if(req.method!=='POST')return fail(405,'Үйлдэл дэмжигдээгүй.')
  if(path==='/api/cargo/import-manifest'){
    if(!Array.isArray(b?.rows)||!b.rows.length||b.rows.length>100)return fail(422,'JSON хэлбэрээр 1–100 мөр оруулна уу.')
    const rows=b.rows.map(r=>parse(r,pid))
    if(rows.includes(null)||new Set(rows.map(r=>r.code)).size!==rows.length)return fail(422,'Мөрийн утга эсвэл давхардсан кодыг шалгана уу.')
    // One atomic write, including on Free plan. A repeated upload cannot undo a scan.
    const result=await sql("INSERT INTO cargo_packages(page_id,tracking_code,customer_name,phone,location,weight_kg,price_amount,status) SELECT ?,json_extract(value,'$.code'),json_extract(value,'$.name'),json_extract(value,'$.phone'),json_extract(value,'$.location'),coalesce(json_extract(value,'$.weight'),0),coalesce(json_extract(value,'$.price'),0),'IN_TRANSIT' FROM json_each(?) WHERE 1 ON CONFLICT(page_id,tracking_code) DO NOTHING",pid,JSON.stringify(rows)).run()
    return json({success:true,inserted_count:result.meta.changes,skipped:rows.length-result.meta.changes})
  }
  if(path==='/api/cargo/scan'){
    const row=parse(b,pid)
    if(!row)return fail(422,'Баркод, жин, үнийг шалгана уу.')
    const {code,location,weight,price}=row
    const result=await sql("INSERT INTO cargo_packages(page_id,tracking_code,customer_name,phone,location,weight_kg,price_amount,status,arrived_at) VALUES(?,?,?,?,?,coalesce(?,0),coalesce(?,0),'ARRIVED_UB',CURRENT_TIMESTAMP) ON CONFLICT(page_id,tracking_code) DO UPDATE SET status='ARRIVED_UB',location=excluded.location,weight_kg=coalesce(?,weight_kg),price_amount=coalesce(?,price_amount),arrived_at=CURRENT_TIMESTAMP WHERE status='IN_TRANSIT' AND (price_amount=0 OR ? IS NULL OR price_amount=?)",pid,code,row.name,row.phone,location||'УБ Төв Агуулах',weight,price,weight,price,price,price).run()
    const data=await find(code)
    if(!data||data.status!=='ARRIVED_UB'||price!=null&&data.price_amount!==price||weight!=null&&data.weight_kg!==weight)return fail(409,'Төлөв, жин эсвэл үнэ зөрсөн байна.')
    return json({success:true,package:data,duplicate:!result.meta.changes,invoice_id:null,pay_url:'',notified:false})
  }
  const code=tracking(path.match(/^\/api\/cargo\/([^/]+)\/deliver$/)?.[1])
  if(!code)return fail(404,'Олдсонгүй.')
  const result=await sql("UPDATE cargo_packages SET status='DELIVERED',delivered_at=CURRENT_TIMESTAMP WHERE page_id=? AND tracking_code=? AND (status='PAID' OR (status='ARRIVED_UB' AND price_amount=0))",pid,code).run()
  const data=await find(code)
  if(!data)return fail(404,'Ачаа олдсонгүй.')
  if(data.status!=='DELIVERED')return fail(409,'Ирсэн төлөв болон төлбөрийг баталгаажуулна уу.')
  return json({success:true,package:data,duplicate:!result.meta.changes})
}
