import {consume} from './operations.mjs'
import {parsePost,quoteChat} from './catalog.mjs'

const response=(data,status=200)=>Response.json(data,{status,headers:{'cache-control':'no-store'}})
const fail=(detail,status=422)=>response({detail},status)
function audioType(bytes,type){
  const head=String.fromCharCode(...bytes.slice(0,12))
  switch(type.split(';')[0]){
    case 'audio/webm':return head.startsWith('\x1a\x45\xdf\xa3')
    case 'audio/ogg':return head.startsWith('OggS')
    case 'audio/wav':case 'audio/x-wav':return head.startsWith('RIFF')&&head.endsWith('WAVE')
    case 'audio/mp3':case 'audio/mpeg':return head.startsWith('ID3')||(bytes[0]===255&&(bytes[1]&224)===224)
    default:return false
  }
}
function base64(bytes){
  let s=''
  for(let i=0;i<bytes.length;i+=8192)s+=String.fromCharCode(...bytes.subarray(i,i+8192))
  return btoa(s)
}
export async function media(req,env,shop){
  const url=new URL(req.url)
  const pdf=url.pathname==='/api/knowledge/import-pdf'
  if(!pdf&&url.pathname!=='/api/chat/voice')return null
  if(req.method!=='POST')return fail('method',405)
  if(!shop?.id||url.origin!==env.APP_ORIGIN||req.headers.get('origin')!==env.APP_ORIGIN)return fail('denied',403)
  if(!/^multipart\/form-data\s*;/i.test(req.headers.get('content-type')||''))return fail('multipart_required',415)
  const limit=pdf?2097152:524288
  const size=Number(req.headers.get('content-length'))
  if(!Number.isSafeInteger(size)||size<=0||size>limit+16384)return fail('upload_size',413)
  const form=await req.formData().catch(()=>null)
  if(!form)return fail('invalid_form',400)
  for(const key of ['page_id','shop_id','workspace_id','branch_id']){
    if([...form.getAll(key),...url.searchParams.getAll(key)].some(v=>v!==shop.id))return fail('denied',403)
  }
  const files=[...form].filter(([,v])=>typeof v!=='string')
  if(files.length!==1||!(files[0][0]==='file'||(!pdf&&files[0][0]==='audio_file')))return fail('single_file_required')
  const file=files[0][1]
  if(file.size<16||file.size>limit)return fail('upload_size',413)
  const bytes=new Uint8Array(await file.arrayBuffer())
  if(pdf){
    if(file.type!=='application/pdf'||!/\.pdf$/i.test(file.name)||!String.fromCharCode(...bytes.slice(0,5)).startsWith('%PDF-'))return fail('invalid_pdf',415)
    if(env.ENABLE_PDF_IMPORT!=='true'||!env.AI?.toMarkdown)return fail('pdf_disabled',503)
  }else{
    if(!audioType(bytes,file.type))return fail('invalid_audio',415)
    if(env.ENABLE_VOICE!=='true'||!env.AI?.run)return fail('voice_disabled',503)
  }
  if(!await consume(env.DB,(pdf?'pdf:':'voice:')+shop.id,86400,10))return fail('limit',429)
  try{
    if(pdf){
      const converted=await env.AI.toMarkdown({name:'catalog.pdf',blob:new Blob([bytes],{type:'application/pdf'})})
      if(!['markdown','text'].includes(converted.format)||typeof converted.data!=='string'||!converted.data.trim())return fail('pdf_unreadable')
      const text=converted.data.trim()
      if(text.length>12000)return fail('split_document',413)
      return response({...parsePost(text),revision:shop.revision,status:'preview',saved:false,extracted_text:text})
    }
    const result=await env.AI.run('@cf/openai/whisper-large-v3-turbo',{audio:base64(bytes),language:'mn',task:'transcribe'})
    const text=typeof result.text==='string'?result.text.trim():''
    if(!text||text.length>1000)return fail('invalid_transcript')
    const quote=quoteChat(JSON.parse(shop.catalog),text)
    return response({status:'preview',transcript:text,registered:false,reply:quote?.reply||'Бараа, тоо ширхгээ тодруулна уу.'})
  }catch{return fail('media_provider_failed',502)}
}
