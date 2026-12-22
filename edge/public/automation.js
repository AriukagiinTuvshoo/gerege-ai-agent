'use strict'
const el = id => document.getElementById(id)
let current, dirty = false

async function request(path, body) {
  const options = {cache:'no-store', signal:AbortSignal.timeout(20000)}
  if (body) Object.assign(options, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)})
  const res = await fetch('/api/autopilot'+path, options)
  if (res.status === 401) location.replace('/login')
  if (!res.ok) throw res.status
  return res.json()
}

function feedback(id, message, error = false) {
  el(id).textContent = message
  el(id).classList.toggle('bad', error)
}

function failure(code) {
  return ({
    403:'Энэ тохиргоог удирдах эрхгүй байна.',
    409:'Тохиргоо өөрчлөгдсөн. Шинэчилж дахин шалгана уу.',
    400:'Постын ID болон оруулсан утгаа шалгана уу.',
    422:'Оруулсан утгын хэлбэр эсвэл уртыг шалгана уу.',
    429:'Хүсэлт хэт олон байна. Түр хүлээнэ үү.'
  })[code] || 'Хүсэлт баталгаажаагүй. Холболтоо шалгаад шинэчилнэ үү.'
}

function renderHealth(data) {
  const h = data.health || {}
  const now = Date.now()/1000
  const valid = t => Number.isFinite(t) && t > 0 && t <= now + 60
  const recent = t => valid(t) && now - t < 86400
  const fresh = data.connected && recent(h.checked)
  const date = t => valid(t) ? new Date(t*1000).toLocaleString('mn-MN',{timeZone:'Asia/Ulaanbaatar'}) : 'Мэдээлэл алга'
  const yes = v => v === true || v === 1
  const subscription = v => yes(v) ? 'Бүртгэлтэй' : v === 0 || v === false ? 'Бүртгэлгүй' : 'Тодорхойгүй'
  const status = typeof h.status === 'string' ? h.status : ''
  const token = h.token === false || status.includes('expired') ? 'Эрхээ шинэчилнэ үү'
    : status === 'page_mismatch' ? 'Хуудас зөрсөн'
    : h.token === true ? 'Шалгалтаар хүчинтэй' : 'Баталгаажаагүй'
  const callback = status === 'app_vercel' ? 'Vercel рүү чиглэж байна' : h.callback === 'other' ? 'Тохиргоо зөрсөн'
    : h.callback === 'ready' ? 'Хаяг таарсан' : 'Баталгаажаагүй'
  const rows = [
    ['1 · Facebook хуудас',data.connected ? 'Бүртгэлтэй' : 'Бүртгэлгүй'],
    ['2 · Хандалтын эрх',fresh ? token : 'Дахин шалгах'],
    ['3 · Webhook',fresh ? callback : 'Баталгаажаагүй'],
    ['Messenger',fresh ? subscription(h.messages) : '—'],
    ['Сэтгэгдэл',fresh ? subscription(h.feed) : '—'],
    ['4 · Сүүлийн зурвас',date(h.last_message)],
    ['Сүүлийн сэтгэгдэл',date(h.last_comment)]
  ]
  const detail = el('connection-detail')
  detail.replaceChildren()
  for (const [label, value] of rows) {
    const row = document.createElement('p')
    row.className = 'row'
    const strong = document.createElement('strong')
    strong.textContent = value
    row.append(label, strong)
    detail.append(row)
  }
  const warnings = []
  if (data.trial) warnings.push('Туршилтын горимд зөвхөн зөвшөөрсөн пост үйлчилнэ.')
  if (!data.connected) warnings.push('Эхлээд Facebook хуудсаа холбоно уу.')
  else if (!fresh) warnings.push(valid(h.checked) ? 'Шалгалт 24 цагаас хуучирсан.' : 'Meta шалгалт баталгаажаагүй.')
  else if (status !== 'app_ready' || h.token !== true || h.callback !== 'ready' || !yes(h.messages) || !yes(h.feed)) {
    warnings.push('Meta тохиргоо бүрэн баталгаажаагүй.')
  }
  if (data.connected && !recent(h.last_message)) warnings.push('Сүүлийн 24 цагийн зурвас баталгаажаагүй.')
  if (data.connected && !recent(h.last_comment)) warnings.push('Сүүлийн 24 цагийн сэтгэгдэл баталгаажаагүй.')
  feedback('health-note',warnings.join(' '),warnings.length > 0)
  el('checked').textContent = 'Шалгасан · '+date(h.checked)+' · УБ'
  el('check').disabled = !data.connected
  el('state').textContent = data.draftMode ? 'Ноорог горим · илгээхгүй' : !data.ready ? 'Тохиргоо дутуу' : data.enabled ? 'Автомат хариулт · асаасан' : 'Автомат хариулт · унтраасан'
  for (const key of ['feed','outbound']) el(key).textContent = data[key] ? 'Асаасан' : 'Унтраасан'
}

