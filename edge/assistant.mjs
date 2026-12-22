import {aiLimit,increment} from './usage.mjs'
const json=(data,status=200)=>Response.json(data,{status,headers:{'cache-control':'no-store'}})
const defaults={tone:'friendly',emoji:0,enabled:0,revision:0}
export async function assistantSettings(env,shop){
 return await env.DB.prepare('SELECT tone,emoji,enabled,revision FROM assistant_settings WHERE shop_id=?').bind(shop.id).first()||defaults
}
export async function settings(req,env,shop,b){
 const available=!!env.AI && env.ENABLE_AI==='true'
 if(req.method==='GET')return json({...await assistantSettings(env,shop),available})
 if(!['friendly','professional','playful'].includes(b.tone)||typeof b.emoji!=='boolean'||typeof b.enabled!=='boolean'||(b.enabled&&!available)||!Number.isInteger(b.revision))return json({detail:'Тохиргоог шалгана уу.'},422)
 const values=[b.tone,Number(b.emoji),Number(b.enabled),shop.id]
 const r=b.revision===0?
   await env.DB.prepare('INSERT OR IGNORE INTO assistant_settings(tone,emoji,enabled,shop_id) VALUES(?,?,?,?)').bind(...values).run():
   await env.DB.prepare('UPDATE assistant_settings SET tone=?,emoji=?,enabled=?,revision=revision+1 WHERE shop_id=? AND revision=?').bind(...values,b.revision).run()
 if(!r.meta.changes)return json({detail:'Тохиргоо өөрчлөгдсөн байна.'},409)
 return json({...await assistantSettings(env,shop),available})
}
// The model can select a safe response, never authorize an action or set prices.
export async function clarify(env,db,shop,text,consume,trace={}){
 const prefs=await assistantSettings(env,shop)
 const options={
   greeting:prefs.tone==='professional'?'Сайн байна уу. Ямар бараа сонирхож байна вэ?':'Сайн уу! Ямар бараа сонирхож байна вэ?',
   hours:'Ажлын цагийг дэлгүүрийн ажилтнаас лавлаарай.',
   quantity:'Барааны нэр, тоо ширхгээ тодруулна уу.',
   availability:'Бэлэн болох хугацааг ажилтан баталгаажуулна.',
   delivery:'Хүргэлтийн бүсээ тодруулна уу. Орон нутгийн үнийг ажилтан баталгаажуулна.'
 }
 let intent=/^ib$|^сайн|^sain|^hi\b/.test(text)?'greeting':/хэзээ|бэлэн|маргааш/.test(text)?'availability':/ажлын цаг/.test(text)?'hours':'quantity'
 if(env.ENABLE_AI==='true' && env.AI && prefs.enabled && text.length<250 && !/[\d@]/.test(text) && !/https?:|хаяг|утас|регистр/i.test(text) &&
    await increment(db,shop.id,'ai_calls',aiLimit(env))){
    try{
      const label=await classify(env,text)
      if(Object.hasOwn(options,label)){intent=label;trace.model=true}
    }catch{}
 }
 return options[intent]+(prefs.emoji&&intent==='greeting'?' 😊':'')
}

async function classify(env,text){
      const r=await env.AI.run('@cf/meta/llama-3.1-8b-instruct-fast',{messages:[
       {role:'system',content:'Classify the Mongolian shop question into exactly one label: greeting, hours, quantity, availability, delivery. Return only the label.'},
       {role:'user',content:text}
      ],max_tokens:8})
      return r.response.trim().toLowerCase()
}

// Public demo accepts no user prompt and uses one global daily request budget.
export async function sample(env,consume){
 if(!env.AI||env.ENABLE_AI!=='true')return json({available:false},503)
 if(!await consume(env.DB,'demo:fixed-intent',86400,20))return json({available:false},429)
 try{
   const label=await classify(env,'Сайн байна уу?')
   return label==='greeting'?json({available:true,reply:'Сайн уу! Ямар бараа сонирхож байна вэ? 😊'}):json({available:false},503)
 }catch{return json({available:false},503)}
}
