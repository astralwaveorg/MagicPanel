// A new SQLite workspace for each preference. Wait for the ordinary publication timer.
const assert = require('node:assert/strict')
const {chromium} = require('playwright')
const yaml = require('js-yaml')
const origin = process.env.STUDIO_QA_ORIGIN, mode = process.env.STUDIO_QA_MODE
if (new URL(origin).hostname !== '127.0.0.1' || !['direct','proxy','split'].includes(mode)) throw Error('Expected local fixture and preference')

;(async () => {
  const browser = await chromium.launch({channel:'chrome'})
  try {
    const p = await browser.newPage({viewport:{width:1366,height:900}})
    const button = name => p.getByRole('button',{name,exact:true}).first()
    const nav = async name => {
      const sub={'订阅地址':'生成订阅','设备管理':'我的配置'}[name];if(sub||name==='设备管理')name='配置管理'
      const menu = p.getByRole('navigation'), target = menu.getByRole('button',{name,exact:true})
      if (!await target.isVisible()) await menu.getByRole('button',{name:'更多功能',exact:true}).click()
      await target.click();if(sub)await button(sub).click()
    }
    const read = async path => {
      const r = await p.request.get(origin+'/api/'+path,{headers:{'X-Studio':'1'}})
      assert.equal(r.status(),200)
      return r.json()
    }
    await p.goto(origin)
    await p.getByLabel('用户名').fill('review')
    await p.getByLabel('密码',{exact:true}).fill(process.env.STUDIO_QA_PASSWORD)
    await button('登录').click()
    await p.getByRole('heading',{name:'配置管理',exact:true}).waitFor()
    await nav('订阅地址')
    await button('Windows').click()
    assert(await button('复制订阅地址').isDisabled())
    assert.equal(await p.locator('a[href*="install-config"]').count(),0)
    assert.equal(await p.getByText('用其他应用打开',{exact:true}).count(),0)
    if (mode==='direct') {
      await nav('分流策略')
      await p.getByLabel('偏好',{exact:true}).selectOption('split')
      await button('添加业务').click()
      const draft=p.getByLabel('业务名称')
      await draft.fill('尚未保存的会议')
      const poll=await p.waitForResponse(r=>r.url()===origin+'/api/state')
      await poll.finished()
      await p.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))))
      assert.equal(await draft.inputValue(),'尚未保存的会议')
    }
    await nav('设备管理')
    await button('接入第一个来源').click()
    await p.getByLabel('上网偏好').selectOption(mode)
    await p.getByLabel('来源名称').fill('Fixture')
    const url = p.getByLabel('订阅地址（HTTPS）')
    const submit = async () => {
      const request = p.waitForRequest(r => r.url()===origin+'/api/edit' && r.method()==='POST')
      await button('接入并检查').click()
      const {data} = (await request).postDataJSON()
      assert.equal(data.mode,mode)
      return data.id
    }
    let failedId
    if (mode==='split') {
      await url.fill('https://source.fixture.invalid/fails')
      failedId = await submit()
      await p.getByRole('alert').filter({hasText:'首次抓取失败'}).waitFor()
      assert.deepEqual((await read('state')).sources.map(s=>s.id),[failedId])
      assert.equal(await p.getByLabel('上网偏好').inputValue(),mode)
    }
    await url.fill('https://source.fixture.invalid/valid')
    const id = await submit()
    if (failedId) assert.equal(id,failedId)
    await url.waitFor({state:'hidden'})
    // Stay on the claim page as publication happens: links must appear without reloading.
    await nav('订阅地址')
    await button('Android').click()
    await p.getByLabel('客户端',{exact:true}).selectOption('flclash')
    const deadline=Date.now()+100000
    let st
    while (true) {
      st=await read('state')
      if (st.pool_count===1 && st.live.revision===st.revision && st.liveIntent.mode===mode) break
      if (Date.now()>deadline) throw Error('Background publish did not finish: '+st.auto.error)
      await new Promise(resolve=>setTimeout(resolve,750))
    }
    assert.deepEqual(st.sources.map(s=>[s.id,s.snapshot_count,!!s.issue]),[[id,1,false]])
    const sub=await read('subscription')
    const tid=sub.deliveryProfiles['platform-android'].adapters.mihomo
    assert.equal(sub.stats[tid].default.state,mode==='direct'?'direct':'ready')
    const link=p.getByRole('link',{name:'导入到 FlClash',exact:true})
    const inner=new URL(await link.getAttribute('href')).searchParams.get('url')
    assert.equal(new URL(inner).origin,origin)
    const r=await p.request.get(inner)
    assert.equal(r.status(),200)
    const cfg=yaml.load(await r.text())
    assert.equal(cfg.rules.at(-1),'MATCH,默认出口')
    assert.deepEqual(cfg.proxies.map(n=>n.name),['Probe'])
    const group=cfg['proxy-groups'].find(g=>g.name==='默认出口')
    assert.deepEqual(group.proxies,mode==='direct'?['DIRECT']:['公共节点','DIRECT'])
    assert.deepEqual(cfg['proxy-groups'].find(g=>g.name==='公共节点').proxies,['Probe'])
    if (mode==='direct') {
      // One platform, two published formats: a Surge-only rule uses a proxy group.
      const post=async (path,body)=>{
        const res=await p.request.post(origin+'/api/'+path,{headers:{'X-Studio':'1',Origin:origin},data:body})
        assert.equal(res.status(),200)
      }
      const edit=async(op,data)=>post('edit',{revision:(await read('state')).revision,op,data})
      await edit('group_save',{template:'platform-ios-stash',name:'专线',type:'select',members:['Probe']})
      await edit('native_rules',{profile:'platform-ios',engine:'surge5',content:'DOMAIN,voice.fixture.test,专线'})
      const state=await read('state')
      await post('release',{revision:state.revision,expected:state.live.id,request:require('node:crypto').randomUUID()})
      await button('iOS').click()
      await p.getByLabel('客户端',{exact:true}).selectOption('surge5')
      await p.getByRole('status').filter({hasText:'仍有 1 条规则明确指向代理'}).waitFor()
      assert(await button('复制订阅地址').isDisabled())
      assert.equal(await p.getByText(/你的偏好是纯直连：这份配置/).count(),0)
      assert.equal(await p.getByRole('link',{name:/导入到 Surge 5/}).count(),0)
      await p.getByText('用其他应用打开',{exact:true}).click()
      const stash=p.getByRole('link',{name:'导入到 Stash',exact:true})
      const u=new URL(await stash.getAttribute('href')).searchParams.get('url')
      assert.equal(new URL(u).searchParams.get('type'),'stash')
      const response=await p.request.get(u)
      assert.equal(response.status(),200)
      assert(!yaml.load(await response.text()).rules.some(rule=>rule.includes('voice.fixture.test')))
    }
    console.log('Chrome onboarding:',mode,'— published preference and Android FlClash inner YAML verified')
  } finally { await browser.close() }
})().catch(e=>{ console.error(e); process.exitCode=1 })
