// Rules are stored for review only. Creating a rule never sends a message.
const json=(body,status=200)=>Response.json(body,{status,headers:{'cache-control':'no-store'}})
const invalid=()=>json({detail:'Талбарууд болон холбоосоо шалгана уу.'},422)
const denied=()=>json({detail:'Эрхгүй.'},403)
const missing=()=>json({detail:'Олдсонгүй.'},404)
const validCode=code=>typeof code==='string'&&/^[a-zA-Z0-9_-]{3,64}$/.test(code)
const valid=(s,max)=>typeof s==='string'&&s.length<=max

function destination(raw,env){
  if(!valid(raw,2048)||!raw||raw.trim()!==raw||/[\\\u0000-\u001f\u007f]/.test(raw)||
    !(raw.startsWith('https://')||/^\/(?!\/)/.test(raw)))return null
  const trusted=[env.APP_ORIGIN,'https://geregechat.com',...(env.REFERRAL_ORIGINS||'').split(',').map(s=>s.trim())]
  try{
    const target=new URL(raw,env.APP_ORIGIN)
    if(target.protocol!=='https:'||target.username||target.password||!trusted.includes(target.origin))return null
    if(target.origin===env.APP_ORIGIN&&/^\/(?:api|r|webhook)(?:\/|$)/i.test(decodeURIComponent(target.pathname)))return null
    return target.href
  }catch{return null}
}

export async function automations(req,env,shop,body){
  const u=new URL(req.url),path=u.pathname,method=req.method
  const stmt=(sql,...values)=>env.DB.prepare(sql).bind(...values)
  if(path.startsWith('/r/')){
    const code=path.slice(3)
    if(method!=='GET'||!validCode(code))return missing()
    const link=await stmt('SELECT id,target_url FROM referral_links WHERE code=?',code).first()
    const location=link&&destination(link.target_url,env)
    if(!location)return missing()
    const result=await stmt('UPDATE referral_links SET clicks=clicks+1 WHERE id=? AND target_url=?',link.id,link.target_url).run()
    if(!result.meta.changes)return missing()
    return new Response(null,{status:302,headers:{location,'cache-control':'no-store','referrer-policy':'no-referrer'}})
  }
  const match=path.match(/^\/api\/automations\/(comments|links)(?:\/(\d+)(?:\/(toggle|delete))?)?$/)
  if(!match)return null
  const owner=shop?.id,b=body??{}
  if(!owner||u.searchParams.getAll('page_id').some(v=>v!==owner)||(b.page_id!=null&&b.page_id!==owner))return denied()
  if(method!=='GET'&&req.headers.get('origin')!==env.APP_ORIGIN)return denied()
  const [,kind,param,action]=match
  const comments=kind==='comments',id=Number(param)
  if(param&&(!Number.isSafeInteger(id)||id<=0))return invalid()
  const table=comments?'comment_rules':'referral_links'
  if(method==='GET'&&!param){
    const {results}=await stmt('SELECT * FROM '+table+' WHERE page_id=? ORDER BY id DESC LIMIT 200',owner).all()
    return json(comments?{automations:results,outbound_enabled:false}:{links:results})
  }
  if(param&&((method==='DELETE'&&!action)||(method==='POST'&&action==='delete'))){
    const removed=await stmt('DELETE FROM '+table+' WHERE page_id=? AND id=?',owner,id).run()
    return removed.meta.changes?json({id,status:'deleted'}):missing()
  }
  if(method!=='POST')return missing()
  if(comments){
    if(b.is_active!=null&&![0,1,true,false].includes(b.is_active))return invalid()
    if(action==='toggle'){
      const rule=await stmt('UPDATE comment_rules SET is_active=coalesce(?,1-is_active) WHERE page_id=? AND id=? RETURNING *',
        b.is_active==null?null:Number(b.is_active),owner,id).first()
      return rule?json({status:'updated',automation:rule,outbound_enabled:false}):missing()
    }
    const {name,dm_message_text:dm,post_id:post='*',keyword_pattern:keyword='*',public_reply_text:reply='',
      cta_button_text:button='',cta_url:url=''}=b
    const target=url===''?'':destination(url,env)
    if(!valid(name,120)||!name.trim()||!valid(dm,2000)||!dm.trim()||!valid(post,128)||!post.trim()||
      !valid(keyword,256)||!keyword.trim()||!valid(reply,2000)||!valid(button,120)||target===null)return invalid()
    const args=[name.trim(),post.trim(),keyword.trim(),reply,dm.trim(),button,target,Number(b.is_active??0)]
    const rule=param?await stmt(`UPDATE comment_rules SET name=?,post_id=?,keyword_pattern=?,public_reply_text=?,
      dm_message_text=?,cta_button_text=?,cta_url=?,is_active=? WHERE page_id=? AND id=? RETURNING *`,...args,owner,id).first():
      await stmt(`INSERT INTO comment_rules(name,post_id,keyword_pattern,public_reply_text,dm_message_text,cta_button_text,cta_url,is_active,page_id)
        VALUES(?,?,?,?,?,?,?,?,?) RETURNING *`,...args,owner).first()
    return rule?json({status:param?'updated':'created',automation:rule,outbound_enabled:false}):missing()
  }
  if(param)return missing()
  const code=b.code??crypto.randomUUID().replaceAll('-','').slice(0,16)
  const title=b.title??'',aid=b.automation_id??null,target=destination(b.target_url,env)
  if(!target||!validCode(code)||!valid(title,180)||(aid!==null&&(!Number.isSafeInteger(aid)||aid<=0)))return invalid()
  const row=await stmt(`INSERT INTO referral_links(page_id,automation_id,title,target_url,code)
    SELECT ?,?,?,?,? WHERE ? IS NULL OR EXISTS(SELECT 1 FROM comment_rules WHERE page_id=? AND id=?)
    ON CONFLICT(code) DO NOTHING RETURNING *`,owner,aid,title,target,code,aid,owner,aid).first()
  return row?json({status:'created',link:row}):json({detail:'Дүрэм олдсонгүй эсвэл код давхардсан.'},409)
}
