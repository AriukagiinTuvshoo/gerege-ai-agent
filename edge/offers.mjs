// One explicitly approved offer for a product on a specific Page post.
const json=(v,status=200)=>Response.json(v,{status,headers:{'Cache-Control':'no-store'}})
export async function offers(req,env,shop,b){
 const db=env.DB
 const page=(await db.prepare("SELECT page_id FROM fb_pages WHERE shop_id=? AND status='active'").bind(shop.id).first())?.page_id
 const products=JSON.parse(shop.catalog)
 if(req.method==='GET'){
   const rows=page?(await db.prepare('SELECT * FROM bot_offers WHERE shop=? AND page=? ORDER BY ends DESC LIMIT 60').bind(shop.id,page).all()).results:[]
   return json({rows,products:products.map(p=>p.name),revision:shop.revision,page})
 }
 const item=products.find(i=>i.name===b.product)
 if(!page||!/^\d{1,32}_\d{1,32}$/.test(b.post)||!b.post.startsWith(page+'_')||!item||
    !Number.isSafeInteger(b.price)||b.price<1||b.price>=item.price||!Number.isSafeInteger(b.starts)||
    !Number.isSafeInteger(b.ends)||b.starts<0||b.ends<=b.starts||b.ends*1000<=Date.now()||
    b.ends>4102444800||b.confirmed!==true)return json({detail:'Пост, бараа, хямдралын дүн, хугацааг шалгана уу.'},422)
 const r=await db.prepare(`INSERT INTO bot_offers(shop,page,post,product,price,starts,ends,revision)
   SELECT id,?,?,?,?,?,?,revision FROM shops WHERE id=? AND revision=?
   ON CONFLICT(shop,page,post,product) DO UPDATE SET price=excluded.price,starts=excluded.starts,
   ends=excluded.ends,revision=excluded.revision WHERE bot_offers.ends<=unixepoch() OR bot_offers.revision<>excluded.revision`)
   .bind(page,b.post,item.name,b.price,b.starts,b.ends,shop.id,b.revision).run()
 return r.meta.changes?json({ok:true}):json({detail:'Давхардсан урамшуулал эсвэл каталог өөрчлөгдсөн байна.'},409)
}

export async function pricing(db,s,postId,at){
 if(!postId)return s
 const rows=(await db.prepare('SELECT * FROM bot_offers WHERE shop=? AND page=? AND post=?').bind(s.id,s.page_id,postId).all()).results
 if(!rows.length)return s
 const catalog=JSON.parse(s.catalog)
 for(const product of catalog){
   const offer=rows.find(r=>r.product===product.name)
   if(!offer)continue
   if(offer.revision!==s.revision){product.requires_confirmation=true;continue}
   product.offer=offer
   if(offer.starts<=at&&at<offer.ends){
     product.base=product.price
     product.price=offer.price
     if(product.discount!=null&&product.discount>=product.price)product.bulk=product.discount=null
   }
 }
 return {...s,catalog:JSON.stringify(catalog)}
}
