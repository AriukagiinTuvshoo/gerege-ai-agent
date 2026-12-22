const form=document.querySelector('#offer')
const output=document.querySelector('#offer-status')
let data
async function refresh(){
 const r=await fetch('/api/autopilot/offers',{cache:'no-store'})
 if(!r.ok)return
 data=await r.json()
 if(!data.page||!data.products.length)return
 form.hidden=false
 form.elements.product.replaceChildren(...data.products.map(p=>new Option(p,p)))
 document.querySelector('#offer-list').textContent=data.rows.map(o=>o.product+' · '+o.price.toLocaleString('en-US')+'₮ · '+o.post+' · '+(data.revision!==o.revision?'Дахин батлах':Date.now()<o.starts*1000?'Товлосон':Date.now()<o.ends*1000?'Хүчинтэй':'Дууссан')).join('\n')
}
form.onsubmit=async e=>{
 e.preventDefault()
 const b=Object.fromEntries(new FormData(form))
 b.price=Number(b.price)
 if(!b.post.includes('_'))b.post=data.page+'_'+b.post
 b.starts=Math.floor(Date.parse(b.starts)/1000)
 b.ends=Math.floor(Date.parse(b.ends)/1000)
 if(!confirm(b.product+' · '+b.price+'₮ урамшууллыг батлах уу?'))return
 form.inert=true
 try{
   const r=await fetch('/api/autopilot/offers',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({...b,confirmed:true,revision:data.revision})})
   output.textContent=r.ok?'Хадгаллаа.':(await r.json()).detail
   if(r.ok){form.reset();await refresh()}
 }catch{output.textContent='Хадгалсан эсэхийг шинэчилж шалгана уу.'}
 finally{form.inert=false}
}
refresh().catch(()=>{output.textContent='Урамшуулал уншиж чадсангүй.'})
