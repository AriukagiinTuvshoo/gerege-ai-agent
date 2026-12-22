const headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'}
const ok=(data,status=200)=>Response.json(data,{headers,status})
const fail=(status,detail)=>ok({detail},status)
const invalid=()=>fail(422,'Утгаа шалгана уу.')
const absent=()=>fail(404,'Олдсонгүй.')
const stages=new Set(['шинэ','new','contacted','холбогдсон','closed','хаагдсан','in_progress','pending','cancelled','цуцлагдсан'])
const columns=['id','service','qty','amount','status','payment_status','notes','created_at']
function escapeCell(value){
  let str=String(value??'')
  // Quote every field and neutralize spreadsheet formulas even after invisible separators.
  if(/^[\s\p{Cf}]*[=+@\-＝＋＠－]|^[\t\r\n]/u.test(str))str="'"+str
  return '"'+str.replaceAll('"','""')+'"'
}
function csv(rows,total,offset){
  const lines=[columns.join(','),...rows.map(row=>columns.map(key=>escapeCell(row[key])).join(','))]
  return new Response('\uFEFF'+lines.join('\r\n')+'\r\n',{headers:{
    ...headers,'Content-Type':'text/csv; charset=utf-8','Content-Disposition':'attachment; filename="leads.csv"',
    'X-Total-Count':String(total),'X-Next-Offset':offset+rows.length<total?String(offset+rows.length):''
  }})
}
async function leads(db,id,params,exporting){
  const limit=Number(params.get('limit')??500), offset=Number(params.get('offset')??0)
  const status=params.get('status')||'', search=(params.get('search')||'').trim()
  if(!Number.isSafeInteger(offset)||offset<0||!Number.isInteger(limit)||limit<1||limit>2000||search.length>100||status.length>40)return invalid()
  const from=`FROM shop_orders o LEFT JOIN lead_details l ON o.id=l.order_id
    WHERE o.shop_id=? AND (?='' OR COALESCE(l.stage,'шинэ')=?)
    AND (?='' OR instr(lower(o.name),lower(?))>0 OR instr(lower(COALESCE(l.notes,'')),lower(?))>0)`
  const args=[id,status,status,search,search,search]
  const [count,rows]=await db.batch([
    db.prepare('SELECT COUNT(*) AS total '+from).bind(...args),
    db.prepare(`SELECT o.id,o.shop_id AS page_id,o.name AS service,o.qty,o.amount,
      COALESCE(l.stage,'шинэ') AS status,o.status AS payment_status,COALESCE(l.notes,'') AS notes,
      datetime(o.created,'unixepoch') AS created_at ${from} ORDER BY o.created DESC,o.id DESC LIMIT ? OFFSET ?`)
      .bind(...args,limit,offset)
  ])
  const total=count.results[0].total
  return exporting?csv(rows.results,total,offset):ok({total,limit,offset,data:rows.results})
}
export async function reports(req,env,shop,b={}){
  const {pathname:path,searchParams:p}=new URL(req.url)
  const change=path.match(/^\/api\/leads\/([^/]+)\/status$/)
  const invoice=path.match(/^\/api\/fintech\/invoices\/([^/]+)\/status$/)
  if(!change&&!invoice&&!['/api/fintech/invoices','/api/leads','/api/export/csv','/api/analytics/orders'].includes(path))return null
  if(!shop?.id||[p.get('page_id'),b?.id,b?.page_id].some(id=>id!=null&&id!==shop.id))return fail(403,'Эрхгүй.')
  if(req.method!==(change?'POST':'GET'))return fail(405,'Арга тохирохгүй байна.')
  const db=env.DB
  if(change){
    const stage=typeof b?.status==='string'?b.status.trim().toLowerCase():''
    if(!stages.has(stage)||(b.notes!=null&&(typeof b.notes!=='string'||b.notes.length>1500)))return invalid()
    const result=await db.prepare(`INSERT INTO lead_details(order_id,stage,notes)
      SELECT id,?,COALESCE(?,'') FROM shop_orders WHERE shop_id=? AND id=?
      ON CONFLICT(order_id) DO UPDATE SET stage=excluded.stage,notes=COALESCE(?,lead_details.notes)`)
      .bind(stage,b.notes??null,shop.id,change[1],b.notes??null).run()
    return result.meta.changes?ok({status:'updated',updated:true,lead_id:change[1],lead_status:stage}):absent()
  }
  if(path==='/api/leads'||path==='/api/export/csv')return leads(db,shop.id,p,path==='/api/export/csv')
  if(path==='/api/analytics/orders'){
    return ok(await db.prepare(`SELECT COUNT(*) AS orders,COUNT(CASE WHEN status='paid' THEN 1 END) AS paid_orders,
      COUNT(CASE WHEN status='cancelled' THEN 1 END) AS cancelled_orders,
      COUNT(CASE WHEN status NOT IN ('paid','cancelled') THEN 1 END) AS outstanding_orders,
      CAST(COALESCE(SUM(CASE WHEN status='paid' THEN amount ELSE 0 END),0) AS TEXT) AS paid_mnt
      FROM shop_orders WHERE shop_id=?`).bind(shop.id).first())
  }
  const fields=`SELECT invoice_id, id AS order_id,shop_id AS page_id,name AS service,amount,'MNT' AS currency,
    CASE WHEN status='paid' THEN 'PAID' ELSE 'PENDING' END AS status,
    datetime(created,'unixepoch') AS created_at,datetime(paid_at,'unixepoch') AS paid_at
    FROM shop_orders WHERE shop_id=? AND invoice_id IS NOT NULL`
  if(invoice){
    const row=await db.prepare(fields+' AND invoice_id=?').bind(shop.id,invoice[1]).first()
    return row?ok(row):absent()
  }
  const limit=Number(p.get('limit')??50),status=(p.get('status')||'').toUpperCase()
  if(!Number.isInteger(limit)||limit<1||limit>500||!['','PENDING','PAID'].includes(status))return invalid()
  const rows=await db.prepare(fields+" AND (?='' OR status=?) ORDER BY created DESC,id DESC LIMIT ?")
    .bind(shop.id,status,status==='PAID'?'paid':'invoiced',limit).all()
  return ok(rows.results)
}
