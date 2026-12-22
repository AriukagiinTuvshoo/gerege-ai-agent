import {channels} from './channels.mjs'
import {operations} from './operations.mjs'

const json=(data,status=200)=>Response.json(data,{status,headers:{'cache-control':'no-store'}})
const bad=(detail='invalid_request',status=422)=>json({ok:false,detail},status)
const missing=()=>bad('not_configured',503)
const http=(url,options={})=>fetch(url,{...options,signal:AbortSignal.timeout(7000),redirect:'manual'})
const bytes=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0))
function sheetID(s){
  if(typeof s!=='string')return null
  const match=/^(?:https:\/\/docs\.google\.com\/spreadsheets\/d\/)?([\w-]{15,120})(?:\/edit(?:[?#][^\s]*)?)?$/.exec(s)
  return match?.[1]
}
async function meta(req,env,shop,b,path){
  if(b.token||b.access_token||b.page_access_token)return bad('use_oauth')
  if(path==='/api/meta/connect-page'){
    const id=b.facebook_id??b.facebook_page_id??b.page_id
    return channels(new Request(env.APP_ORIGIN+'/api/signup/facebook/connect',{method:'POST',headers:req.headers}),env,shop,{page_id:id})
  }
  const page=await env.DB.prepare("SELECT page_id,secret FROM fb_pages WHERE shop_id=? AND status='active'").bind(shop.id).first()
  const version=env.META_GRAPH_API_VERSION||'v22.0'
  if(!page||!env.FB_ENCRYPTION_KEY||!/^v\d+\.\d+$/.test(version))return missing()
  const key=await crypto.subtle.importKey('raw',bytes(env.FB_ENCRYPTION_KEY),'AES-GCM',false,['decrypt'])
  const [iv,data]=page.secret.split('.')
  const additionalData=new TextEncoder().encode('page:'+shop.id+':'+page.page_id)
  const token=JSON.parse(new TextDecoder().decode(await crypto.subtle.decrypt({name:'AES-GCM',iv:bytes(iv),additionalData},key,bytes(data))))
  const options={headers:{authorization:'Bearer '+token}}
  const graph='https://graph.facebook.com/'+version+'/'
  const result=await http(graph+'me?fields=id,name',options)
  if(!result.ok)return bad('meta_token_check_failed',502)
  const profile=await result.json()
  if(profile.id!==page.page_id)return bad('page_mismatch',403)
  if(path.endsWith('/verify-connection')){
    if(!env.META_APP_ID)return missing()
    const r=await http(graph+page.page_id+'/subscribed_apps?fields=id,subscribed_fields',options)
    if(!r.ok||!(await r.json()).data?.some(v=>v.id===env.META_APP_ID&&v.subscribed_fields?.includes('messages')))return bad('subscription_not_verified',502)
  }
  return json({ok:true,facebook_id:profile.id,page_name:profile.name})
}
async function probe(provider,cfg,shop){
  if(provider==='n8n'){
    const url=new URL(cfg.url)
    if(url.protocol!=='https:'||url.username||url.password||!cfg.token)return missing()
    const r=await http(url,{method:'POST',headers:{Authorization:'Bearer '+cfg.token,'content-type':'application/json'},
      body:JSON.stringify({event:'connection.test',test:true,shop_id:shop.id})})
    return r.ok?json({ok:true}):bad('n8n_probe_failed',502)
  }
  if(!cfg.refresh_token||!cfg.client_id||!cfg.client_secret||!sheetID(cfg.spreadsheet_id)||sheetID(cfg.spreadsheet_id)!==cfg.spreadsheet_id)return missing()
  const token=await http('https://oauth2.googleapis.com/token',{method:'POST',body:new URLSearchParams({
    grant_type:'refresh_token',refresh_token:cfg.refresh_token,client_id:cfg.client_id,client_secret:cfg.client_secret})})
  const access=token.ok&&(await token.json()).access_token
  if(!access)return bad('google_auth_failed',502)
  const r=await http('https://sheets.googleapis.com/v4/spreadsheets/'+cfg.spreadsheet_id+'?fields=sheets.properties.title',{headers:{authorization:'Bearer '+access}})
  if(!r.ok||!(await r.json()).sheets?.some(x=>x.properties?.title==='Orders'))return bad('orders_tab_unavailable',502)
  return json({ok:true,tab_name:'Orders'})
}

export async function integrations(req,env,shop,body){
  const u=new URL(req.url),p=u.pathname,b=body??{}
  const page=/^\/api\/pages\/([\w-]+)\/(sheets(?:\/[\w-]+)?|google_sheets|test_sheet)$/.exec(p)
  const metaRoute=['/api/meta/inspect-token','/api/meta/connect-page','/api/meta/verify-connection'].includes(p)
  const retry=/^\/api\/sheets-sync\/retry\/([\w-]{1,100})$/.exec(p)
  const sync=p==='/api/sync'&&req.method==='POST'
  if(!page&&!metaRoute&&!retry&&!sync&&!/^\/api\/(n8n|sheets-sync)\/(test|config)$/.test(p)&&p!=='/api/n8n/action')return null
  if(!shop?.id||[page?.[1],b.branch_id,b.shop_id,u.searchParams.get('page_id'),...(metaRoute?[]:[b.page_id])].some(x=>x!=null&&x!==shop.id))return bad('denied',403)
  const get=req.method==='GET'
  if(!get&&req.headers.get('origin')!==env.APP_ORIGIN)return bad('denied',403)
  if(!get&&req.method!=='POST'&&!(page&&req.method==='DELETE'))return bad('method',405)
  if(get&&!p.endsWith('/config')&&page?.[2]!=='sheets')return bad('method',405)
  const db=(sql,...args)=>env.DB.prepare(sql).bind(...args)
  try{
    if(metaRoute)return await meta(req,env,shop,b,p)
    const provider=sync?b.provider:p.startsWith('/api/n8n/')?'n8n':'sheets'
    if(!['n8n','sheets'].includes(provider))return bad()
    const cfg=JSON.parse(env.SHOP_SYNC_CONFIG||'{}')[shop.id]?.[provider]
    const flag=await db('SELECT enabled FROM integration_flags WHERE shop=? AND provider=?',shop.id,provider).first()
    const enabled=Boolean(cfg&&flag?.enabled!==0)
    const state=value=>json({ok:true,configured:!!cfg,enabled:value,provider,config:{enabled:value,has_secret:!!cfg}})
    if(get&&p.endsWith('/config'))return state(enabled)
    if(Object.keys(b).some(k=>/webhook|secret|token|client_id|features|events/i.test(k))||b.tab_name&&b.tab_name!=='Orders')return bad('server_managed_configuration')
    const input=b.sheet_url_or_id??b.google_sheets_url??b.url
    if(input!==undefined&&(!sheetID(input)||sheetID(input)!==cfg?.spreadsheet_id))return bad('sheet_not_configured',403)
    if(p.endsWith('/config')){
      if(typeof b.enabled!=='boolean')return bad()
      if(!cfg&&b.enabled)return missing()
      await db('INSERT INTO integration_flags VALUES(?,?,?) ON CONFLICT(shop,provider) DO UPDATE SET enabled=excluded.enabled',shop.id,provider,Number(b.enabled)).run()
      return state(b.enabled)
    }
    if(page){
      const action=page[2]
      if(get)return json({success:true,sheets:(await db('SELECT id,title,sheet_id,created FROM shop_sheets WHERE shop=? ORDER BY created DESC LIMIT 100',shop.id).all()).results})
      if(req.method==='DELETE'){
        const id=action.match(/^sheets\/([\w-]+)$/)?.[1]
        if(!id)return bad()
        const result=await db('DELETE FROM shop_sheets WHERE shop=? AND id=?',shop.id,id).run()
        return result.meta.changes?json({success:true}):bad('missing',404)
      }
      if(action!=='test_sheet'){
        const title=b.title??'Orders',id=crypto.randomUUID()
        if(typeof title!=='string'||!title.trim()||title.length>120)return bad()
        const upload=action==='sheets/upload'
        if(upload){
          if(!Array.isArray(b.rows)||!b.rows.length||b.rows.length>100||!b.rows.every(row=>Array.isArray(row)&&row.length&&row.length<=32&&row.every(v=>typeof v==='string'&&v.length<=1024)))return bad('json_rows_required')
        }else if(!['google_sheets','sheets/add'].includes(action)||!input)return bad()
        const saved=await db('INSERT OR IGNORE INTO shop_sheets(id,shop,title,sheet_id,data) VALUES(?,?,?,?,?)',id,shop.id,title,upload?null:sheetID(input),upload?JSON.stringify(b.rows):null).run()
        return saved.meta.changes?json({success:true,id,stored_only:true}):bad('duplicate',409)
      }
    }
    if(!enabled)return missing()
    if(retry||sync){
      const forward=new Request(env.APP_ORIGIN+'/api/sync',{method:'POST'})
      return await operations(forward,env,shop,{...b,provider,order_id:retry?retry[1]:b.order_id})
    }
    if(p.endsWith('/action')){
      if(b.action==='ping')return json({ok:true,branch_id:shop.id})
      if(b.action==='emit_daily_summary'&&!b.dispatch)return json({ok:true,timezone:'UTC',metrics:await db("SELECT count(*) orders,coalesce(sum(amount),0) revenue FROM shop_orders WHERE shop_id=? AND status='paid' AND paid_at>=unixepoch('now','start of day')",shop.id).first()})
      return bad('unsupported_action',501)
    }
    return await probe(provider,cfg,shop)
  }catch{return bad('integration_failed',502)}
}
