// QR Model 2, version 4-L, byte mode, one data block, mask 0.
// Only short public HTTPS links are encoded; no third-party requests.
export function qrMatrix(link){
  const bytes=new TextEncoder().encode(link)
  if(bytes.length>78)throw Error('QR холбоос хэт урт байна.')
  const data=[0x40|(bytes.length>>4)]
  let carry=bytes.length&15
  for(const n of bytes){
    data.push((carry<<4)|(n>>4))
    carry=n&15
  }
  data.push(carry<<4)
  for(let i=0;data.length<80;i++)data.push(i%2?17:236)
  // QR's 20 error-correction codewords.
  function mul(x,y){
    let result=0
    while(y){
      if(y&1)result^=x
      y>>=1
      x=x&128?(x<<1)^0x11d:x<<1
    }
    return result
  }
  let poly=[1],factor=1
  for(let n=0;n<20;n++){
    const next=[...poly,0]
    poly.forEach((a,i)=>next[i+1]^=mul(a,factor))
    poly=next
    factor=mul(factor,2)
  }
  const ec=Array(20).fill(0)
  for(const byte of data){
    const lead=ec.shift()^byte
    ec.push(0)
    for(let j=0;j<20;j++)ec[j]^=mul(lead,poly[j+1])
  }
  const stream=data.concat(ec)
  const grid=Array.from({length:33},()=>Array(33).fill(null))
  function square(cx,cy,r){
    for(let y=Math.max(0,cy-r);y<=Math.min(32,cy+r);y++){
      for(let x=Math.max(0,cx-r);x<=Math.min(32,cx+r);x++){
        const distance=Math.max(Math.abs(cx-x),Math.abs(cy-y))
        grid[y][x]=r===4?distance!==2&&distance!==4:distance!==1
      }
    }
  }
  square(3,3,4);square(29,3,4);square(3,29,4);square(26,26,2)
  for(let i=8;i<=24;i++)grid[6][i]=grid[i][6]=i%2===0
  const bit=i=>!!(0x77c4&(1<<i))
  for(let i=0;i<15;i++){
    if(i<=7)grid[i<6?i:i+1][8]=bit(i)
    else grid[8][i===8?7:14-i]=bit(i)
    if(i<8)grid[8][32-i]=bit(i)
    else grid[18+i][8]=bit(i)
  }
  grid[25][8]=true
  let index=0,up=true
  for(let edge=32;edge>0;edge-=2){
    if(edge===6)edge--
    for(let offset=0;offset<33;offset++){
      const y=up?32-offset:offset
      for(let x=edge;x>=edge-1;x--){
        if(grid[y][x]!==null)continue
        const dark=!!(stream[index>>3]&(128>>(index%8)))
        grid[y][x]=dark!==((x+y)%2===0)
        index++
      }
    }
    up=!up
  }
  return grid
}
export function drawQR(canvas,link){
  const matrix=qrMatrix(link)
  const step=16
  canvas.width=canvas.height=41*step
  const ctx=canvas.getContext('2d')
  ctx.fillStyle='#fff'
  ctx.fillRect(0,0,canvas.width,canvas.height)
  ctx.fillStyle='#081634'
  matrix.forEach((row,y)=>row.forEach((dark,x)=>{
    if(dark)ctx.fillRect((x+4)*step,(y+4)*step,step,step)
  }))
}