function renderUsage(data = {}) {
  const u = data ?? {}
  const number = n => Number.isFinite(n) && n >= 0 ? n.toLocaleString('mn-MN',{maximumFractionDigits:2}) : '—'
  const ratio = (value, base, scale = 1) => Number.isFinite(value) && Number.isFinite(base) && base > 0 ? number(value*scale/base) : '—'
  el('volume').textContent = 'Чат '+number(u.conversations)+' · Захиалга '+number(u.orders)
  el('measurements').textContent = 'AI дуудлагын хязгаар '+number(u.aiLimit)+' · Хариулах хугацаа (мс) '+number(u.latencyMs)
  const body = el('usage-rows')
  body.replaceChildren()
  for (const [key,label] of Object.entries({
    accepted:'Илгээсэн',unknown:'Баталгаагүй',failed:'Алдаатай',handoffs:'Операторт шилжсэн',
    duplicateAttempts:'Давтан илгээх оролдлого',aiCalls:'AI дуудлага',rowsRead:'Уншсан мөр',rowsWritten:'Бичсэн мөр'
  })) {
    const row = body.insertRow()
    const values = [label,number(u[key]),ratio(u[key],u.conversations,100),ratio(u[key],u.orders)]
    for (const value of values) row.insertCell().textContent = value
  }
}

el('check').onclick = async () => {
  if (el('reload').disabled) return
  el('reload').disabled = el('check').disabled = el('config').inert = true
  feedback('check-status','Шалгалт хүсэж байна…')
  const previous = current.health?.checked
  try {
    const result = await request('/check',{})
    if (!result.ok) throw Error()
    const data = await request('')
    if (dirty) {
      renderHealth(data)
      renderUsage(data.usage)
    } else render(data)
    const updated = data.health?.checked > (previous || 0)
    feedback('check-status',updated ? 'Шалгалтын дүн шинэчлэгдлээ.' : 'Хүсэлтийг хүлээн авлаа. Түр хүлээгээд «Шинэчлэх» товчийг дарна уу.')
  } catch (code) {
    feedback('check-status',failure(code),true)
  } finally {
    el('reload').disabled = el('config').inert = false
    el('check').disabled = !current.connected
  }
}

function render(data) {
  if (!Array.isArray(data.excluded) || !data.stats || !Number.isInteger(data.revision)) throw Error()
  el('recent').hidden = false
  renderThreads(data.threads)
  feedback('handoff','')
  el('post-results').hidden = !data.posts?.length
  el('post-list').replaceChildren()
  for (const p of data.posts || []) {
    const row = document.createElement('p')
    row.textContent = 'Пост '+p.post+' · Сэтгэгдэл '+p.comments+' · Чат илгээсэн '+p.accepted+' · Шалгах '+(p.failed+p.unknown)
    el('post-list').append(row)
  }
  current = data
  dirty = false
  el('shop').textContent = data.shop
  renderHealth(data)
  el('usage').hidden = false
  renderUsage(data.usage)
  el('catalog').textContent = data.catalogCount+' бараа'
  el('draft-option').hidden = typeof data.draftMode !== 'boolean'
  el('draft').checked = !!data.draftMode
  for (const key of ['accepted','unknown','failed']) el(key).textContent = data.stats[key]
  el('enabled').checked = data.enabled
  el('enabled').disabled = !data.ready && !data.enabled
  el('excluded').value = data.excluded.join('\n')
  el('hint').textContent = data.ready ? 'Өөрчлөлт хадгалсны дараа хэрэгжинэ.' : 'Холболт бэлэн болсны дараа автомат хариултыг асаана уу.'
  el('workspace').hidden = false
  feedback('notice','')
}

