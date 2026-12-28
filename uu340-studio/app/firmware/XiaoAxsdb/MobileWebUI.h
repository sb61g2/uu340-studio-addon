#pragma once
#include <pgmspace.h>

static const char MOBILE_HTML[] PROGMEM = R"HTML(<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="UU340 Hub">
<title>UU340 Mobile Studio</title>
<style>
:root{--bg:#0b1019;--card:#141c2b;--card2:#1c273b;--bdr:#27364f;--txt:#f0f5fc;--mut:#8ba0bd;--grn:#2dd48f;--red:#e53935;--blu:#58a6ff;--amb:#f4c150}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;background:var(--bg);color:var(--txt);font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display",system-ui,sans-serif;padding-bottom:36px}
header{position:sticky;top:0;z-index:10;background:rgba(16,23,36,.95);backdrop-filter:blur(10px);border-bottom:1px solid var(--bdr);padding:12px 16px;display:flex;align-items:center;justify-content:space-between;gap:10px}
.brand{font-weight:800;font-size:17px;display:flex;align-items:center;gap:8px}
.dot{width:10px;height:10px;border-radius:50%;background:#55637a;display:inline-block}
.dot.on{background:var(--grn);box-shadow:0 0 10px var(--grn)}
.hdr-r{display:flex;align-items:center;gap:8px}
.chip{font-size:12px;font-weight:700;padding:6px 10px;border-radius:999px;background:var(--card2);border:1px solid var(--bdr);color:var(--txt);cursor:pointer}
.wrap{max-width:520px;margin:0 auto;padding:14px}
.card{background:var(--card);border:1px solid var(--bdr);border-radius:16px;padding:14px;margin-bottom:14px}
.ctitle{font-size:12px;font-weight:800;text-transform:uppercase;letter-spacing:.6px;color:var(--mut);margin-bottom:10px;display:flex;justify-content:space-between;align-items:center}
.tags{display:flex;gap:8px;overflow-x:auto;padding-bottom:4px}
.tag{flex:0 0 auto;background:var(--card2);border:2px solid var(--bdr);border-radius:12px;padding:8px 12px;cursor:pointer;min-width:96px;text-align:left;color:var(--txt)}
.tag.sel{border-color:var(--grn);background:#0f2e24}
.tag .tid{font-weight:800;font-size:15px}
.tag .tsub{font-size:11px;color:var(--mut);margin-top:2px}
.epd-box{background:#1f2733;border-radius:14px;padding:12px;border:2px solid #314059;display:flex;flex-direction:column;align-items:center}
canvas{width:100%;max-width:424px;aspect-ratio:212/104;background:#fff;border-radius:6px;image-rendering:pixelated;border:2px solid #000}
.tabs{display:grid;grid-template-columns:1fr 1fr;gap:6px;background:var(--bg);padding:4px;border-radius:12px;border:1px solid var(--bdr);margin-bottom:12px}
.tabs button{border:none;background:transparent;color:var(--mut);padding:9px;border-radius:9px;font-size:14px;font-weight:700;cursor:pointer}
.tabs button.on{background:var(--card2);color:#fff}
label{display:block;font-size:12px;color:var(--mut);margin:8px 0 4px;font-weight:600}
input[type=text],input[type=password]{width:100%;padding:11px 12px;border-radius:10px;border:1px solid var(--bdr);background:var(--bg);color:#fff;font-size:15px}
.row{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}
.tgl{flex:1;padding:9px;border-radius:10px;border:1px solid var(--bdr);background:var(--card2);color:var(--txt);font-weight:700;font-size:13px;cursor:pointer;text-align:center}
.tgl.on{border-color:var(--red);background:#3a1417;color:#ffd0d0}
.tgl.inv.on{border-color:var(--blu);background:#142842;color:#cfe5ff}
.btn-send{width:100%;padding:15px;border-radius:14px;border:1px solid var(--grn);background:#178a5d;color:#fff;font-size:17px;font-weight:800;cursor:pointer;margin-top:12px}
.btn-send:disabled{opacity:.5}
.btn-sec{padding:10px 14px;border-radius:10px;border:1px solid var(--bdr);background:var(--card2);color:#fff;font-weight:700;font-size:13px;cursor:pointer}
.prog{margin-top:10px;background:var(--bg);border:1px solid var(--bdr);border-radius:10px;padding:10px 12px;font-size:13px;display:none}
.prog.show{display:block}
.bar{height:8px;background:#1e293b;border-radius:999px;overflow:hidden;margin-top:8px}
.bar i{display:block;height:100%;width:0%;background:var(--grn);transition:width .25s}
.hpins{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin-bottom:10px}
.hpin{background:var(--bg);border:1.5px solid var(--bdr);border-radius:10px;padding:7px 4px;text-align:center}
.hpin.ok{border-color:var(--grn);background:#0f2e24}
.hpin .hd{width:9px;height:9px;border-radius:50%;background:#32415c;margin:0 auto 4px}
.hpin.ok .hd{background:var(--grn);box-shadow:0 0 8px var(--grn)}
.hpin .hl{font-size:11px;font-weight:800}
.hpin .hs{font-size:9.5px;color:var(--mut);margin-top:1px}
.hint{font-size:12px;color:var(--mut);margin-top:8px;line-height:1.4}
.modal{position:fixed;inset:0;background:rgba(0,0,0,.72);display:none;align-items:center;justify-content:center;padding:16px;z-index:30}
.modal.open{display:flex}
.mbox{background:var(--card);border:1px solid var(--bdr);border-radius:18px;padding:18px;width:100%;max-width:400px}
</style>
</head>
<body>
<header>
  <div class="brand"><span class="dot" id="hdot"></span>UU340 Hub</div>
  <div class="hdr-r">
    <button class="chip" id="wchip" onclick="openWifi()">📶 Wi-Fi</button>
  </div>
</header>

<div class="wrap">
  <div class="card">
    <div class="ctitle">
      <span>1 · Hub &amp; Label</span>
      <span id="hubtxt" style="color:var(--mut);text-transform:none;font-weight:600">Checking hub…</span>
    </div>
    <div class="hpins">
      <div class="hpin" id="hp-pwr"><div class="hd"></div><div class="hl">3V3 · B1</div><div class="hs" id="hs-pwr">—</div></div>
      <div class="hpin" id="hp-gnd"><div class="hd"></div><div class="hl">GND · B6</div><div class="hs" id="hs-gnd">—</div></div>
      <div class="hpin" id="hp-rx"><div class="hd"></div><div class="hl">RX · A2</div><div class="hs" id="hs-rx">—</div></div>
      <div class="hpin" id="hp-tx"><div class="hd"></div><div class="hl">TX · A3</div><div class="hs" id="hs-tx">—</div></div>
    </div>
    <div class="tags" id="taglist"></div>
    <div class="row" style="margin-top:8px">
      <button class="btn-sec" style="flex:1" onclick="addCustomTag()">+ Tag ID</button>
      <button class="btn-sec" onclick="pingHub()">↻ Ping Hub</button>
    </div>
  </div>

  <div class="card">
    <div class="ctitle"><span>2 · Preview (2.2" BWR)</span><span id="seltag">Tag #0100</span></div>
    <div class="epd-box">
      <canvas id="cv" width="212" height="104"></canvas>
    </div>

    <div class="tabs" style="margin-top:12px">
      <button id="tb-txt" class="on" onclick="setTab('txt')">✏️ Text</button>
      <button id="tb-img" onclick="setTab('img')">📷 Photo</button>
    </div>

    <div id="p-txt">
      <label>Red Top Banner (optional)</label>
      <input type="text" id="in-ban" value="GARAGE" placeholder="e.g. SALE, KITCHEN, OFFICE" oninput="render()">
      <label>Headline</label>
      <input type="text" id="in-big" value="UU340 Ready" placeholder="Big bold text" oninput="render()">
      <label>Subtitle</label>
      <input type="text" id="in-sub" value="US 915 MHz · Wireless" placeholder="Smaller line" oninput="render()">
      <div class="row">
        <button class="tgl" id="tg-red" onclick="tog('red')">Red Headline</button>
        <button class="tgl inv" id="tg-inv" onclick="tog('inv')">Dark Card</button>
      </div>
    </div>

    <div id="p-img" style="display:none">
      <label>Pick a photo or take one</label>
      <input type="file" id="in-file" accept="image/*" style="width:100%;color:var(--txt);padding:8px 0" onchange="loadImg(event)">
      <div class="row">
        <button class="tgl on" id="tg-dith" onclick="tog('dith')">3-Color Dither</button>
        <button class="btn-sec" onclick="render()">Re-fit</button>
      </div>
    </div>

    <button class="btn-send" id="btn-send" onclick="sendLabel()">📡 Send to Label</button>
    <div class="prog" id="prog">
      <div id="ptxt">Queued…</div>
      <div class="bar"><i id="pbar"></i></div>
    </div>
    <div class="hint">Tip: Tap your iPhone to the label's NFC side to wake it in &lt;1 s, or let it check in automatically.</div>
  </div>
</div>

<div class="modal" id="wmodal" onclick="if(event.target===this)closeWifi()">
  <div class="mbox">
    <div class="ctitle"><span>Wi-Fi &amp; Mac Wireless Link</span><button class="chip" onclick="closeWifi()">✕</button></div>
    <div id="winfo" style="font-size:12.5px;color:var(--mut);margin-bottom:10px;line-height:1.5"></div>
    <label>Home Wi-Fi Name (SSID)</label>
    <input type="text" id="w-ssid" placeholder="Your Wi-Fi network">
    <label>Password</label>
    <input type="password" id="w-pass" placeholder="Wi-Fi password">
    <div class="row">
      <button class="btn-send" style="margin-top:6px;padding:11px;font-size:14px" onclick="saveWifi()">Save &amp; Connect</button>
    </div>
    <div class="hint" id="wmsg"></div>
  </div>
</div>

<script>
const cv = document.getElementById('cv');
const ctx = cv.getContext('2d', {willReadFrequently:true});
let tab = 'txt', opts = {red:false, inv:false, dith:true}, imgObj = null;
let selTag = localStorage.getItem('uu340_tag') || '0100';
let customTags = JSON.parse(localStorage.getItem('uu340_custom') || '["0100"]');
let liveStatus = {};

function setTab(t){
  tab = t;
  document.getElementById('tb-txt').classList.toggle('on', t==='txt');
  document.getElementById('tb-img').classList.toggle('on', t==='img');
  document.getElementById('p-txt').style.display = t==='txt' ? 'block' : 'none';
  document.getElementById('p-img').style.display = t==='img' ? 'block' : 'none';
  render();
}
function tog(k){
  opts[k] = !opts[k];
  document.getElementById('tg-'+k).classList.toggle('on', opts[k]);
  render();
}
function loadImg(e){
  const f = e.target.files[0]; if(!f) return;
  const r = new FileReader();
  r.onload = () => { const im = new Image(); im.onload = () => { imgObj = im; render(); }; im.src = r.result; };
  r.readAsDataURL(f);
}

function quantizeCanvas(dither){
  const im = ctx.getImageData(0, 0, 212, 104);
  const d = im.data;
  const W = 212, H = 104;
  const pal = [[255,255,255],[0,0,0],[225,20,20]];
  const rf = new Float32Array(W*H), gf = new Float32Array(W*H), bf = new Float32Array(W*H);
  for(let i=0;i<W*H;i++){ rf[i]=d[i*4]; gf[i]=d[i*4+1]; bf[i]=d[i*4+2]; }
  for(let y=0;y<H;y++){
    for(let x=0;x<W;x++){
      const i = y*W+x;
      let r=rf[i], g=gf[i], b=bf[i], k=0;
      if(!dither){
        const lum = 0.3*r + 0.6*g + 0.1*b;
        if(r > 120 && r > g + 45 && r > b + 45) k = 2;
        else if(lum < 125) k = 1;
        else k = 0;
      } else {
        let best = 1e9;
        for(let p=0;p<3;p++){
          const dr=r-pal[p][0], dg=g-pal[p][1], db=b-pal[p][2];
          const dist = dr*dr + dg*dg + db*db;
          if(dist < best){ best = dist; k = p; }
        }
        const er=r-pal[k][0], eg=g-pal[k][1], eb=b-pal[k][2];
        const add=(nx,ny,w)=>{ if(nx>=0&&nx<W&&ny>=0&&ny<H){ const j=ny*W+nx; rf[j]+=er*w; gf[j]+=eg*w; bf[j]+=eb*w; } };
        add(x+1,y,7/16); add(x-1,y+1,3/16); add(x,y+1,5/16); add(x+1,y+1,1/16);
      }
      d[i*4]=pal[k][0]; d[i*4+1]=pal[k][1]; d[i*4+2]=pal[k][2]; d[i*4+3]=255;
    }
  }
  ctx.putImageData(im, 0, 0);
}

function render(){
  ctx.fillStyle = opts.inv ? '#000' : '#fff';
  ctx.fillRect(0, 0, 212, 104);
  if(tab === 'img' && imgObj){
    const sc = Math.max(212 / imgObj.width, 104 / imgObj.height);
    const w = imgObj.width * sc, h = imgObj.height * sc;
    ctx.drawImage(imgObj, (212 - w)/2, (104 - h)/2, w, h);
    quantizeCanvas(opts.dith);
    return;
  }
  const ban = document.getElementById('in-ban').value.trim();
  const big = document.getElementById('in-big').value.trim() || ' ';
  const sub = document.getElementById('in-sub').value.trim();
  let yTop = 0;
  if(ban){
    ctx.fillStyle = '#e11414';
    ctx.fillRect(0, 0, 212, 26);
    ctx.fillStyle = '#fff';
    ctx.font = 'bold 14px -apple-system,sans-serif';
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(ban.toUpperCase(), 106, 14, 200);
    yTop = 26;
  }
  const midY = yTop + (104 - yTop) * (sub ? 0.42 : 0.52);
  ctx.fillStyle = opts.red ? '#e11414' : (opts.inv ? '#fff' : '#000');
  let fs = 30;
  ctx.font = '900 ' + fs + 'px -apple-system,sans-serif';
  while(fs > 14 && ctx.measureText(big).width > 198){ fs -= 2; ctx.font = '900 ' + fs + 'px -apple-system,sans-serif'; }
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  ctx.fillText(big, 106, midY, 200);
  if(sub){
    ctx.fillStyle = opts.inv ? '#fff' : '#000';
    ctx.font = '600 13px -apple-system,sans-serif';
    ctx.fillText(sub, 106, yTop + (104 - yTop) * 0.78, 200);
  }
  quantizeCanvas(false);
}

function encodePlanesB64(){
  // Rotate 212x104 landscape 90 deg clockwise -> 104x212 upright panel:
  // px = 103 - sy, py = sx. Two 1-bit planes (2756 bytes each), bit 0 = ink.
  const im = ctx.getImageData(0, 0, 212, 104).data;
  const out = new Uint8Array(5512);
  out.fill(0xFF);
  for(let sy=0; sy<104; sy++){
    for(let sx=0; sx<212; sx++){
      const o = (sy*212 + sx)*4;
      const r = im[o], g = im[o+1], b = im[o+2];
      const px = 103 - sy, py = sx;
      const idx = (py*104 + px) >> 3;
      const mask = 0x80 >> (px & 7);
      if(r > 150 && g < 80 && b < 80) out[2756 + idx] &= ~mask;
      else if(r < 80 && g < 80 && b < 80) out[idx] &= ~mask;
    }
  }
  let bin = '';
  for(let i=0; i<out.length; i++) bin += String.fromCharCode(out[i]);
  return btoa(bin);
}

function selectTag(id){
  selTag = id.toLowerCase();
  localStorage.setItem('uu340_tag', selTag);
  document.getElementById('seltag').textContent = 'Tag #' + selTag.toUpperCase();
  drawTags();
}
function addCustomTag(){
  const v = prompt('Enter 4-hex Tag ID (e.g. 0100):', selTag);
  if(!v) return;
  const clean = v.trim().toLowerCase();
  if(!/^[0-9a-f]{4}$/.test(clean)){ alert('Use 4 hex digits like 0100'); return; }
  if(!customTags.includes(clean)){ customTags.push(clean); localStorage.setItem('uu340_custom', JSON.stringify(customTags)); }
  selectTag(clean);
}
function drawTags(){
  const box = document.getElementById('taglist');
  const seen = {};
  (liveStatus.tags || []).forEach(t => seen[t.id] = t);
  const ids = [...new Set([...(liveStatus.tags || []).map(t=>t.id), ...customTags])];
  box.innerHTML = '';
  for(const id of ids){
    const t = seen[id];
    const b = document.createElement('button');
    b.className = 'tag' + (id===selTag ? ' sel' : '');
    b.onclick = () => selectTag(id);
    b.innerHTML = `<div class="tid">#${id.toUpperCase()}</div><div class="tsub">${t ? (t.rssi + ' dBm · ' + t.age + 's') : 'Waiting…'}</div>`;
    box.appendChild(b);
  }
}

async function sendLabel(){
  const btn = document.getElementById('btn-send');
  btn.disabled = true;
  const b64 = encodePlanesB64();
  try{
    const r = await fetch('/api/queue?tag=' + encodeURIComponent(selTag), {method:'POST', body:b64});
    const j = await r.json();
    document.getElementById('prog').classList.add('show');
    document.getElementById('ptxt').textContent = j.msg || 'Queued! Tap NFC or wait for check-in…';
    document.getElementById('pbar').style.width = '5%';
  }catch(e){
    alert('Send error: ' + e);
  }finally{
    btn.disabled = false;
  }
}

async function pingHub(){
  await fetch('/api/ping', {method:'POST'});
  setTimeout(poll, 300);
}

function openWifi(){
  document.getElementById('wmodal').classList.add('open');
  document.getElementById('w-ssid').value = liveStatus.wifiSsid || '';
  document.getElementById('wmsg').textContent = '';
}
function closeWifi(){ document.getElementById('wmodal').classList.remove('open'); }
async function saveWifi(){
  const s = document.getElementById('w-ssid').value.trim();
  const p = document.getElementById('w-pass').value;
  document.getElementById('wmsg').textContent = 'Saving & connecting…';
  const r = await fetch('/api/wifi', {method:'POST', headers:{'Content-Type':'application/x-www-form-urlencoded'},
    body:'ssid='+encodeURIComponent(s)+'&pass='+encodeURIComponent(p)});
  const j = await r.json();
  document.getElementById('wmsg').textContent = j.msg || 'Saved!';
}

async function poll(){
  try{
    const d = await (await fetch('/api/status', {cache:'no-store'})).json();
    liveStatus = d;
    document.getElementById('hdot').className = 'dot' + (d.hubOnline ? ' on' : '');
    let ht = d.hubOnline ? 'Galileo Online · US 915 MHz' : 'Waiting for Galileo Hub (D5/D6)';
    if(d.mode === 'usb-bridge') ht = 'USB Bridge Active (Mac)';
    if(d.mode === 'tcp-bridge') ht = 'Wireless Mac Bridge Active';
    document.getElementById('hubtxt').textContent = ht;
    document.getElementById('wchip').textContent = d.staIp ? ('📶 ' + d.staIp) : '📶 UU340-Hub';
    document.getElementById('winfo').innerHTML =
      `Home Wi-Fi: <b>${d.staIp || 'Not connected'}</b> (${d.mdns})<br>` +
      `Direct Hotspot: <b>UU340-Hub</b> · <b>192.168.4.1</b><br>` +
      `Mac Wireless TCP: <b>${(d.staIp || d.apIp)}:3400</b>`;
    if(d.hubPins){
      const hp = d.hubPins;
      document.getElementById('hp-pwr').className = 'hpin' + (hp.pwr ? ' ok' : '');
      document.getElementById('hs-pwr').textContent = hp.pwr ? '3.3V ✓' : 'Open';
      document.getElementById('hp-gnd').className = 'hpin' + (hp.gnd ? ' ok' : '');
      document.getElementById('hs-gnd').textContent = hp.gnd ? 'OK ✓' : 'Open';
      document.getElementById('hp-rx').className = 'hpin' + (hp.rx ? ' ok' : '');
      document.getElementById('hs-rx').textContent = hp.pong ? ('PONG ' + hp.rttMs + 'ms') : (hp.rx ? ((hp.d5Mv/1000).toFixed(2)+'V ✓') : ((hp.d5Mv/1000).toFixed(2)+'V'));
      document.getElementById('hp-tx').className = 'hpin' + (hp.tx ? ' ok' : '');
      document.getElementById('hs-tx').textContent = hp.pong ? 'PONG ✓' : (hp.tx ? 'HIGH ✓' : (hp.d6Hi + '/10'));
    }
    drawTags();
    if(d.push && d.push.state && d.push.state !== 'idle'){
      document.getElementById('prog').classList.add('show');
      document.getElementById('ptxt').textContent = d.push.msg;
      document.getElementById('pbar').style.width = (d.push.pct || 0) + '%';
    }
  }catch(e){}
}

document.getElementById('seltag').textContent = 'Tag #' + selTag.toUpperCase();
render();
poll();
setInterval(poll, 1200);
</script>
</body>
</html>)HTML";
