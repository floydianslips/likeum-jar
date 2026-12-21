// The Like'um Jar widget. Put this on any page:
//
//   <link rel="stylesheet" href="likeum-jar.css">
//   <div data-likeum-jar="https://example.com/jar.json"
//        data-episode-link="https://example.com/episodes/{number}"></div>
//   <script type="module" src="likeum-jar.js"></script>
//
// data-likeum-jar: where `likeum-jar count` publishes jar.json.
// data-episode-link (optional): a link per episode; {number}, {key} and
// {date} are filled in. Text goes in through textContent only.
import {
  BUBBLE_WORDS,
  normalizeJar, fillFraction, nextMilestone, ummiest, fmt, plural, minuteLabel, speakerName, describeCounts,
  pctLabel, everyLabel, meter, awards, chipperName, coverComment, EVERYDAY_UMS, umsPer100, epLabel,
} from './rules.js'
import { invoiceAmountProblem } from './bolt11-amount.js'

function h(tag, attrs = {}, children = []) {
  const el = document.createElement(tag)
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue
    if (k === 'class') el.className = v
    else if (k === 'text') el.textContent = v
    else el.setAttribute(k, v)
  }
  for (const c of [].concat(children)) {
    if (c == null) continue
    el.appendChild(typeof c === 'string' ? document.createTextNode(c) : c)
  }
  return el
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    const ta = h('textarea', { 'aria-hidden': 'true', style: 'position:fixed;opacity:0' })
    ta.value = text
    document.body.appendChild(ta)
    ta.select()
    let ok = false
    try { ok = document.execCommand('copy') } catch {}
    ta.remove()
    return ok
  }
}

