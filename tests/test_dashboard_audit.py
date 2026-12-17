"""Execute the dashboard's actual handlers with a small DOM and delayed local responses."""
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(not shutil.which("node"), reason="Dashboard JS checks require Node.js")
def test_dashboard_branch_switch_permissions_and_stale_conversation():
    source = (Path(__file__).parents[1] / "dashboard.html").read_text(encoding="utf-8")
    script = source.split("<script>")[-1].split("</script>")[0].rsplit("checkAuth();", 1)[0]
    setup = """
const assert = require('node:assert/strict');
const elements = new Map();
function element(id) {
  if (!elements.has(id)) elements.set(id, {
    dataset: {}, classList: {add(){}, remove(){}, toggle(){}}, replaceChildren(){this.innerHTML=''},
    setAttribute(k,v){if(k==='data-role-hidden')this.dataset.roleHidden=v}
  });
  return elements.get(id);
}
let destination;
const document = {addEventListener(){}, querySelectorAll(){return []}, body:{}, getElementById:element};
const window = {addEventListener(){}, location:{pathname:'/',replace(url){destination=url}}};
"""
    checks = """
(async () => {
  currentUser = {role:'client',page_id:'1450070161532129'};
  applyRoleUI(currentUser);
  for (const id of ['settings', 'social', 'links']) {
    assert.equal(canOpenTab(id), false);
    switchTab(id);
    assert.equal(activeTabId,'simulator');
  }
  handlePageSwitch('100799479495809');
  assert.equal(destination, undefined);
  assert.equal(activePageId, currentUser.page_id);
  currentUser = {role:'super_admin'};
  applyRoleUI(currentUser);
  assert.equal(canOpenTab('settings'),true);
  handlePageSwitch('100799479495809','leads');
  assert.equal(destination,'/?branch=100799479495809&tab=leads');
  assert.equal(activePageId,'1450070161532129');
  loadSessions = () => {};
  let unblock;
  global.fetch = url => new Promise(resolve => {
    const response = {ok:true,json:async()=>({messages:[]})};
    if(url.includes('/old/')) unblock = () => resolve(response);
    else resolve(response);
  });
  const old = selectSession('old');
  element('inbox-reply-txt').value = 'old draft';
  await selectSession('new');
  unblock();
  await old;
  assert.equal(element('inbox-user-title').innerText, 'new');
  assert.equal(element('inbox-reply-txt').value,'');
  element('inbox-reply-txt').value = 'unsent';
  global.fetch = async () => {throw Error()};
  showToast = () => {};
  await handleManagerSend({preventDefault(){}});
  assert.equal(element('inbox-reply-txt').disabled,false);
  assert.equal(element('inbox-reply-txt').value,'unsent');
})().catch(e => {console.error(e); process.exitCode=1});
"""
    subprocess.run(
        ["node", "-"], input=setup + script + checks, encoding="utf-8", check=True, timeout=15
    )
