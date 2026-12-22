import {validateCatalog} from './catalog.mjs'

const json=(data,status=200)=>Response.json(data,{status,headers:{'cache-control':'no-store'}})
const invalid=()=>json({detail:'Утгаа шалгана уу.'},422)
const methods=new Map([
  ['metrics','GET'],['backups','GET'],['backups/verify','POST'],['worker/health','GET'],
  ['queue/stats','GET'],['queue/failed','GET'],['queue/process','POST'],['audit-logs','GET'],
  ['webhook-diagnostics','GET']
])

// Called only after the worker checks both session ownership and ADMIN_SUBJECTS.
export async function admin(req,env,shop,b={}){
  const {pathname,searchParams:p}=new URL(req.url)
  if(!pathname.startsWith('/api/admin/'))return null
  const path=pathname.slice('/api/admin/'.length)
  if(!methods.has(path))return null
  const id=shop?.id
  if(!id||[...p.getAll('page_id'),...p.getAll('shop_id'),b.page_id,b.shop_id,b.id].some(v=>v!=null&&v!==id))return json({detail:'Эрхгүй.'},403)
  if(req.method!==methods.get(path))return json({detail:'Арга тохирохгүй байна.'},405)
  const sql=(s,...args)=>env.DB.prepare(s).bind(id,...args)
  const rows=async(s,...args)=>(await sql(s,...args).all()).results
  switch(path){
    case 'worker/health':{
      const ready=await sql('SELECT revision FROM shops WHERE id=?').first()
      return json({runtime:'cloudflare-workers',status:ready?'ready':'unavailable',database:!!ready,background_worker:'not_configured'},ready?200:503)
    }
    case 'metrics':{
      const counts=await sql(`SELECT
        (SELECT count(*) FROM shop_orders WHERE shop_id=?1) orders,
        (SELECT count(*) FROM conversations WHERE shop=?1) conversations,
        (SELECT count(*) FROM conversations WHERE shop=?1 AND takeover=1) takeover,
        (SELECT count(*) FROM fb_inbox WHERE shop_id=?1) facebook_inbound,
        (SELECT count(*) FROM bridge_events WHERE shop=?1) bridge_inbound,
        (SELECT count(*) FROM sync_events WHERE shop=?1 AND state='review') pending_review`).first()
      return json({scope:'shop',...counts})
    }
    case 'backups':
      return json({scope:'catalog_only',backups:await rows("SELECT revision,'catalog-'||revision||'.json' filename,created,length(cast(catalog as blob)) size_bytes FROM catalog_snapshots WHERE shop=? ORDER BY revision DESC LIMIT 20")})
    case 'backups/verify':{
      const match=typeof b.filename==='string'&&b.filename.match(/^catalog-(0|[1-9]\d{0,14})\.json$/)
      if(!match)return invalid()
      const item=await sql('SELECT catalog FROM catalog_snapshots WHERE shop=? AND revision=?',Number(match[1])).first()
      if(!item)return json({detail:'Олдсонгүй.'},404)
      const parsed=JSON.parse(item.catalog)
      const valid=Array.isArray(parsed)&&(parsed.length===0||!!validateCatalog(parsed))
      return json({scope:'catalog_schema_only',success:valid,valid,filename:b.filename,checksum_verified:false,full_database_verified:false})
    }
    case 'queue/stats':{
      const counts=await sql("SELECT count(*) total,count(case when state='sent' then 1 end) completed,count(case when state='sending' then 1 end) processing,count(case when state='review' then 1 end) review FROM sync_events WHERE shop=?").first()
      return json({scope:'sync_events',...counts})
    }
    case 'queue/failed':
      return json({scope:'sync_events',jobs:await rows("SELECT provider,state,created FROM sync_events WHERE shop=? AND state='review' ORDER BY created DESC LIMIT 100")})
    case 'queue/process':
      if(b.action==='review_stale'){
        const changed=await sql("UPDATE sync_events SET state='review' WHERE shop=? AND state='sending' AND created<unixepoch()-900",).run()
        return json({success:true,processed_count:changed.meta.changes,resent:0})
      }
      // An ambiguous provider outcome must not trigger duplicate external effects.
      return json({success:false,processed_count:0,detail:'Давтан илгээхээс өмнө үйлчилгээний төлөвийг гараар шалгана уу.'},501)
    case 'audit-logs':{
      const limit=Number(p.get('limit')??100)
      if(!Number.isInteger(limit)||limit<1||limit>500)return invalid()
      return json({scope:'office_activity',logs:await rows('SELECT id,action,created AS created_at FROM office_activity WHERE shop=? ORDER BY id DESC LIMIT ?',limit)})
    }
    case 'webhook-diagnostics':{
      const fb=await sql('SELECT status FROM fb_pages WHERE shop_id=?').first()
      return json({meta_app_secret_configured:!!env.META_APP_SECRET,meta_verify_token_configured:env.META_VERIFY_TOKEN?.length>=16,
        connection:fb?.status??'not_connected',recent_events:await rows('SELECT status,created FROM fb_replies WHERE shop_id=? ORDER BY created DESC LIMIT 20')})
    }
  }
}