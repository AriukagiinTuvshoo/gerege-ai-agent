// Each callback is only a signal to recheck the stored invoice with QPay.
const callback = '/api/fintech/qpay/callback'
const response = (data,status=200) => Response.json(data,{status,headers:{'Cache-Control':'no-store'}})
const fail = (code,detail) => response({detail},code)
const conflict = () => fail(409,'Төлөв өөрчлөгдсөн байна. Дахин шалгана уу.')
const text = s => typeof s==='string' && !!s.trim()
const visible = ({id,name,qty,amount,status,created,qr_text}) =>
  ({id,name,qty,amount,status,created,qr_text:status==='invoiced'?qr_text:null})
const result = row => response({order:visible(row)})
const get = (db,shop,id) => db.prepare('SELECT * FROM shop_orders WHERE shop_id=? AND id=?').bind(shop,id).first()

async function create(db,shop,b){
  if(!Number.isInteger(b.qty)||b.qty<1||b.qty>10000||!text(b.name)||b.name.length>100||
     !text(b.idempotency_key)||!/^[\w-]{8,100}$/.test(b.idempotency_key))return fail(422,'Захиалгаа шалгана уу.')
  const find = ()=>db.prepare('SELECT * FROM shop_orders WHERE shop_id=? AND request_key=?')
    .bind(shop.id,b.idempotency_key).first()
  const replay = row => row && row.name===b.name && row.qty===b.qty && row.revision===b.revision ? result(row) : conflict()
  const previous=await find()
  if(previous)return replay(previous)
  if(b.revision!==shop.revision)return conflict()
  const item=JSON.parse(shop.catalog).find(i=>i.name===b.name)
  if(!item||item.requires_confirmation)return fail(422,'Барааны нөхцөлөө баталгаажуулна уу.')
  const fee=item.free&&b.qty>=item.free?0:item.fee
  const unit=item.bulk&&b.qty>=item.bulk?item.discount:item.price
  const amount=unit*b.qty+fee
  if(!Number.isSafeInteger(fee)||fee<0||!Number.isSafeInteger(unit)||unit<=0||!Number.isSafeInteger(amount))
    return fail(422,'Үнэ эсвэл хүргэлтийн нөхцөл тодорхойгүй.')
  // An edit racing order submission cannot bind an old quote to a newer catalog.
  await db.prepare(`INSERT INTO shop_orders(id,shop_id,request_key,revision,name,qty,amount)
    SELECT ?,id,?,revision,?,?,? FROM shops WHERE id=? AND owner=? AND revision=?
    ON CONFLICT(shop_id,request_key) DO NOTHING`)
    .bind(crypto.randomUUID(),b.idempotency_key,item.name,b.qty,amount,shop.id,shop.owner,b.revision).run()
  return replay(await find())
}

