import {credentials,readPost,resolvePhoto} from './channels.mjs'
import {parsePost} from './catalog.mjs'
export class SourceError extends Error {}
const numeric=x=>typeof x==='string'&&/^\d{1,32}$/.test(x)
const reject=()=>{throw new SourceError('Холбогдсон хуудасны зураг эсвэл нийтлэлийн дугаар, холбоосыг шалгана уу.')}
export function selection(input,kind,page){
  if(!numeric(page)||!['photo','story'].includes(kind)||typeof input!=='string'||input.length>2048)reject()
  let value=input.trim()
  if(value.startsWith('https://')){
    let url
    try{url=new URL(value)}catch{reject()}
    if(!['facebook.com','www.facebook.com','m.facebook.com'].includes(url.hostname)||url.port||url.username||url.password)reject()
    const q=url.searchParams
    if(q.has('id')&&q.get('id')!==page)reject()
    const path=url.pathname.replace(/\/$/,'')
    if(/^\/photo(?:\.php)?$/.test(path)&&q.has('fbid')){
      kind='photo'
      value=q.get('fbid')
    }else if(/^\/(?:story|permalink)\.php$/.test(path)&&q.has('story_fbid')){
      kind='story'
      value=q.get('story_fbid')
    }else{
      const link=path.match(/^\/([\w.]+)\/(posts|photos)\/(?:[^/]+\/)?(\d+)$/)
      if(!link||(numeric(link[1])&&link[1]!==page))reject()
      kind=link[2]==='photos'?'photo':'story'
      value=link[3]
    }
  }
  if(kind==='story'&&value.startsWith(page+'_'))value=value.slice(page.length+1)
  if(!numeric(value))reject()
  return {kind,value}
}
// Only inspect the first page of IDs. Never consume provider paging URLs or ingest messages.
export async function commentReceipt(env,shop,source){
  const {page,post}=await selectedPost(env,shop,source)
  const {token,base}=await credentials(env,shop.id,page)
  const unavailable=new SourceError('Meta-аас коммент уншиж чадсангүй. Дараа дахин шалгана уу.')
  let res,data
  try{
    res=await fetch(base+post+'/comments?fields=id&limit=50',{
      headers:{authorization:'Bearer '+token},redirect:'manual',signal:AbortSignal.timeout(5000)
    })
    data=await res.json()
  }catch{throw unavailable}
  if(!res.ok||data?.error){
    if(data?.error?.code===190)throw new SourceError('Facebook холболтын хугацаа дууссан эсвэл хүчингүй байна. Эрхээ шинэчилнэ үү.')
    if([10,200].includes(data?.error?.code))throw new SourceError('Meta коммент унших эрх олгосонгүй. Хуудасны зөвшөөрлөө шалгана уу.')
    throw unavailable
  }
  if(!Array.isArray(data?.data)||data.data.length>50)throw unavailable
  const ids=[...new Set(data.data.map(c=>c?.id))]
  if(ids.some(id=>typeof id!=='string'||!/^\d{1,32}(?:_\d{1,32})?$/.test(id)))throw unavailable
  const row=await env.DB.prepare(
    'SELECT count(*) AS matched FROM fb_comments WHERE shop_id=? AND page_id=? AND post_id=? AND comment_id IN (SELECT value FROM json_each(?))'
  ).bind(shop.id,page,post,JSON.stringify(ids)).first()
  return {checked:ids.length,matched:row.matched,more:Boolean(data.paging?.next)}
}

export async function selectedPost(env,shop,source){
  const page=(await env.DB.prepare("SELECT page_id FROM fb_pages WHERE shop_id=? AND status='active'").bind(shop.id).first())?.page_id
  if(!page)throw new SourceError('Эхлээд Facebook хуудсаа холбоно уу.')
  const {kind,value}=selection(source.text,source.kind,page)
  const post=kind==='photo'?await resolvePhoto(env,shop.id,page,value):page+'_'+value
  if(!post||!post.startsWith(page+'_')||!numeric(post.slice(page.length+1)))reject()
  const message=await readPost(env,shop.id,page,post)
  if(!message||!message.trim()||message.length>=12000)throw new SourceError('Постын тайлбарыг бүрэн уншиж чадсангүй. Хуудасны эрх болон нийтлэлээ шалгана уу.')
  const link=kind==='photo'?'https://www.facebook.com/photo.php?fbid='+value:'https://www.facebook.com/'+page+'/posts/'+post.split('_')[1]
  const dates=message.match(/\b20\d\d[-./]\d{1,2}[-./]\d{1,2}\b/g)??[]
  const temporary=dates.length>0||/дуус|хүртэл|хямдрал|урамшуулал|өнөөдөр|маргааш|зөвхөн|хугацаа|expires|valid until/iu.test(message)
  const parsed=parsePost(message)
  const prices=Array.from(message.matchAll(/(\d[\d,]*)\s*₮/gu),m=>Number(m[1].replaceAll(',',''))).filter(x=>Number.isSafeInteger(x)&&x>0)
  return {page,post,kind,message,link,dates,temporary,prices,parsed}
}