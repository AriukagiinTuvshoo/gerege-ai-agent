import {quoteChat} from './catalog.mjs'
// Only explicit store origins get public quotes. No owner cookie, transcript or raw catalog.
export async function widget(req,env,consume,hash){
 const origin=req.headers.get('origin')
 const allowed=JSON.parse(env.WIDGET_ORIGINS||'{}')
 if(!origin||!origin.startsWith('https://')||!Object.hasOwn(allowed,origin))return new Response(null,{status:403})
 const headers={'access-control-allow-origin':origin,'access-control-allow-methods':'POST',
   'access-control-allow-headers':'Content-Type','cache-control':'no-store','vary':'Origin'}
 const reply=(reply,status=200)=>Response.json({reply},{headers,status})
 if(req.method==='OPTIONS')return new Response(null,{status:204,headers})
 if(req.method!=='POST'||req.headers.get('content-type')?.split(';')[0]!=='application/json')return reply('JSON',415)
 const bytes=Number(req.headers.get('content-length'))
 if(!bytes||bytes>5000)return reply('Мессеж хэт урт.',413)
 const body=await req.json().catch(()=>null)
 const shop=allowed[origin]
 if(typeof shop!=='string'||body?.page_id!==shop)return reply('Эрхгүй.',403)
 const msg=body.message
 if(typeof msg!=='string'||!msg.trim()||msg.length>1000)return reply('Мессежээ шалгана уу.',422)
 const key='widget:'+shop+':'+await hash(req.headers.get('cf-connecting-ip')||'unknown')
 if(!await consume(env.DB,key,60,20))return reply('Түр хүлээнэ үү.',429)
 const row=await env.DB.prepare('SELECT catalog FROM shops LEFT JOIN shop_profiles ON shops.id=shop_profiles.shop WHERE id=? AND coalesce(active,1)=1').bind(shop).first()
 if(!row)return reply('Түр хаалттай байна.',503)
 return reply(quoteChat(JSON.parse(row.catalog),msg)?.reply||'Барааны нэр, ширхэгээ бичнэ үү.')
}
