// Pure Worker logic. Never fetch external links or generate invoices here.
const norm = s => s.normalize('NFC').replace(/\s+/gu,' ').trim()
const integer = (n,min=1) => Number.isSafeInteger(n) && n>=min && n<=1_000_000_000
const many = n => integer(n) && n<=10000
const amount = n => Number(n.replaceAll(',',''))
const money = n => n.toLocaleString('en-US')+'₮'

export function validateCatalog(rows) {
  if(!Array.isArray(rows)||!rows.length||rows.length>60) return null
  const clean=[], seen=new Set()
  for(const s of rows){
    if(typeof s?.name!=='string') return null
    const name=norm(s.name), key=name.toLowerCase()
    if(!name||name.length>100||seen.has(key)||!integer(s.price)||
      (s.fee!=null&&!integer(s.fee,0))||(s.free!=null&&!many(s.free))||
      ((s.bulk!=null||s.discount!=null)&&(!many(s.bulk)||!integer(s.discount)||s.discount>=s.price))) return null
    seen.add(key)
    clean.push({name,price:s.price,fee:s.fee??null,free:s.free??null,bulk:s.bulk??null,discount:s.discount??null})
  }
  return clean
}

function rule(item, line, warn) {
  const tier=line.match(/1\s*[-–]\s*(\d{1,4})\s*(?:ш(?:ирхэг)?)?\s*([\d,]+)\s*₮/iu)
  const fee=tier?.[2]??line.match(/хүргэлт(?:ийн үнэ)?\s*[:–-]?\s*([\d,]+)\s*₮/iu)?.[1]
  if(fee) item.fee=amount(fee)
  // A range-limited fee applies beyond the range only if there is a contiguous free tier.
  const threshold=/(\d{1,4})\s*(\+|[- ]?(?:аас|ээс|оос|өөс)\s*дээш|ширхэгээс)\s*(?:авбал\s*)?(?:хүргэлт\s*)?(үнэгүй|[\d,]+\s*₮)/giu
  let contiguous=false
  for(const m of line.matchAll(threshold)){
    const n=Number(m[1]), free=/үнэгүй/iu.test(m[3])
    const field=free?'free':'bulk'
    if(!free) item.discount=amount(m[3].split('₮')[0].trim())
    if(free && tier && [n,n-1].includes(Number(tier[1]))){
      item.free=Number(tier[1])+1
      contiguous=true
    } else if(/дээш/iu.test(m[2])){
      item[field]=null
      warn('ambiguous_'+(free?'delivery':'bulk')+'_threshold',item.name,
        (free?'Үнэгүй хүргэлт':'Хямдрал')+' хэдэн ширхэгээс эхлэх вэ?',
        [n,n+1].map(value=>({field,value})))
    } else item[field]=n
  }
  if(tier&&!contiguous){
    item.fee=null
    warn('missing_delivery_rule',item.name,'Хүргэлтийн бүх нөхцөлийг шалгана уу.')
  }
  if(/^(?:хүргэлт\s*[:–-]?\s*үнэгүй|үнэгүй хүргэлт)(?:$|[,!])/iu.test(line)){
    item.fee=0
    item.free=1
  }
}

export function parsePost(text) {
  const catalog=[],warnings=[]
  const warn=(code,item,message,options=[])=>warnings.push({code,item,message,options})
  if(typeof text!=='string'||text.length>12000||!text.trim()){
    warn('invalid_input','','1–12,000 тэмдэгттэй пост оруулна уу.')
    return {catalog,warnings}
  }
  const lines=text.replace(/\[[^\]\n]{1,20}\]\(https?:\/\/[^)\n]+\)/gu,'\n')
    .replace(/[\p{Extended_Pictographic}\uFE0F\u200D]+/gu,'\n')
    .replace(/(?<=₮)\s+(?=\d+\s*(?:\+|-(?:аас|ээс|оос|өөс)))/gu,'\n')
    .split(/\r?\n/gu)
  let current=null
  for(const raw of lines){
    const line=norm(raw).replace(/^[•·( ]+|[ )]+$/gu,'')
    if(!line)continue
    if(/^(?:утас|холбоо|захиалах|сайн байна|хаяг|📞)/iu.test(line)){current=null;continue}
    if(/хүргэлт/iu.test(line)&&!line.split(/хүргэлт/iu)[0].includes('₮') ||
       /^\d+\s*(?:\+|-(?:аас|ээс|оос|өөс)|ширхэгээс)/iu.test(line)){
      let condition=line
      const named=line.match(/^([\p{L} ]{2,80})\s+хүргэлт/iu)
      if(named && !/^үнэгүй$/iu.test(named[1])){
        const matches=catalog.filter(s=>s.name.toLowerCase().includes(named[1].toLowerCase()))
        current=matches.length===1?matches[0]:null
        condition=line.slice(named[1].length).trim()
      }
      if(current)rule(current,condition,warn)
      else warn('unattached_rule','','Нөхцөл аль бараанд хамаарахыг шалгана уу.')
      continue
    }
    const m=line.match(/^(.{1,100}?)\s*[:–—-]?\s*([1-9]\d{0,2}(?:,\d{3})+|[1-9]\d{0,8})\s*₮(.*)$/u)
    if(!m){
      if(line.includes('₮'))warn('unsupported_condition','','Үнийн бичлэгийг шалгана уу.')
      current=null
      continue
    }
    const name=norm(m[1]).replace(/[-—–: ]+$/u,'')
    if(!/\p{L}/u.test(name)||/^(биш|энгийн үнэ|хуучин үнэ|хямдрал|боллоо)$/iu.test(name)){
      warn('unsupported_condition',name,'Барааны нэрийг тодруулна уу.')
      current=null
      continue
    }
    const corrected=m[3].match(/^\s*биш\s+([\d,]+)\s*₮/iu)
    const price=amount(corrected?.[1]??m[2])
    current=catalog.find(s=>s.name.toLowerCase()===name.toLowerCase())
    if(!current){
      current={name,price,fee:null,free:null,bulk:null,discount:null}
      catalog.push(current)
    }else if(current.price!==price){
      warn('conflicting_price',name,'Аль үнэ хүчинтэй вэ?',[current.price,price].map(value=>({field:'price',value})))
      current.price=null
    }
    const rest=m[3].slice(corrected?.[0]?.length??0).replace(/^[ (·•]+|[ )]+$/gu,'')
    if(rest)rule(current,rest,warn)
  }
  if(!catalog.length)warn('missing_price','','Барааны нэр, ₮ тэмдэгтэй үнэ оруулна уу.')
  return {catalog,warnings}
}

