import {quoteChat} from './catalog.mjs'
const reply=(data,status=200)=>Response.json(data,{status,headers:{'cache-control':'private, no-store'}})
const invalid=()=>reply({detail:'Талбарын утгыг шалгана уу.'},422)
const conflict=()=>reply({detail:'Мэдээлэл өөрчлөгдсөн эсвэл давхардсан байна. Шинэчлээд шалгана уу.'},409)
const valid=s=>typeof s==='string'&&s.trim()&&s.length<=100&&!/[\x00-\x1f]/.test(s)
const number=n=>Number.isSafeInteger(n)&&n>=0
export async function commerce(req,env,shop,b){
 const db=env.DB,id=shop.id
 const sql=(q,...args)=>db.prepare(q).bind(...args)
 const catalog=JSON.parse(shop.catalog)
 if(req.method==='GET'){
   const page=Number(new URL(req.url).searchParams.get('page')||0)
   if(!number(page)||page>10000)return invalid()
   const [people,orders,stock,stats]=await db.batch([
     sql('SELECT id,kind,name,phone,version FROM crm_people WHERE shop_id=? AND archived=0 ORDER BY kind,name LIMIT 1001',id),
     sql(`SELECT o.id,o.name,o.amount,o.qty,o.status,o.created,COALESCE(l.stage,'шинэ') stage,
       COALESCE(l.notes,'') notes,c.customer_id,c.staff_id,COALESCE(c.version,0) version,
       w.customer_name,w.phone,COALESCE(w.channel,CASE WHEN o.request_key LIKE 'telegram:%' THEN 'telegram'
       WHEN EXISTS(SELECT 1 FROM bot_quotes q WHERE q.shop=o.shop_id AND q.order_id=o.id) THEN 'facebook' ELSE 'manual' END) channel
       FROM shop_orders o LEFT JOIN lead_details l ON l.order_id=o.id
       LEFT JOIN crm_links c ON c.order_id=o.id AND c.shop_id=o.shop_id
       LEFT JOIN store_contacts w ON w.order_id=o.id AND w.shop_id=o.shop_id
       WHERE o.shop_id=? ORDER BY o.created DESC,o.id DESC LIMIT 51 OFFSET ?`,id,page*50),
     sql('SELECT name,remaining,version FROM crm_stock WHERE shop_id=?',id),
     sql(`SELECT COUNT(*) orders,COUNT(*) FILTER(WHERE status='pending') pending,
       COUNT(*) FILTER(WHERE status='paid') paid,COALESCE(SUM(amount) FILTER(WHERE status='paid'),0) revenue,
       COUNT(*) FILTER(WHERE status='cancelled') cancelled FROM shop_orders WHERE shop_id=?`,id)
   ])
   return reply({shop:shop.name,id,catalog,revision:shop.revision,people:people.results,orders:orders.results.slice(0,50),
     more:orders.results.length>50,stock:stock.results,stats:stats.results[0]})
 }
 if(req.method!=='POST'||b.id!==id||b.shop_id!=null&&b.shop_id!==id)return reply({detail:'Эрхгүй.'},403)
 if(b.action==='quote'){
   if(!valid(b.message))return invalid()
   const q=quoteChat(catalog,b.message)
   if(!q)return reply({answer:'Барааны бүтэн нэр, ширхэгийг тодруулна уу. Үнэ, хүргэлт баталгаатай байх ёстой.'})
   if(q.item&&catalog.find(x=>x.name===q.item)?.requires_confirmation)return reply({answer:'Эхлээд барааны нөхцөлийг баталгаажуулна уу.'})
   const stock=await sql('SELECT remaining FROM crm_stock WHERE shop_id=? AND name=?',id,q.item??'').first()
   return reply({quote:q,remaining:stock?.remaining??null})
 }
 if(!number(b.version))return invalid()
 let result
 if(b.action==='stock'){
   if(!number(b.remaining)||b.remaining>10000000||!catalog.some(x=>x.name===b.name))return invalid()
   result=b.version===0?
   await sql(`INSERT OR IGNORE INTO crm_stock(shop_id,name,remaining) SELECT id,?,? FROM shops WHERE id=? AND revision=?`,b.name,b.remaining,id,shop.revision).run():
   await sql('UPDATE crm_stock SET remaining=?,version=version+1 WHERE shop_id=? AND name=? AND version=?',b.remaining,id,b.name,b.version).run()
 }else if(b.action==='person'){
   if(!['staff','customer'].includes(b.kind)||!valid(b.name)||typeof b.phone!=='string'||!/^([0-9]{8})?$/.test(b.phone))return invalid()
   result=b.version===0?
   await sql(`INSERT OR IGNORE INTO crm_people(id,shop_id,kind,name,phone)
     SELECT ?,?,?,?,? WHERE (SELECT COUNT(*) FROM crm_people WHERE shop_id=? AND archived=0)<1000`,
     crypto.randomUUID(),id,b.kind,b.name.trim(),b.phone,id).run():
   await sql(`UPDATE OR IGNORE crm_people SET name=?,phone=?,version=version+1 WHERE shop_id=? AND id=? AND kind=? AND version=? AND archived=0`,
     b.name.trim(),b.phone,id,b.person??'',b.kind,b.version).run()
 }else if(b.action==='archive'){
   result=await sql(`UPDATE crm_people SET archived=1,version=version+1 WHERE shop_id=? AND id=? AND version=? AND archived=0
     AND NOT EXISTS(SELECT 1 FROM crm_links WHERE shop_id=? AND (customer_id=? OR staff_id=?))`,
     id,b.person??'',b.version,id,b.person??'',b.person??'').run()
   if(!result.meta.changes)return reply({detail:'Холбоотой захиалга эсвэл өөрчлөлт байна. Эхлээд холбоосыг салгана уу.'},409)
 }else if(b.action==='assign'){
   if(!valid(b.order)||![b.customer,b.staff].every(x=>x===null||valid(x)))return invalid()
   result=await sql(`INSERT INTO crm_links(order_id,shop_id,customer_id,staff_id)
     SELECT o.id,o.shop_id,?,? FROM shop_orders o WHERE o.shop_id=? AND o.id=?
     AND (? IS NULL OR EXISTS(SELECT 1 FROM crm_people WHERE shop_id=o.shop_id AND id=? AND kind='customer' AND archived=0))
     AND (? IS NULL OR EXISTS(SELECT 1 FROM crm_people WHERE shop_id=o.shop_id AND id=? AND kind='staff' AND archived=0))
     AND (?=0 OR EXISTS(SELECT 1 FROM crm_links WHERE order_id=o.id AND version=?))
     ON CONFLICT(order_id) DO UPDATE SET customer_id=excluded.customer_id,staff_id=excluded.staff_id,version=version+1
     WHERE crm_links.version=? AND crm_links.shop_id=excluded.shop_id`,
     b.customer,b.staff,id,b.order,b.customer,b.customer,b.staff,b.staff,b.version,b.version,b.version).run()
 }else return invalid()
 return result.meta.changes?reply({ok:true}):conflict()
}