// An invoice from a lightning address (LUD-16 -> LUD-06), straight from the
// browser: wallets' LNURL endpoints allow cross-origin requests.
export async function lnurlInvoice(address, msat, comment) {
  const [user, domain] = String(address).trim().split('@')
  if (!user || !domain || /[/?#]/.test(domain)) throw new Error('not a lightning address')
  const meta = await (await fetch(`https://${domain}/.well-known/lnurlp/${encodeURIComponent(user)}`)).json()
  if (meta.tag !== 'payRequest' || !meta.callback) throw new Error('the jar does not take payments')
  if (msat < Number(meta.minSendable || 0) || msat > Number(meta.maxSendable || 0)) throw new Error('the jar does not take that amount')
  const cb = new URL(meta.callback)
  if (cb.protocol !== 'https:') throw new Error('the jar answered over plain http')
  cb.searchParams.set('amount', String(msat))
  const allowed = Number(meta.commentAllowed || 0)
  if (comment && allowed > 0) cb.searchParams.set('comment', comment.slice(0, allowed))
  const res = await (await fetch(cb)).json()
  if (typeof res.pr !== 'string') throw new Error(res.reason || 'the jar sent no invoice')
  return res.pr
}

const TEMPLATE = `<section class="lj">
  <h2 class="lj-title">The Like’um Jar<span class="lj-title-show"> · <span data-part="show">the show</span></span></h2>
  <p class="lj-sub">A swear jar for filler words. Every time someone on the show says “um”, “uh”, or “like” where it means nothing, <span data-part="rate">a few sats</span> go in the jar.</p>
    <div class="lj-hero">
      <div class="lj-jar-wrap" data-part="jar-wrap">
      <div class="lj-bubbles" data-part="bubbles" aria-hidden="true"></div>
      <svg class="lj-jar" data-part="figure" viewBox="0 0 200 240" role="img" aria-label="An empty jar">
        <defs>
          <clipPath id="lj-body-@N@">
            <path d="M60 62c-5 9-25 17-27.5 47.5L31 199c-.5 22 17.5 29.5 69.5 29.8 51.7-.3 69.2-7.5 68.8-29.3l-1.6-90c-2.2-30.5-21.7-38.5-26.7-47.5z"/>
          </clipPath>
        </defs>
        <g clip-path="url(#lj-body-@N@)">
          <rect class="lj-glass" x="0" y="0" width="200" height="240"/>
          <rect class="lj-sats" data-part="fill" x="0" y="226" width="200" height="240"/>
          <path class="lj-sats" data-part="surface" style="display:none" d="M0 226c18-6 30 5 48 0s30-6 48 0 30 5 52 0 32-5 52 0v14H0z"/>
          <path class="lj-cut" d="M46 118c-2 22-1 50 1 74M56 104c-2 10-2 18-1 26"/>
        </g>
        <path class="lj-outline" d="M60 62c-5 9-25 17-27.5 47.5L31 199c-.5 22 17.5 29.5 69.5 29.8 51.7-.3 69.2-7.5 68.8-29.3l-1.6-90c-2.2-30.5-21.7-38.5-26.7-47.5z"/>
        <path class="lj-lid" d="M52 34.5l96.5-1.8 1.6 18.2-1.4 11.4-95.6 1.2-1.9-11.6z"/>
        <path class="lj-lid-cut" d="M58 44.5c27-1.2 56-1.6 85-.8M57.5 55.5c28 .4 57 .3 85.6-.5"/>
        <path class="lj-label" d="M62.5 136.5l75.8-2.3 1.6 44.6-77.6 1.6z"/>
        <text class="lj-label-text" x="100.5" y="155" text-anchor="middle">LIKE</text>
        <text class="lj-label-text lj-label-small" x="100.5" y="174" text-anchor="middle">’UM</text>
      </svg>
      </div>
      <div class="lj-side">
        <dl class="lj-stats" data-part="stats" aria-live="polite">
          <div class="lj-stat"><dt>Ums</dt><dd><span class="lj-stat-num">…</span></dd></div>
          <div class="lj-stat"><dt>Likes</dt><dd><span class="lj-stat-num">…</span></dd></div>
          <div class="lj-stat"><dt>Words said</dt><dd><span class="lj-stat-num">…</span></dd></div>
          <div class="lj-stat"><dt>Sats in the jar</dt><dd><span class="lj-stat-num">…</span></dd></div>
        </dl>
        <div class="lj-tip" data-part="tip" hidden>
          <h2>Toss a few sats in yourself</h2>
          <p>The jar has its own lightning address. Any wallet that pays a lightning address can add to it.</p>
          <div class="lj-tip-row" data-part="tip-row"></div>
        </div>
      </div>
    </div>

    <div class="lj-meter" data-part="meter" hidden>
      <h2>The Filler-o-meter</h2>
      <div class="lj-meter-top">
        <span class="lj-meter-pct" data-part="meter-pct">–</span>
        <span class="lj-meter-of">of every word said on the show is a filler</span>
      </div>
      <div class="lj-meter-dial" role="img" data-part="meter-dial" aria-label="Filler-o-meter">
        <div class="lj-meter-track">
          <span class="lj-meter-band" style="--from:0;--to:16.67%"></span>
          <span class="lj-meter-band" style="--from:16.67%;--to:33.33%"></span>
          <span class="lj-meter-band" style="--from:33.33%;--to:50%"></span>
          <span class="lj-meter-band" style="--from:50%;--to:75%"></span>
          <span class="lj-meter-band" style="--from:75%;--to:100%"></span>
          <span class="lj-meter-everyday" data-part="meter-everyday" hidden title="Everyday talk: ums and uhs"><span>everyday ums</span></span>
          <span class="lj-meter-needle" data-part="meter-needle"></span>
        </div>
        <div class="lj-meter-scale" aria-hidden="true"><span>0%</span><span>1%</span><span>2%</span><span>3%+</span></div>
      </div>
      <p class="lj-meter-verdict"><span class="lj-meter-label" data-part="meter-label"></span> <span data-part="meter-every"></span></p>
      <p class="lj-meter-vs" data-part="meter-vs" hidden></p>
    </div>

    <div class="lj-compare" data-part="compare" hidden>
      <h2>How <span data-part="show-2">the show</span> stacks up</h2>
      <p class="lj-compare-note">Ums and uhs per 100 words. Every show here was heard the same way: its latest full episodes’ final audio, through the same speech-to-text, counted by the same rules.</p>
      <ul class="lj-hosts-list" data-part="compare-list"></ul>
    </div>

    <div class="lj-awards" data-part="awards" hidden>
      <h2>The Um-my Awards</h2>
      <ul class="lj-award-list" data-part="award-list"></ul>
    </div>

    <div class="lj-words" data-part="words" hidden>
      <h2>The jar by word</h2>
      <ul class="lj-hosts-list" data-part="words-list"></ul>
    </div>

    <div class="lj-hosts" data-part="hosts" hidden>
      <h2>The jar by speaker</h2>
      <p class="lj-tab" data-part="tab" hidden><span data-part="tab-text"></span></p>
      <ul class="lj-hosts-list" data-part="hosts-list"></ul>
    </div>

    <div class="lj-cover" data-part="cover" hidden>
      <h2>Cover someone’s ums</h2>
      <p>Guests don’t pay for their fillers, but you can. Pick whose ums you’re paying for and how much. Your sats go in the jar with their name on them, and you get the credit below.</p>
      <form class="lj-cover-form" data-part="cover-form">
        <label>For <select data-part="cover-who"></select></label>
        <label><input data-part="cover-sats" type="number" min="1" max="1000000" step="1" value="420" inputmode="numeric" /> sats</label>
        <button type="submit" class="lj-cover-go" data-part="cover-go">Get an invoice</button>
      </form>
      <div class="lj-cover-out" data-part="cover-out" aria-live="polite"></div>
      <p class="lj-cover-note">Or boost the show and mention the “um jar” in your message (say whose ums, if you like). That counts too.</p>
    </div>

    <div class="lj-chipped" data-part="chipped" hidden>
      <h2>Chipped in by listeners</h2>
      <p class="lj-chipped-total" data-part="chipped-total"></p>
      <ul class="lj-hosts-list" data-part="chipped-list"></ul>
      <ul class="lj-chipped-recent" data-part="chipped-recent"></ul>
    </div>

    <h2 class="lj-eps-head" data-part="eps-head">Episode by episode</h2>
    <ol class="lj-eps" data-part="eps" aria-live="polite">
      <li class="lj-empty">Counting the ums…</li>
    </ol>
    <p class="lj-note" data-part="note" hidden>Where a transcript doesn’t say who is talking, the fillers go under “Speaker not named”. That happens when two people share an episode and the transcript can’t tell them apart.</p>
    <p class="lj-how">How it works: each episode’s final audio is heard for “um”, “uh” and their long versions, and the transcript is read for filler likes (“it was, like, huge”; never “I like soil” or “looks like a tree”). The jar <span data-part="how-payers">bills the hosts</span>. The filler percentage is fillers out of every word said. <span data-part="updated"></span></p>
  </section>`

let mounted = 0

export function mount(root) {
  if (!root || root.dataset.likeumMounted) return
  root.dataset.likeumMounted = '1'
  const src = root.dataset.likeumJar
  const linkTemplate = root.dataset.episodeLink || ''
  root.classList.add('likeum-jar')
  root.innerHTML = TEMPLATE.replaceAll('@N@', String(++mounted))
  const $ = (part) => root.querySelector(`[data-part="${part}"]`)

  function episodeHref(e) {
    if (!linkTemplate || (/\{number\}/.test(linkTemplate) && e.number == null)) return null
    const url = linkTemplate.replaceAll('{number}', String(e.number ?? '')).replaceAll('{key}', e.episode)
      .replaceAll('{date}', e.date || '')
    return /^https?:\/\//.test(url) || url.startsWith('/') ? url : null
  }

  // The jar's sats as a level: the fill rect rises from the jar's floor.
  const JAR_FLOOR = 226
  const JAR_TOP = 70

  function setFill(sats) {
    const frac = fillFraction(sats)
    const y = JAR_FLOOR - frac * (JAR_FLOOR - JAR_TOP)
    $('fill')?.setAttribute('y', String(y))
    const surface = $('surface')
    if (surface) {
      surface.setAttribute('transform', `translate(0 ${y - JAR_FLOOR})`)
      surface.style.display = frac > 0 ? '' : 'none'
    }
    $('figure')?.setAttribute('aria-label', `A jar holding ${fmt(sats)} sats`)
  }

  function stat(label, value, sub) {
    return h('div', { class: 'lj-stat' }, [
      h('dt', { text: label }),
      h('dd', {}, [h('span', { class: 'lj-stat-num', text: value }), sub ? h('span', { class: 'lj-stat-sub', text: sub }) : null]),
    ])
  }

  function drawStats(j) {
    $('stats').replaceChildren(
      stat('Ums', fmt(j.ums - j.uhs), j.satsPerUm ? `${plural(j.satsPerUm, 'sat')} each` : null),
      stat('Uhs', fmt(j.uhs), j.satsPerUm ? `${plural(j.satsPerUm, 'sat')} each, like an um` : null),
      stat('Likes', fmt(j.likes), j.satsPerLike ? `${plural(j.satsPerLike, 'sat')} each` : null),
      stat('Words said', fmt(j.words), j.pct != null ? `${pctLabel(j.pct)} fillers` : null),
      stat('Sats in the jar', fmt(j.jarSats), j.jarSats ? `next stop: ${fmt(nextMilestone(j.jarSats))}` : null),
    )
  }

  function drawMeter(j) {
    if (j.pct == null) { $('meter').hidden = true; return }
    const m = meter(j.pct)
    $('meter-pct').textContent = pctLabel(j.pct)
    $('meter-needle').style.setProperty('--at', `${(m.at * 100).toFixed(1)}%`)
    $('meter-label').textContent = `${m.label}:`
    $('meter-every').textContent = `${everyLabel(j.ums + j.likes, j.words)}, across ${fmt(j.words)} words.`
    $('meter-dial').setAttribute('aria-label', `Filler-o-meter at ${pctLabel(j.pct)}: ${m.label}`)
    // Compared with everyday talk: ums and uhs only, as the study counted.
    const ours = umsPer100(j.ums, j.words)
    const vs = $('meter-vs')
    if (vs && ours != null) {
      $('meter-everyday').style.setProperty('--at', `${(meter(EVERYDAY_UMS.per100).at * 100).toFixed(1)}%`)
      const word = ours < EVERYDAY_UMS.per100 * 0.9 ? 'less than' : ours > EVERYDAY_UMS.per100 * 1.1 ? 'more than' : 'about as much as'
      vs.replaceChildren(
        `In everyday conversation people say “um” or “uh” about ${EVERYDAY_UMS.per100.toFixed(1)} times in every 100 words (`,
        h('a', { href: EVERYDAY_UMS.url, target: '_blank', rel: 'noopener', text: EVERYDAY_UMS.source }),
        `). On ${j.show || 'this show'} it’s ${ours.toFixed(1)}, so the show ums ${word} the average person.`)
      vs.hidden = false
      $('meter-everyday').hidden = false
    }
    $('meter').hidden = false
  }

  function drawAwards(j) {
    const list = awards(j)
    if (!list.length) { $('awards').hidden = true; return }
    $('award-list').replaceChildren(...list.map((a) => {
      const ep = a.episode && j.episodes.find((e) => e.episode === a.episode)
      const href = ep && episodeHref(ep)
      const who = href
        ? h('a', { class: 'lj-award-who', href, text: a.who })
        : h('span', { class: 'lj-award-who', text: a.who })
      return h('li', { class: `lj-award lj-award-${a.key}` }, [
        h('span', { class: 'lj-award-title', text: a.title }),
        who,
        h('span', { class: 'lj-award-line', text: a.line }),
      ])
    }))
    $('awards').hidden = false
  }

  // The fillers that drop into the jar now and then, and one more for every
  // click on it, taking turns through every word the jar counts.
  // Decoration only: hidden from screen readers and still under
  // prefers-reduced-motion.
  let bubbleTurn = 0
  function dropBubble(word) {
    const box = $('bubbles')
    if (!box) return
    const b = h('span', { class: 'lj-bubble', text: word || BUBBLE_WORDS[bubbleTurn++ % BUBBLE_WORDS.length] })
    // Words vanish at the top of the lid: the bubbles' box ends at the lid's top edge and clips
    // them there, and each lands somewhere across the lid.
    const lid = $('figure')?.querySelector('.lj-lid')?.getBoundingClientRect()
    const at = box.getBoundingClientRect()
    if (lid && lid.width) {
      const lidTop = Math.max(0, lid.top - at.top)
      box.style.height = `${lidTop}px`
      b.style.setProperty('--fall', `${lidTop + 4}px`)
      b.style.setProperty('--x', `${lid.left - at.left + lid.width * (0.25 + Math.random() * 0.5)}px`)
    } else {
      b.style.setProperty('--x', `${35 + Math.random() * 30}%`)
    }
    b.style.setProperty('--tilt', `${Math.round(Math.random() * 30 - 15)}deg`)
    b.addEventListener('animationend', () => b.remove())
    box.appendChild(b)
  }

  function startBubbles() {
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return
    let n = 0
    const timer = setInterval(() => {
      if (document.hidden) return
      dropBubble()
      if (++n > 40) clearInterval(timer)
    }, 2600)
    $('jar-wrap')?.addEventListener('click', () => dropBubble())
  }

  function drawTip(j) {
    const box = $('tip')
    if (!j.address) { box.hidden = true; return }
    const btn = h('button', { type: 'button', class: 'lj-copy', 'aria-label': `Copy ${j.address}` }, 'Copy')
    btn.addEventListener('click', async () => {
      const ok = await copyText(j.address)
      btn.textContent = ok ? 'Copied' : 'Copy failed'
      setTimeout(() => { btn.textContent = 'Copy' }, 1800)
    })
    $('tip-row').replaceChildren(
      h('code', { class: 'lj-address', text: j.address }),
      btn,
      h('a', { class: 'lj-open', href: `lightning:${j.address}`, text: 'Open in wallet' }),
    )
    box.hidden = false
  }

  // One breakdown row: name · bar · count · sats · share.
  function row(name, share, countText, sats, cls = '', sub = null) {
    const bar = h('span', { class: 'lj-bar', 'aria-hidden': 'true' })
    bar.style.setProperty('--w', `${Math.round(share * 100)}%`)
    return h('li', { class: 'lj-host' + (cls ? ' ' + cls : '') }, [
      h('span', { class: 'lj-host-name' }, [name, sub ? h('small', { class: 'lj-host-sub', text: sub }) : null]),
      bar,
      h('span', { class: 'lj-host-ums', text: countText }),
      h('span', { class: 'lj-host-sats', text: `${fmt(sats)} sats` }),
      h('span', { class: 'lj-host-share', text: `${Math.round(share * 100)}%` }),
    ])
  }

  // How the show stacks up against other podcasts, heard the same way.
  function drawCompare(j) {
    const box = $('compare')
    if (!box) return
    if (!j.compare.length) { box.hidden = true; return }
    const top = Math.max(...j.compare.map((r) => r.per100)) || 1
    $('compare-list').replaceChildren(...j.compare.map((r) => {
      const bar = h('span', { class: 'lj-bar', 'aria-hidden': 'true' })
      bar.style.setProperty('--w', `${Math.round((r.per100 / top) * 100)}%`)
      const sub = r.everyday ? 'study average, counted by hand'
        : `${plural(r.episodes, 'episode')} · ${fmt(r.words)} words`
      return h('li', { class: 'lj-host' + (r.ours ? ' is-ours' : r.everyday ? ' is-everyday' : '') }, [
        h('span', { class: 'lj-host-name' }, [r.name, h('small', { class: 'lj-host-sub', text: sub })]),
        bar,
        h('span', { class: 'lj-host-ums', text: r.per100.toFixed(1) }),
        h('span', { class: 'lj-host-sats', text: 'per 100 words' }),
      ])
    }))
    box.hidden = false
  }

  function drawWords(j) {
    const all = j.ums + j.likes
    if (!all) { $('words').hidden = true; return }
    $('words-list').replaceChildren(...j.byWord.map((w) =>
      row(`“${w.word}”`, w.count / all, plural(w.count, 'time'), w.sats)))
    $('words').hidden = false
  }

  function drawHosts(j) {
    if (!j.hosts.length) { $('hosts').hidden = true; return }
    const canCover = !!j.address
    $('hosts-list').replaceChildren(...j.hosts.map((p) => {
      const tab = p.name == null ? null
        : p.pays ? (p.paidIn && !p.left ? `paid up · ${fmt(p.paidIn)} sats in`
          : p.paidIn ? `on the tab · ${fmt(p.paidIn)} of ${fmt(p.sats)} sats paid` : 'on the tab')
          : p.covered ? `on the house · ${fmt(p.covered)} sats covered by listeners`
            : 'on the house'
      const li = row(speakerName(p.name), p.share, describeCounts(p), p.sats,
        [p.name == null ? 'is-unnamed' : '', p.name == null ? '' : p.pays ? 'is-payer' : 'is-free'].filter(Boolean).join(' '),
        [p.role && p.role !== 'Host' ? p.role.toLowerCase() : null, tab,
          p.pct != null ? `${pctLabel(p.pct)} of ${fmt(p.words)} words` : null].filter(Boolean).join(' · ') || null)
      if (canCover && p.name != null) {
        const btn = h('button', { type: 'button', class: 'lj-cover-btn', text: p.pays ? 'Chip in' : 'Cover their ums' })
        btn.addEventListener('click', () => pickCover(p.name, p.pays ? 0 : p.left))
        li.querySelector('.lj-host-name').appendChild(btn)
      }
      return li
    }))
    $('hosts').hidden = false
  }

  // Who pays: the payers' own tab, and what is on the house.
  function drawTab(j) {
    const box = $('tab')
    if (!j.payers.length || !(j.ums + j.likes)) { box.hidden = true; return }
    const names = j.payers.join(' and ')
    const free = { ums: j.ums - j.billed.ums, uhs: j.uhs - j.billed.uhs, likes: j.likes - j.billed.likes }
    const freeSats = free.ums * j.satsPerUm + free.likes * j.satsPerLike
    $('tab-text').replaceChildren(
      h('strong', { text: `${names} agreed to pay ${plural(j.satsPerUm, 'sat')} per filler.` }), ' ',
      `Their tab: ${describeCounts(j.billed)}, or ${fmt(j.billed.sats)} sats.`,
      j.paidSats ? ` So far they’ve paid in ${fmt(j.paidSats)} sats.` : '',
      (free.ums + free.likes) ? ` Everyone else’s ${describeCounts(free)} (${fmt(freeSats)} sats) are on the house, unless a listener covers them.` : '',
    )
    box.hidden = false
  }

  // A listener pays for someone's ums: an invoice from the jar's own lightning
  // address, its comment naming who it covers so the bot credits it to them.
  let coverJar = null
  function pickCover(name, sats) {
    const who = $('cover-who')
    if (who) who.value = name || ''
    if (sats > 0 && $('cover-sats')) $('cover-sats').value = String(Math.min(sats, 1_000_000))
    $('cover-out')?.replaceChildren()
    $('cover')?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    $('cover-sats')?.focus({ preventScroll: true })
  }

  function drawCover(j) {
    const box = $('cover')
    if (!j.address) { box.hidden = true; return }
    coverJar = j
    const who = $('cover-who')
    who.replaceChildren(h('option', { value: '', text: 'The jar in general' }),
      ...j.hosts.filter((p) => p.name != null).map((p) =>
        h('option', { value: p.name, text: `${p.name}${p.pays ? '' : ' (on the house)'}` })))
    const first = j.hosts.find((p) => p.name != null && !p.pays && p.left > 0)
    if (first) { who.value = first.name; $('cover-sats').value = String(Math.min(first.left, 1_000_000)) }
    box.hidden = false
  }

  async function getCoverInvoice(ev) {
    ev.preventDefault()
    const out = $('cover-out')
    const sats = Math.floor(Number($('cover-sats').value))
    if (!coverJar || !Number.isSafeInteger(sats) || sats < 1 || sats > 1_000_000) {
      out.replaceChildren(h('p', { class: 'lj-cover-err', text: 'Pick an amount from 1 to 1,000,000 sats.' }))
      return
    }
    const name = $('cover-who').value || null
    const btn = $('cover-go')
    btn.disabled = true
    out.replaceChildren(h('p', { text: 'Asking the jar for an invoice…' }))
    try {
      const body = { pr: await lnurlInvoice(coverJar.address, sats * 1000, coverComment(name)) }
      const problem = invoiceAmountProblem(body.pr, sats * 1000)
      if (problem) throw new Error(problem)
      const copy = h('button', { type: 'button', class: 'lj-copy', text: 'Copy invoice' })
      copy.addEventListener('click', async () => {
        copy.textContent = (await copyText(body.pr)) ? 'Copied' : 'Copy failed'
        setTimeout(() => { copy.textContent = 'Copy invoice' }, 1800)
      })
      out.replaceChildren(
        h('p', { text: `${fmt(sats)} sats${name ? ` for ${name}’s ums` : ''}. Pay it from any Lightning wallet:` }),
        h('div', { class: 'lj-tip-row' }, [
          h('a', { class: 'lj-open', href: `lightning:${body.pr}`, text: 'Open in wallet' }), copy,
        ]),
        h('code', { class: 'lj-invoice', text: body.pr }),
        h('p', { class: 'lj-cover-note', text: 'It shows up under “Chipped in” the next time the jar is counted.' }),
      )
    } catch (e) {
      out.replaceChildren(h('p', { class: 'lj-cover-err', text: `No invoice: ${e.message || e}` }))
    } finally {
      btn.disabled = false
    }
  }

  // Credit where it's due: who has put sats in for the fillers.
  function drawChipped(j) {
    const box = $('chipped')
    const c = j.chippedIn
    if (!c) { box.hidden = true; return }
    if (!c.totalSats) {
      $('chipped-total').textContent = 'Nobody yet. Be the first: cover someone’s ums above, or boost the show and mention the “um jar”.'
      $('chipped-list').replaceChildren()
      $('chipped-recent').replaceChildren()
      box.hidden = false
      return
    }
    $('chipped-total').replaceChildren(
      h('strong', { text: `${fmt(c.totalSats)} sats` }),
      ` from ${plural(c.people.length, 'listener')}, in ${plural(c.count, 'payment')}. Thank you!`,
    )
    $('chipped-list').replaceChildren(...c.people.map((p) =>
      row(chipperName(p), p.sats / c.totalSats, plural(p.count, 'time'), p.sats, 'is-chipper',
        p.for.length ? `for ${p.for.join(' & ')}` : 'for the jar')))
    $('chipped-recent').replaceChildren(...c.recent.slice(0, 8).filter((r) => r.message).map((r) =>
      h('li', {}, [
        h('span', { class: 'lj-chip-who', text: `${chipperName(r)} · ${fmt(r.sats)} sats${r.date ? ` · ${r.date}` : ''}` }),
        h('q', { text: r.message }),
      ])))
    box.hidden = false
  }

  function drawEpisodes(j) {
    const list = $('eps')
    if (!j.episodes.length) {
      list.replaceChildren(h('li', { class: 'lj-empty', text: 'No episode has a transcript yet. The jar is waiting.' }))
      return
    }
    const top = new Set(ummiest(j.episodes, 1).map((e) => e.episode))
    const max = Math.max(1, ...j.episodes.map((e) => e.fillers))
    list.replaceChildren(...j.episodes.map((e) => {
      // One bar, the ums part and the likes part, against the busiest episode.
      const bar = h('span', { class: 'lj-bar lj-bar-split', 'aria-hidden': 'true' }, [
        h('span', { class: 'lj-bar-um' }), h('span', { class: 'lj-bar-like' }),
      ])
      bar.firstChild.style.width = `${(e.ums / max) * 100}%`
      bar.lastChild.style.width = `${(e.likes / max) * 100}%`
      const meta = []
      if (e.pct != null) meta.push(`${pctLabel(e.pct)} of ${fmt(e.words)} words`)
      if (e.bySpeaker.length) meta.push(e.bySpeaker.map((p) => `${p.name}: ${describeCounts(p)}${p.pct != null ? ` (${pctLabel(p.pct)})` : ''}`).join('; '))
      if (e.paidSats) meta.push(`${fmt(e.paidSats)} sats paid in`)
      else if (e.owedSats) meta.push(`${fmt(e.owedSats)} sats owed`)
      if (e.peak) meta.push(`busiest minute ${minuteLabel(e.peak.minute)} (${e.peak.fillers})`)
      return h('li', { class: 'lj-ep' + (top.has(e.episode) ? ' is-top' : '') }, [
        h(episodeHref(e) ? 'a' : 'span', { class: 'lj-ep-title', href: episodeHref(e) }, [
          h('span', { class: 'lj-ep-num', text: epLabel(e) }),
          h('span', { text: e.title || '' }),
        ]),
        h('div', { class: 'lj-ep-count' }, [bar, h('span', { class: 'lj-ep-ums', text: describeCounts(e) })]),
        meta.length ? h('p', { class: 'lj-ep-meta', text: meta.join(' · ') }) : null,
      ])
    }))
  }

  function drawEmpty() {
    setFill(0)
    $('stats').replaceChildren(stat('Ums', '0'), stat('Uhs', '0'), stat('Likes', '0'), stat('Words said', '0'), stat('Sats in the jar', '0'))
    $('eps').replaceChildren(h('li', { class: 'lj-empty', text: 'The jar opens soon. The first count lands after the next run.' }))
  }

  async function load() {
    let raw
    try {
      const res = await fetch(src, { headers: { Accept: 'application/json' } })
      if (res.status === 404) return drawEmpty()
      if (!res.ok) throw new Error(String(res.status))
      raw = await res.json()
    } catch {
      $('eps').replaceChildren(h('li', { class: 'lj-empty', text: 'Couldn’t reach the jar just now. Try again in a minute.' }))
      return
    }
    const j = normalizeJar(raw)
    setFill(j.jarSats)
    drawStats(j)
    drawMeter(j)
    drawCompare(j)
    drawAwards(j)
    drawTip(j)
    drawWords(j)
    drawTab(j)
    drawHosts(j)
    drawCover(j)
    drawChipped(j)
    drawEpisodes(j)
    $('rate').textContent = j.satsPerUm ? plural(j.satsPerUm, 'sat') : 'a few sats'
    if (j.show) { $('show').textContent = j.show; $('show-2').textContent = j.show }
    $('how-payers').textContent = j.payers.length ? `bills ${j.payers.join(' and ')} for theirs` : 'bills everyone counted'
    $('note').hidden = !j.anyUnnamed
    if (j.generatedAt) {
      const d = new Date(j.generatedAt)
      if (!isNaN(d)) $('updated').textContent = `Counted ${d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })}.`
    }
  }

  $('cover-form')?.addEventListener('submit', getCoverInvoice)
  if (!src) {
    $('eps').replaceChildren(h('li', { class: 'lj-empty', text: 'No data-likeum-jar URL on this element.' }))
    return
  }
  load()
  startBubbles()
}

function mountAll() {
  document.querySelectorAll('[data-likeum-jar]').forEach(mount)
}
if (typeof document !== 'undefined') {
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mountAll)
  else mountAll()
}