const canon=s=>norm(s).toLowerCase()
  .replace(/shokolad|shaklad|шакалад/gu,'шоколад').replace(/monita/gu,'монита')
  .replace(/modtoi/gu,'модтой').replace(/багц|bgts|bagts/gu,'багц').replace(/шрхг|ширхг/gu,'ширхэг')
const clarification=(reply,item=null,qty=null)=>({reply,item,qty,subtotal:null,delivery:null,total:null})

export function quoteChat(catalog,message,prior=''){
  if(!Array.isArray(catalog)||typeof message!=='string'||message.length>2000)return null
  const text=canon(message)
  if(/(?:эвдэр|буцаа|төлбөр|шилжүүл|оператор|хүнтэй|цуцал|март|₮|бэлэн|хөдөө|дархан|орон нутаг|очиж ав)/u.test(text))return null
  const matchItems=t=>catalog.filter(s=>{
    const name=canon(s.name)
    return t.includes(name)||name.split(' ').some(w=>w.length>=4&&w!=='багц'&&t.includes(w))
  })
  let matches=matchItems(text)
  if(!matches.length&&typeof prior==='string'&&prior.length<=2000&&/болго|bolgo/u.test(text))matches=matchItems(canon(prior))
  if(!matches.length)return null
  if(matches.length>1&&text.includes('+')){
    const parts=text.split('+')
    const basket=new Map()
    if(parts.length===matches.length){
      for(const part of parts){
        const products=matchItems(part)
        const n=part.match(/^\s*(\d{1,5})\s*(?:ш(?:ирхэг)?)?\s*[\p{L}]/u)
        if(products.length!==1||!n||!many(+n[1])||part.match(/\d+/g)?.length!==1)break
        const product=products[0]
        if(!validateCatalog([product])||basket.has(product))break
        basket.set(product,+n[1])
      }
      if(basket.size===matches.length){
        let subtotal=0
        for(const [x,n] of basket)subtotal+=n*(x.bulk&&n>=x.bulk?x.discount:x.price)
        return {...clarification('Барааны дүн '+money(subtotal)+' · Хамтарсан хүргэлтийн үнийг ажилтнаас тодруулна уу.'),subtotal}
      }
    }
  }
  if(matches.length!==1)return clarification('Бараа бүрийн тоо болон хамтарсан хүргэлтийг ажилтнаас тодруулна уу.')
  const s=matches[0],item=s.name
  if(!integer(s.price))return clarification('Үнийг ажилтнаас тодруулна уу.',item)
  const numbers=text.match(/-?\d+/gu)
  if(!numbers)return clarification(item+' · Нэг бүр '+money(s.price)+(s.fee===0||s.free===1?' · Хүргэлт үнэгүй':''),item)
  if(numbers.length!==1||!many(Number(numbers[0])))return clarification('Тоо ширхгээ 1–10,000 хооронд бүхэл тоогоор бичнэ үү.',item)
  const qty=Number(numbers[0])
  if(!validateCatalog([s]))return clarification('Хямдрал болон хүргэлтийн нөхцөлийг ажилтнаас тодруулна уу.',item,qty)
  const subtotal=(s.bulk!=null&&qty>=s.bulk?s.discount:s.price)*qty
  const delivery=s.free!=null&&qty>=s.free?0:s.fee??null
  const total=delivery==null?null:subtotal+delivery
  const reply=item+' · '+qty+' ш · '+money(subtotal)+(delivery==null?
    ' · Хүргэлтийн үнийг ажилтнаас тодруулна уу.':
    ' · Хүргэлт '+(delivery===0?'үнэгүй':money(delivery))+' · Нийт '+money(total))
  return {reply,item,qty,subtotal,delivery,total}
}
