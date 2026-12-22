// Daily totals are attributed to the payment date in Ulaanbaatar (UTC+8).
export async function overview(db,id,now){
 const today=Math.floor((now+28800)/86400)*86400-28800
 const start=today-13*86400
 const [orders,chats,paid,latest,connected]=await db.batch([
  db.prepare(`SELECT COUNT(CASE WHEN created>=? AND status!='cancelled' THEN 1 END) AS today,
    COUNT(CASE WHEN status NOT IN ('paid','cancelled') THEN 1 END) AS waiting
    FROM shop_orders WHERE shop_id=?`).bind(today,id),
  db.prepare('SELECT (SELECT COUNT(DISTINCT sender_id) FROM channel_messages WHERE shop=? AND created>=?) AS chats, COUNT(*) AS manual FROM conversations WHERE shop=? AND takeover=1').bind(id,today,id),
  db.prepare("SELECT CAST((paid_at-?)/86400 AS INTEGER) AS day, SUM(amount) AS amount FROM shop_orders WHERE shop_id=? AND status='paid' AND paid_at>=? AND paid_at<=? GROUP BY day").bind(start,id,start,now),
  db.prepare('SELECT name,qty,amount,status FROM shop_orders WHERE shop_id=? ORDER BY created DESC,rowid DESC LIMIT 5').bind(id),
  db.prepare("SELECT 1 FROM fb_pages WHERE shop_id=? AND status='active' LIMIT 1").bind(id)
 ])
 const daily=Array(14).fill(0)
 for(const row of paid.results)daily[row.day]=row.amount
 return {start,daily,...orders.results[0],...chats.results[0],latest:latest.results,connected:connected.results.length>0}
}
