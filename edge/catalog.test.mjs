import assert from 'node:assert/strict'
import test from 'node:test'
import {parsePost,quoteChat,validateCatalog} from './catalog.mjs'

const post='Модтой багц — 25,000₮\nЗурагтай шоколад — 15,000₮ (5-аас дээш 12,000₮)\nШоколад хүргэлт: 1-2ш 6,000₮ · 2-оос дээш үнэгүй\nVIP Монита багц — 38,000₮ (Хүргэлт үнэгүй)\nУтас: 9900-0000'
test('post separates product rules and holds ambiguous threshold',()=>{
  const {catalog,warnings}=parsePost(post)
  assert.equal(catalog.length,3)
  assert.equal(catalog[0].fee,null)
  assert.equal(catalog[1].fee,6000)
  assert.equal(catalog[1].free,3)
  assert.equal(catalog[2].fee,0)
  assert.equal(warnings[0].code,'ambiguous_bulk_threshold')
  assert.equal(validateCatalog(catalog),null)
  assert.equal(quoteChat(catalog,'5 шоколад').total,null)
  catalog[1].bulk=5
  assert.equal(quoteChat(catalog,'5 шоколад').total,60000)
  catalog[1].bulk=6
  assert.ok(validateCatalog(catalog))
  for(const [n,total] of [[1,21000],[2,36000],[3,45000],[4,60000],[5,75000],[6,72000],[10,120000]]){
    assert.equal(quoteChat(catalog,n+' шоколад').total,total)
  }
  assert.equal(quoteChat(catalog,'шакалад 3 ширхг').total,45000)
  assert.equal(quoteChat(catalog,'6 bolgochii','2sh shokolad').total,72000)
  assert.equal(quoteChat(catalog,'Өө больё 2 л болгоё','6 ш шоколад').total,36000)
  assert.equal(quoteChat(catalog,'1 modtoi bgts').total,null)
  assert.equal(quoteChat(catalog,'0 шоколад').total,null)
  assert.equal(quoteChat(catalog,'2 шоколад 1 монита').total,null)
})
test('emoji, delivery fees and conflicting prices',()=>{
  const {catalog}=parsePost('[🍫](https://example.org/a.png) Зурагтай шоколад — 15,000₮ 🔥 6+ 12,000₮ 🚚 Хүргэлт: 1-2ш 6,000₮ • 3-аас дээш ҮНЭГҮЙ 👑 VIP Монита багц — 38,000₮ 🎁 Хүргэлт ҮНЭГҮЙ')
  assert.equal(catalog.length,2)
  assert.equal(quoteChat(catalog,'shokolad 6').total,72000)
  assert.equal(quoteChat(catalog,'VIP Монита 1').total,38000)
  assert.equal(parsePost('Сүү 5,000₮ биш 3,000₮').catalog[0].price,3000)
  assert.equal(validateCatalog(parsePost('Сүү 5,000₮\nСүү 3,000₮').catalog),null)
  assert.equal(validateCatalog([{name:'Сүү',price:3000,fee:-1}]),null)
})
