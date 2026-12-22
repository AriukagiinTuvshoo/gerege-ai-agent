const reader=document.getElementById('reader')
let stream,facing='environment',timer
function stopCamera(){
  clearTimeout(timer)
  stream?.getTracks().forEach(t=>t.stop())
  stream=null
}
async function startCamera(){
  stopCamera()
  try{
    const detector=new BarcodeDetector()
    const video=document.createElement('video')
    video.muted=true
    video.playsInline=true
    stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:facing}})
    video.srcObject=stream
    reader.replaceChildren(video)
    await video.play()
    const poll=async()=>{
      if(!stream||stream!==video.srcObject)return
      try{
        const [code]=await detector.detect(video)
        if(code?.rawValue&&stream===video.srcObject)await handleScanSuccess(code.rawValue)
      }catch{stopCamera();reader.textContent='Кодыг гараар оруулна уу.';return}
      if(stream===video.srcObject)timer=setTimeout(poll,500)
    }
    poll()
  }catch{
    stopCamera()
    reader.textContent='Камер ашиглах боломжгүй. Баркодыг доор бичнэ үү.'
  }
}
function switchCamera(){
  facing=facing==='environment'?'user':'environment'
  startCamera()
}
async function toggleTorch(){
  const track=stream?.getVideoTracks()[0]
  if(!track?.getCapabilities?.().torch)return alert('Гэрэл дэмжихгүй байна.')
  try{await track.applyConstraints({advanced:[{torch:!isTorchOn}]});isTorchOn=!isTorchOn}
  catch{alert('Гэрлийг өөрчилж чадсангүй.')}
}
window.addEventListener('pagehide',stopCamera)
window.addEventListener('DOMContentLoaded',async()=>{
  const user=await fetch('/api/auth/me').then(r=>r.json()).catch(()=>null)
  if(!user?.authenticated||user.page_id!==pageId){
    reader.textContent='Салбараа шалгаад дахин нэвтэрнэ үү.'
    document.getElementById('manual-code-input').disabled=true
    return
  }
  startCamera()
})
