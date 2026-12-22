// Offline only. Input is a reviewed export, never a database or a raw tenant dump.
import {validateCatalog} from './catalog.mjs'
import {readFileSync,writeFileSync} from 'node:fs'
import {pathToFileURL} from 'node:url'
function quoted(v){return "'"+v.replaceAll("'","''")+"'"}
export function convert(input){
  if(!Array.isArray(input)||!input.length)throw Error('Expected an array of reviewed shops')
  const owners=new Set(),ids=new Set()
  return input.map((s,i)=>{
    if(!s||s.confirmed!==true||typeof s.name!=='string'||!s.name.trim()||s.name.length>80||
       typeof s.page_id!=='string'||!/^[a-zA-Z0-9_-]{1,100}$/.test(s.page_id)||
       typeof s.google_subject!=='string'||!/^[a-f0-9]{64}$/.test(s.google_subject)||
       owners.has(s.google_subject)||ids.has(s.page_id)||!Array.isArray(s.services))
       throw Error('Missing or duplicate identity at shop '+i)
    owners.add(s.google_subject);ids.add(s.page_id)
    const rows=s.services.map((v,j)=>{
      if(v.requires_confirmation||(v.delivery_scope!=null&&v.delivery_scope!=='nationwide')||v.confirmed!==true)
        throw Error('Unreviewed rule '+i+'/'+j)
      return {name:v.name,price:v.unit_price_mnt,bulk:v.bulk_min_qty,discount:v.bulk_unit_price_mnt,
        fee:v.always_free_delivery===true?0:v.flat_delivery_fee_mnt,free:v.free_delivery_min_qty}
    })
    const catalog=rows.length?validateCatalog(rows):[]
    if(!catalog)throw Error('Invalid catalog at shop '+i)
    const query='INSERT INTO shops(id,owner,name,catalog) VALUES ('+[s.page_id,s.google_subject,s.name.trim(),JSON.stringify(catalog)].map(quoted).join(',')+');'
    if(query.includes('\0')||new TextEncoder().encode(query).length>90000)throw Error('Invalid size or character at shop '+i)
    return query
  }).join('\n')+'\n'
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
  const [src,dest]=process.argv.slice(2)
  if(!src?.endsWith('.json')||!dest?.endsWith('.sql'))throw Error('Specify reviewed .json and new .sql paths')
  writeFileSync(dest,convert(JSON.parse(readFileSync(src,'utf8'))),{flag:'wx',mode:0o600})
}