async function update(save = false) {
  if (el('reload').disabled) return
  if (!save && dirty && !confirm('Хадгалаагүй өөрчлөлтийг орхиж шинэчлэх үү?')) return
  const output = save ? 'saved' : 'notice'
  const body = save ? {
    enabled:el('enabled').checked && !el('draft').checked,
    draftMode:el('draft').checked,
    excluded:[...new Set(el('excluded').value.split(/[\n,]/).map(s=>s.trim()).filter(Boolean))],
    revision:current.revision
  } : undefined
  if (save && body.enabled && !current.ready) {
    return feedback('saved','Холболт дутуу тул автомат хариултыг унтрааж хадгална уу.',true)
  }
  if (save && (body.excluded.length > 100 || body.excluded.some(id => !/^\d{1,32}(_\d{1,32})?$/.test(id)))) {
    return feedback('saved','100 хүртэлх постын ID оруулна уу. Жишээ нь 12345 эсвэл 12345_67890.',true)
  }
  el('reload').disabled = el('config').inert = true
  feedback('saved','')
  feedback(output, save ? 'Хадгалж байна…' : 'Уншиж байна…')
  try {
    render(await request('', body))
    feedback(output,save ? 'Тохиргоо хадгалагдлаа.' : '')
  } catch (code) {
    feedback(output, failure(code), true)
  } finally {
    el('reload').disabled = el('config').inert = false
  }
}

el('draft').onchange = () => {
  if (el('draft').checked) el('enabled').checked = false
}
el('enabled').onchange = () => {
  if (el('enabled').checked) el('draft').checked = false
}
el('reload').onclick = () => update()
el('config').oninput = () => {dirty = true; feedback('saved','Хадгалаагүй өөрчлөлт байна.')}
el('config').onsubmit = event => {
  event.preventDefault()
  if (el('enabled').checked && !current.enabled && !confirm(current.shop+' салбарын харилцагчдад автоматаар хариу илгээх үү?')) return
  update(true)
}
el('preview').oninput = () => feedback('result','')
el('preview').onsubmit = async event => {
  event.preventDefault()
  const text = el('text').value.trim(), postText = el('post').value.trim()
  if (!text) return feedback('result','Асуултаа бичнэ үү.',true)
  el('preview').inert = true
  feedback('result','Хариуг бэлтгэж байна…')
  try {
    const data = await request('/preview', postText ? {text,postText} : {text})
    const lines = []
    if (data.publicReply) lines.push('Нийтийн хариу\n'+data.publicReply)
    if (data.reply) lines.push('Чатын хариу\n'+data.reply)
    feedback('result', lines.join('\n\n') || 'Энэ асуултад автомат хариу бэлэн биш байна.')
  } catch (code) {
    feedback('result',failure(code),true)
  } finally {
    el('preview').inert = false
  }
}
function renderThreads(threads = []) {
  const list = el('threads')
  list.replaceChildren()
  if (!threads.length) {
    list.textContent = 'Одоогоор харилцан яриа алга.'
    return
  }
  for (const item of threads) {
    const card = document.createElement('article')
    const line = (tag, value) => {
      const node = document.createElement(tag)
      node.textContent = value
      card.append(node)
      return node
    }
    line('b', 'Харилцагч · '+item.sender)
    line('p', item.takeover ? 'Оператор хариуцаж байна' : 'Операторын горим унтраалттай')
    if (item.reason) line('small', 'Шалтгаан · '+item.reason)
    line('p', 'Асуулт · '+(item.text || '—'))
    if (item.reply) line('p', 'Хариу · '+item.reply)
    if (item.draft) line('p', 'Ноорог · Илгээгээгүй · '+item.draft)
    if (item.post) line('small', 'Пост · '+item.post)
    if (item.order_id) line('small', 'Захиалга · '+item.order_id)
    if (item.status) line('small', 'Төлөв · '+item.status)
    const action = line('button', item.takeover ? 'Операторын горимыг дуусгах' : 'Чатыг хариуцаж авах')
    action.onclick = async () => {
      if (el('reload').disabled) return
      if (item.takeover && !confirm('Энэ чатад операторын горимыг дуусгах уу? Автомат хариулт асаалттай бол дараагийн зурвасаас үйлчилнэ.')) return
      el('reload').disabled = list.inert = el('config').inert = true
      feedback('handoff','Өөрчилж байна…')
      let saved = false
      try {
        const result = await request('/thread', {sender:item.sender, takeover:!item.takeover})
        if (!result.ok) throw Error()
        saved = true
        const data = await request('')
        if (dirty) renderThreads(data.threads)
        else render(data)
        feedback('handoff','Чатын тохиргоо шинэчлэгдлээ.')
      } catch (code) {
        if (saved) list.replaceChildren()
        feedback('handoff', saved ? 'Хадгалсан ч жагсаалтыг шинэчилж чадсангүй. Дахин шинэчилнэ үү.' : failure(code), true)
      } finally {
        el('reload').disabled = list.inert = el('config').inert = false
      }
    }
    list.append(card)
  }
}

update()