function merchant(env,shopId){
  if(env.QPAY_ENABLED!=='true'||!env.QPAY_MERCHANTS)return null
  const config=JSON.parse(env.QPAY_MERCHANTS)
  if(!Object.hasOwn(config,shopId))return null
  const m=config[shopId]
  return [m?.username,m?.password,m?.invoice_code].every(text)?m:null
}
async function post(path,authorization,payload){
  const r=await fetch('https://merchant.qpay.mn/v2/'+path,{
    method:'POST',headers:{authorization,'Content-Type':'application/json'},
    body:payload?JSON.stringify(payload):undefined,redirect:'manual',signal:AbortSignal.timeout(8000)
  })
  if(!r.ok)throw Error('QPay')
  return r.json()
}
async function access(m){
  const auth='Basic '+btoa(m.username+':'+m.password)
  const token=(await post('auth/token',auth)).access_token
  if(!text(token))throw Error('QPay auth')
  return 'Bearer '+token
}
async function invoice(env,row,m){
  if(row.status==='invoiced')return result(row)
  if(row.status!=='pending')return conflict()
  const auth=await access(m)
  const ref=crypto.randomUUID()
  const lock=await env.DB.prepare(`UPDATE shop_orders SET status='creating',callback_ref=?,merchant_code=?
    WHERE shop_id=? AND id=? AND status='pending'`).bind(ref,m.invoice_code,row.shop_id,row.id).run()
  if(!lock.meta.changes)return conflict()
  try{
    const data=await post('invoice',auth,{invoice_code:m.invoice_code,sender_invoice_no:row.id.replaceAll('-',''),
      invoice_receiver_code:'terminal',invoice_description:row.name.slice(0,90),amount:row.amount,
      callback_url:env.APP_ORIGIN+callback+'?ref='+ref})
    if(!text(data.invoice_id)||!text(data.qr_text))throw Error('Incomplete invoice')
    const save=await env.DB.prepare(`UPDATE shop_orders SET status='invoiced',invoice_id=?,qr_text=?
      WHERE shop_id=? AND id=? AND status='creating'`).bind(data.invoice_id,data.qr_text,row.shop_id,row.id).run()
    if(!save.meta.changes)return conflict()
    return result(await get(env.DB,row.shop_id,row.id))
  }catch{
    // Provider may have accepted an invoice even if its response was lost.
    await env.DB.prepare("UPDATE shop_orders SET status='review' WHERE shop_id=? AND id=? AND status='creating'")
      .bind(row.shop_id,row.id).run()
    return fail(502,'Нэхэмжлэлийг мерчантын системд шалгана уу.')
  }
}
const exact=(value,amount)=>value===amount||(typeof value==='string'&&/^\d+(?:\.0+)?$/.test(value)&&Number(value)===amount)
async function check(env,row,m,isCallback){
  if(!row.invoice_id||row.status!=='invoiced'||row.merchant_code!==m.invoice_code)return conflict()
  const data=await post('payment/check',await access(m),{object_type:'INVOICE',object_id:row.invoice_id,
    offset:{page_number:1,page_limit:10}})
  if(!Array.isArray(data.rows))throw Error('Missing rows')
  const paid=data.rows.filter(p=>p?.payment_status==='PAID')
  const p=paid[0]
  if(!paid.length)return isCallback?fail(409,'Хүлээгдэж байна.'):result(row)
  if(paid.length!==1||p.payment_currency!=='MNT'||!exact(p.payment_amount,row.amount)||
     (data.paid_amount!=null&&!exact(data.paid_amount,row.amount))||
     (p.object_id!=null&&p.object_id!==row.invoice_id)||(p.invoice_id!=null&&p.invoice_id!==row.invoice_id)||
     (p.object_type!=null&&p.object_type!=='INVOICE')||
     !(text(p.payment_id)||(Number.isSafeInteger(p.payment_id)&&p.payment_id>0))||
     !/^(?!MOCK_|SIMULATED_)[a-z0-9_-]{1,128}$/i.test(String(p.payment_id))) return conflict()
  // Unique payment_id and conditional update guarantee one transition even on concurrent callbacks.
  await env.DB.prepare(`UPDATE OR IGNORE shop_orders SET status='paid',paid_at=unixepoch(),payment_id=?,qr_text=NULL
    WHERE shop_id=? AND id=? AND status='invoiced' AND invoice_id=?`)
    .bind(String(p.payment_id),row.shop_id,row.id,row.invoice_id).run()
  const updated=await get(env.DB,row.shop_id,row.id)
  if(updated.status!=='paid')return conflict()
  return isCallback?response({ok:true}):result(updated)
}

export async function orders(req,env,shop,body){
  const u=new URL(req.url), path=u.pathname, isCallback=path===callback
  const action=path.match(/^\/api\/orders\/([a-f0-9-]{36})\/(invoice|check|cancel)$/)
  if(!isCallback&&!action&&path!=='/api/orders')return null
  try{
    let row
    if(isCallback){
      const ref=u.searchParams.get('ref')
      if(!['GET','POST'].includes(req.method)||!ref||!/^[a-f0-9-]{36}$/.test(ref))return fail(404,'Олдсонгүй.')
      row=await env.DB.prepare('SELECT * FROM shop_orders WHERE callback_ref=?').bind(ref).first()
    }else{
      if(!shop)return fail(401,'Нэвтэрнэ үү.')
      if(req.method==='GET'&&!action){
        const list=await env.DB.prepare('SELECT * FROM shop_orders WHERE shop_id=? ORDER BY created DESC,id DESC LIMIT 100').bind(shop.id).all()
        return response({orders:list.results.map(visible)})
      }
      if(req.method!=='POST'||body?.id!==shop.id)return fail(403,'Эрхгүй.')
      if(!action)return await create(env.DB,shop,body)
      row=await get(env.DB,shop.id,action[1])
    }
    if(!row)return fail(404,'Олдсонгүй.')
    if(action?.[2]==='cancel'){
      const r=await env.DB.prepare("UPDATE shop_orders SET status='cancelled' WHERE shop_id=? AND id=? AND status='pending'")
        .bind(shop.id,row.id).run()
      return r.meta.changes?result({...row,status:'cancelled'}):conflict()
    }
    if(row.status==='paid')return isCallback?response({ok:true}):result(row)
    const m=merchant(env,row.shop_id)
    if(!m)return fail(503,'QPay тохируулаагүй.')
    return action?.[2]==='invoice'?await invoice(env,row,m):await check(env,row,m,isCallback)
  }catch(e){
    if(String(e?.message).includes('stock_unavailable'))return fail(409,'Үлдэгдэл хүрэлцэхгүй байна.')
    return fail(503,'Үйлчилгээ түр саатлаа. Төлвөө шалгана уу.')}
}
