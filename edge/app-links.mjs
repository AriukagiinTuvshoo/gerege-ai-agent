const paths=new Set(['/login','/signup','/dashboard','/billing','/admin'])
export default {
 async fetch(req){
  const u=new URL(req.url)
  if(u.origin!=='https://geregechat.com')return new Response(null,{status:404})
  if(!paths.has(u.pathname))return fetch(req)
  if(!['GET','HEAD'].includes(req.method))return new Response(null,{status:405})
  const target=new URL(u.pathname,'https://app.geregechat.com')
  const tab=u.searchParams.get('tab')
  if(tab && /^[a-z-]{1,32}$/.test(tab))target.searchParams.set('tab',tab)
  return new Response(null,{status:302,headers:{Location:target.href,'Cache-Control':'no-store','Referrer-Policy':'no-referrer'}})
 }
}
