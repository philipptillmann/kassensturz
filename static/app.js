const $=id=>document.getElementById(id), euro=n=>new Intl.NumberFormat(I18n.locale,{style:'currency',currency:'EUR'}).format(n/100);
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let csrf='',receiptImage=null,removeReceipt=false;
let dataset=sessionStorage.getItem('kassensturz-dataset')==='demo'?'demo':'private', pending=0;
$('dataset').value=dataset;
let state={transactions:[],categories:[]}, editing=null, csvText='', currentView='overview';
const today=()=>{const d=new Date();return I18n.tpl`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`};
$('month').value=today().slice(0,7);
async function api(path,data,extraHeaders={}){
  pending++;$('dataset').disabled=true;
  try {
    const r=await fetch('/api/'+path+'?dataset='+encodeURIComponent(dataset),data===undefined?{}:{method:'POST',headers:{'Content-Type':data instanceof Blob?'application/zip':'application/json','X-CSRF-Token':csrf,...extraHeaders},body:data instanceof Blob?data:JSON.stringify(data)});
    if(r.status===401){window.location.replace('/login');throw Error(I18n.t('Bitte anmelden.'))}
    if(!r.ok){let msg=I18n.t('Anfrage fehlgeschlagen.');try{msg=(await r.json()).error}catch{}throw Error(msg)}
    return await r.json();
  } finally {pending--;$('dataset').disabled=pending>0}
}
$('dataset').onchange=async()=>{
  if(FinTSView.busy()||pending||$('editor').open||$('importDialog').open||$('groupDialog').open||document.getElementById('wealthDialog')){$('dataset').value=dataset;notice(I18n.t('Bitte den aktuellen Vorgang zuerst abschließen oder schließen.'));return}
  const previous=dataset;dataset=$('dataset').value;document.querySelector('main').inert=true;
  try{await refresh();sessionStorage.setItem('kassensturz-dataset',dataset);editing=null;csvText='';editPayment();$('search').value='';$('csv').value='';render();notice(dataset==='demo'?I18n.t('Datensatz: Demo.'):I18n.t('Datensatz: Privat.'))}catch(e){dataset=previous;$('dataset').value=dataset;notice(e.message)}finally{document.querySelector('main').inert=false}
};

function notice(s){$('notice').textContent=s}
async function refresh(){state=await api('data');render()}
function options(selected){selected=selected||state.default_category||'Unkategorisiert';return state.categories.map(c=>I18n.tpl`<option ${c===selected?'selected':''}>${esc(c)}</option>`).join('')}
function monthTransactions(){return KassensturzReports.monthView(state.transactions,$('month').value,$('costMode').value==='effective',state.accounts||[])}
function render(){contributionEntries=new Map(state.transactions.map(tx=>[tx.id,tx]));$('backupExport').href='/api/backup?dataset='+encodeURIComponent(dataset);$('export').href='/api/export?dataset='+encodeURIComponent(dataset);$('export').download='kassensturz-'+dataset+'.csv';const query=$('search').value.toLocaleLowerCase();const all=monthTransactions();const filtered=all.filter(t=>JSON.stringify([t.merchant,t.category,t.items,t.group_name,t.payment_method,t.notes,t.members]).toLocaleLowerCase().includes(query));
$('effectiveHint').hidden=$('costMode').value!=='effective'||!['overview','transactions'].includes(currentView);
$('totalLabel').textContent=$('costMode').value==='effective'?I18n.t('Effektive Ausgaben im Monat'):I18n.t('Ausgaben im Monat');$('totalHint').textContent=$('costMode').value==='effective'?I18n.t('Gruppen nach Abzug ihrer Beiträge'):I18n.t('Positive Ausgaben vor Gutschriften');
$('total').textContent=euro(all.reduce((n,t)=>n+Math.max(t.amount,0),0));$('credits').textContent=euro(all.reduce((n,t)=>n+(t.kind==='income'?0:Math.max(-t.amount,0)),0));$('incomeTotal').textContent=euro(all.reduce((n,t)=>n+(t.kind==='income'?Math.max(-t.amount,0):0),0));$('uncat').textContent=all.filter(t=>t.items.length?t.items.some(i=>i.category===(state.default_category||'Unkategorisiert')):t.category===(state.default_category||'Unkategorisiert')).length;
const cats=Object.create(null);all.filter(t=>t.kind!=='income').forEach(t=>(t.items.length?t.items:[t]).forEach(i=>{if(i.amount>0)cats[i.category]=(cats[i.category]||0)+i.amount}));const entries=Object.entries(cats).sort((a,b)=>b[1]-a[1]);const max=Math.max(...Object.values(cats),1);
$('chart').innerHTML=entries.length?entries.map(([c,n],i)=>I18n.tpl`<div class="categoryrow"><div class="categoryline"><span>${esc(c)}</span><b>${euro(n)}</b></div><div class="bar"><span class="c${i%5}" data-width="${n/max*100}"></span></div></div>`).join(''):I18n.t('<p class="empty">Keine Ausgaben in diesem Monat.</p>');
// Dynamische Breiten per CSSOM, ohne Inline-Skripte.
document.querySelectorAll('[data-width]').forEach(e=>e.style.width=e.dataset.width+'%');
$('rows').innerHTML=filtered.map(t=>I18n.tpl`<tr data-id="${esc(t.id)}" tabindex="0" role="button" aria-label="${esc(t.merchant)} ${t.members?I18n.t('anzeigen'):I18n.t('bearbeiten')}"><td><div class="merchant">${esc(t.merchant)}${t.internal_transfer?I18n.t(' <span class="group-tag">Umbuchung</span>'):''}${t.has_receipt?I18n.t(' <span class="receipt-indicator" aria-label="Beleg vorhanden">▧</span>'):''}</div>${t.personal_share_bp!=null&&t.personal_share_bp!==10000?I18n.tpl`<div class="payment-tag">Eigener Anteil: ${t.personal_share_bp/100} %</div>`:''}${contributionNotes(t)?I18n.tpl`<div class="entry-note">${esc(contributionNotes(t))}</div>`:''}${t.notes?I18n.tpl`<div class="entry-note">${esc(t.notes.length>140?t.notes.slice(0,140)+'…':t.notes)}</div>`:''}${!t.members&&t.payment_method?I18n.tpl`<div class="payment-tag">${esc(t.payment_method)}</div>`:''}${t.group_name?I18n.tpl`<div class="group-tag">${t.members?I18n.tpl`${t.members.length} Buchungen · effektiv`:esc(t.group_name)}</div>`:''}<div class="mobile-category">${t.items.length?I18n.tpl`${t.items.length} Positionen`:esc(t.category)}</div></td><td>${I18n.date(t.date)}</td><td><span class="tag">${t.items.length?I18n.tpl`${t.items.length} Positionen · aufgeteilt`:esc(t.category)}</span></td><td class="right">${t.kind==='income'?'＋'+euro(-t.amount):euro(t.amount)}</td></tr>`).join('');
$('empty').hidden=filtered.length>0;$('count').textContent=all.length;$('categories').innerHTML=state.categories.map(c=>I18n.tpl`<button type="button" data-category="${esc(c)}" aria-label="${esc(c)} umbenennen">${esc(c)} <span aria-hidden="true">✎</span></button>`).join('');$('categories').querySelectorAll('[data-category]').forEach(button=>button.onclick=()=>renameCategory(button.dataset.category));
renderAccounts();renderGraphs();renderWealth(state.wealth);if(currentView==='banking')FinTSView.load();
$('rows').querySelectorAll('tr').forEach(row=>{row.onclick=()=>{const tx=all.find(t=>String(t.id)===row.dataset.id);if(tx.members)openGroup(tx);else openEditor(state.transactions.find(original=>original.id===(tx.source_id??tx.id)))};row.onkeydown=e=>{if(e.key==='Enter')row.click()}})
}
function view(name){currentView=name;$('add').hidden=name==='banking';$('banking').hidden=name!=='banking';if(name==='banking')FinTSView.load();$('add').textContent=name==='wealth'?I18n.t('Vermögenswert anlegen'):I18n.t('Neue Buchung');document.querySelector('.subline').hidden=['settings','graphs','wealth','banking'].includes(name);$('overview').hidden=name!=='overview';$('ledger').hidden=!['overview','transactions'].includes(name);$('wealth').hidden=name!=='wealth';$('settings').hidden=name!=='settings';$('graphs').hidden=name!=='graphs';$('title').textContent={overview:I18n.t('Übersicht'),transactions:I18n.t('Buchungen'),settings:I18n.t('Einstellungen'),graphs:I18n.t('Diagramme'),wealth:I18n.t('Vermögen'),banking:I18n.t('Bankabrufe')}[name];document.querySelectorAll('[data-view]').forEach(b=>b.classList.toggle('active',b.dataset.view===name));$('effectiveHint').hidden=$('costMode').value!=='effective'||!['overview','transactions'].includes(name);if(name==='graphs')renderGraphs()}

document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>view(b.dataset.view));$('month').onchange=render;$('costMode').onchange=render;$('search').oninput=render;
let contributionEntries=new Map();
function contributionNote(tx){const diff=KassensturzReports.contributionDifference(tx);if(diff==null)return '';const received=-(tx.original_amount??tx.amount);return I18n.tpl`Vereinbart: ${euro(tx.expected_contribution)} · Eingegangen: ${euro(received)} · ${diff>0?'Überzahlung / Abweichung: '+euro(diff)+' zu viel':diff<0?euro(-diff)+' fehlen':I18n.t('Betrag stimmt')}`}
function contributionNotes(row){const ids=[...new Set((row.members||[row]).map(x=>x.source_id??x.id))];return ids.map(id=>contributionEntries.get(id)).filter(Boolean).map(tx=>contributionNote(tx)).filter(Boolean).join(' · ')}
function updateContribution(){const credit=$('transactionKind').value==='expense'&&parseAmount($('amount').value)<0;$('expectedContributionLabel').hidden=!credit;$('expectedContribution').disabled=!credit;const raw=$('expectedContribution').value;$('contributionPreview').textContent=credit&&raw.trim()&&Number.isFinite(parseAmount(raw))?contributionNote({amount:parseAmount($('amount').value),expected_contribution:parseAmount(raw),kind:'expense'}):''}
$('expectedContribution').oninput=updateContribution;
$('useExpectedOcr').onclick=()=>{$('expectedContribution').value=$('useExpectedOcr').dataset.amount;updateContribution()};
function openEditor(t=null,defaults={}){editing=t?.id||null;showShortcutSource(t);$('expenseForm').reset();receiptImage=null;removeReceipt=false;showReceipt(t);$('editTitle').textContent=t?I18n.t('Buchung bearbeiten'):defaults.payment_method==='Bar'?I18n.t('Neue Barausgabe'):I18n.t('Neue Buchung');$('transactionKind').value=t?.kind||'expense';$('entryNotes').value=t?.notes||'';$('expectedContribution').value=t?.expected_contribution!=null?(t.expected_contribution/100).toFixed(2):'';$('useExpectedOcr').hidden=true;delete $('useExpectedOcr').dataset.amount;updateIncomeForm();$('merchant').value=t?.merchant||'';$('date').value=t?.date||today();$('amount').value=t?((t.kind==='income'?-t.amount:t.amount)/100).toFixed(2):'';$('category').innerHTML=options(t?.category);$('paymentMethod').innerHTML=paymentOptions(t?.payment_method??defaults.payment_method??'');$('groupName').value=t?.group_name||'';$('groupNames').innerHTML=[...new Set(state.transactions.flatMap(tx=>[tx.group_name,...tx.items.map(item=>item.group_name)]).filter(Boolean))].sort().map(name=>I18n.tpl`<option value="${esc(name)}"></option>`).join('');$('items').replaceChildren();(t?.items||[]).forEach(i=>addItem({...i,amount:(t.kind==='income'?-i.amount:i.amount)/100}));$('delete').hidden=!t;$('editError').textContent='';$('ocrStatus').textContent=I18n.t('Texterkennung auf dem Server');$('ocrDetails').hidden=true;$('ocrText').textContent='';$('photo').value='';balance();$('editor').showModal()}
function addItem(i={name:'',amount:'',category:null,group_name:null}){const div=document.createElement('div');div.className='item';div.innerHTML=I18n.tpl`<input class="itemname" aria-label="Artikelname" placeholder="Artikel" required value="${esc(i.name)}"><span class="amount-entry"><input class="itemamount" aria-label="Artikelbetrag" inputmode="decimal" placeholder="0,00" required value="${esc(i.amount)}"><button class="item-sign" type="button" aria-label="Vorzeichen des Artikelbetrags wechseln" title="Vorzeichen wechseln">+/−</button></span><select class="itemcategory" aria-label="Artikelkategorie">${options(i.category)}</select><button class="remove-item" type="button" aria-label="Position entfernen">×</button><div class="item-group"><select class="itemgroupmode" aria-label="Gruppenzuordnung der Position"><option value="inherit">Buchungsgruppe übernehmen</option><option value="none">Keine Gruppe</option><option value="own">Eigene Gruppe</option></select><input class="itemgroupname" aria-label="Gruppe der Position" list="groupNames" maxlength="80" placeholder="Gruppenname" value="${esc(i.group_name||'')}"></div>`;const mode=div.querySelector('.itemgroupmode'),groupInput=div.querySelector('.itemgroupname');mode.value=i.group_name==null?'inherit':i.group_name===''?'none':'own';const updateGroup=()=>{groupInput.hidden=mode.value!=='own';groupInput.disabled=mode.value!=='own';groupInput.required=mode.value==='own'};mode.onchange=updateGroup;updateGroup();div.querySelector('.remove-item').onclick=()=>{div.remove();balance()};div.querySelector('.item-sign').onclick=()=>toggleAmountSign(div.querySelector('.itemamount'));div.querySelector('.itemamount').oninput=balance;$('items').append(div);updateIncomeForm();balance()}
function toggleAmountSign(input){const raw=input.value.trim().replace(/^\+/,'');input.value=raw.startsWith('-')?raw.slice(1):'-'+raw;balance();input.focus();input.setSelectionRange(input.value.length,input.value.length)}
$('amountSign').onclick=()=>toggleAmountSign($('amount'));
function parseAmount(s){s=s.trim();if(s.includes(','))s=s.replaceAll('.','').replace(',','.');return Math.round(Number(s)*100)}
function balance(){updateContribution();const items=[...document.querySelectorAll('.itemamount')];if(!items.length){$('balance').textContent='';return}const sum=items.reduce((n,e)=>n+parseAmount(e.value),0);const diff=parseAmount($('amount').value)-sum;$('balance').textContent=I18n.tpl`Positionen: ${euro(sum)} · ${diff===0?I18n.t('✓ Betrag stimmt überein'):'Noch zu verteilen: '+euro(diff)}`;$('balance').className=diff===0?'':'error'}
$('amount').oninput=balance;$('add').onclick=()=>currentView==='wealth'?wealthAssetEditor():openEditor();$('cashExpense').onclick=()=>openEditor(null,{payment_method:'Bar'});$('addItem').onclick=()=>addItem();$('close').onclick=()=>{if($('save').disabled)return;$('editor').close()};$('editor').addEventListener('cancel',e=>{if($('save').disabled)e.preventDefault()});
const scan=()=>{openEditor();$('photo').click()};$('scanButton').onclick=scan;$('scanNav').onclick=scan;$('emptyImport').onclick=()=>{view('settings');$('csv').click()};
$('expenseForm').onsubmit=async e=>{e.preventDefault();$('editError').textContent='';$('save').disabled=true;try{await api('transaction',{...(receiptImage?{receipt_image:receiptImage}:{}),remove_receipt:removeReceipt,id:editing,kind:$('transactionKind').value,notes:$('entryNotes').value,expected_contribution:$('expectedContribution').disabled?null:$('expectedContribution').value,merchant:$('merchant').value,date:$('date').value,amount:$('amount').value,category:$('category').value,group_name:$('groupName').value,payment_method:$('paymentMethod').value,items:[...document.querySelectorAll('.item')].map(el=>({name:el.querySelector('.itemname').value,amount:el.querySelector('.itemamount').value,category:el.querySelector('.itemcategory').value,group_name:el.querySelector('.itemgroupmode').value==='inherit'?null:el.querySelector('.itemgroupmode').value==='none'?'':el.querySelector('.itemgroupname').value}))});$('editor').close();await refresh();notice(I18n.t('Buchung gespeichert.'))}catch(e){$('editError').textContent=e.message}finally{$('save').disabled=false}};
$('delete').onclick=async()=>{if(!confirm(I18n.t('Diese Buchung und ihre Positionen wirklich löschen?')))return;try{await api('delete',{id:editing});$('editor').close();await refresh();notice(I18n.t('Buchung gelöscht.'))}catch(e){$('editError').textContent=e.message}};
$('categoryForm').onsubmit=async e=>{e.preventDefault();try{await api('category',{name:$('categoryName').value});$('categoryName').value='';await refresh()}catch(e){notice(e.message)}};
$('photo').onchange=async()=>{const file=$('photo').files[0];if(!file)return;if(file.size>12000000){$('editError').textContent=I18n.t('Beleg ist zu groß. Maximal 12 MB.');return}$('photo').disabled=true;$('save').disabled=true;$('ocrStatus').textContent=I18n.t('Text wird auf dem Server erkannt …');$('editError').textContent='';try{const image=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=reject;reader.readAsDataURL(file)});receiptImage=image;removeReceipt=false;$('removeReceipt').hidden=false;$('receiptStatus').textContent=I18n.t('Beleg ausgewählt. Alle PDF-Seiten werden beim Speichern als JPEG abgelegt (maximal 5 Seiten).');const r=await api('ocr',{image});$('ocrText').textContent=r.text;$('ocrDetails').hidden=false;const credit=$('transactionKind').value==='expense'&&parseAmount($('amount').value)<0;if(!credit)r.items.forEach(addItem);const total=/(?:summe|gesamt|total)[^\n]*?([0-9]+(?:[. ][0-9]{3})*[,.][0-9]{2})(?![0-9])/i.exec(r.text);$('useExpectedOcr').hidden=!(credit&&total);if(total)$('useExpectedOcr').dataset.amount=total[1];$('ocrStatus').textContent=credit?I18n.t('Belegtext erkannt. Vereinbarten Beitrag unten prüfen; der tatsächliche Zahlungseingang bleibt unverändert.'):I18n.tpl`${r.items.length} mögliche Positionen erkannt. Bitte Namen, Beträge und Kategorien prüfen.`;if(credit||!r.items.length)$('ocrDetails').open=true}catch(e){$('editError').textContent=e.message;$('ocrStatus').textContent=I18n.t('Manuelle Erfassung ist weiterhin möglich. Ein gültiger ausgewählter Beleg kann trotzdem gespeichert werden.')}finally{$('photo').disabled=false;$('save').disabled=false}};
$('csv').onchange=async()=>{const targetDataset=dataset;const file=$('csv').files[0];if(!file)return;try{const bytes=await file.arrayBuffer();if(dataset!==targetDataset)return;csvText=new TextDecoder('utf-8').decode(bytes);if(csvText.includes('\ufffd'))csvText=new TextDecoder('windows-1252').decode(bytes);const r=await api('import-preview',{text:csvText});for(const [id,regex] of [['dateColumn',/buchungstag|buchungsdatum|datum|date/i],['merchantColumn',/empfänger|auftraggeber|merchant|beschreibung|verwendungszweck/i],['amountColumn',/betrag|amount|umsatz/i]]){$(id).innerHTML=r.headers.map(h=>I18n.tpl`<option>${esc(h)}</option>`).join('');const match=r.headers.find(h=>regex.test(h));if(match)$(id).value=match}for(const id of ['dateColumn','merchantColumn','amountColumn','bankSign','counterpartyColumn'])$(id).disabled=!!r.provider;$('importPayment').innerHTML=paymentOptions();$('counterpartyColumn').innerHTML='<option value="">Nicht vorhanden</option>'+r.headers.map(h=>I18n.tpl`<option value="${esc(h)}">${esc(h)}</option>`).join('');$('sourceAccountLabel').hidden=r.provider!=='volksbank';$('sourceAccount').innerHTML=(r.source_accounts||[]).map(x=>I18n.tpl`<option value="${esc(x)}">${esc(x)}</option>`).join('');if((r.source_accounts||[]).length>1)$('sourceAccount').insertAdjacentHTML('afterbegin',I18n.t('<option value="" selected>Bitte Quellkonto auswählen</option>'));if(r.provider){$('bankSign').checked=true;const ing=r.provider==='ing';const vb=r.provider==='volksbank';$('dateColumn').value=vb?'Buchungstag':ing?'Buchung':'date';$('merchantColumn').value=vb?'Name Zahlungsbeteiligter':ing?'Auftraggeber/Empfänger':'name';$('amountColumn').value=(vb||ing)?'Betrag':'amount';$('counterpartyColumn').value=vb?'IBAN Zahlungsbeteiligter':ing?'':'counterparty_iban'}$('importCount').textContent=r.provider==='volksbank'?I18n.tpl`Volksbank erkannt: ${r.count} Buchungen. Quellkonto und passendes Zahlungsmittel auswählen. Gutschriften anschließend als Einnahme oder Erstattung prüfen. Keine eindeutige ID: Teilimporte identischer Buchungen manuell prüfen.`:r.provider==='ing'?I18n.tpl`ING erkannt: ${r.count} Buchungen. Datum, EUR-Betrag und Notizen werden automatisch zugeordnet. Zahlungsmittel auswählen. Gehalt/Rente wird als Einnahme erfasst. Ohne eindeutige Transaktions-ID: Teilimporte identischer Buchungen manuell prüfen.`:r.provider==='trade-republic'?I18n.tpl`Trade Republic erkannt: ${r.count} Zeilen. Datum, Betrag und ID werden automatisch zugeordnet. Zahlungsmittel auswählen. Nur Karten und Überweisungen; ausgeschlossene Arten erscheinen in der Vorschau.`:I18n.tpl`${r.count} Buchungen gefunden. Bitte Spalten und Vorzeichen prüfen.`;$('csvPreview').textContent=r.rows.map(row=>JSON.stringify(row,null,2)).join('\n');$('importError').textContent='';$('importDialog').showModal()}catch(e){notice(e.message)}finally{$('csv').value=''}};
$('closeImport').onclick=()=>$('importDialog').close();$('importForm').onsubmit=async e=>{e.preventDefault();const button=e.submitter;button.disabled=true;try{const data={text:csvText,source_account:$('sourceAccount').value,date_column:$('dateColumn').value,merchant_column:$('merchantColumn').value,amount_column:$('amountColumn').value,bank_sign:$('bankSign').checked,payment_method:$('importPayment').value,counterparty_column:$('counterpartyColumn').value};const preview=await api('import-check',data);const exclusions=(preview.excluded||[]);const summary=(exclusions.length?I18n.tpl`${exclusions.length} ausgeschlossene Zeilen:\n`+exclusions.map(x=>I18n.tpl`Zeile ${x.line}: ${x.type} (${x.reason})`).join('\n')+'\n\n':'')+I18n.tpl`${preview.added} neue Buchungen, ${preview.skipped} bereits vorhandene werden übersprungen.\n\n`+preview.rows.slice(0,8).map(row=>I18n.tpl`${row.duplicate?I18n.t('Bereits vorhanden'):I18n.t('Neu')}${row.kind==='income'?I18n.t(' (Einnahme)'):''} · ${row.date} · ${row.merchant} · ${euro(row.amount)}`).join('\n');if(!confirm(summary+'\n\nImport fortsetzen?'))return;const r=await api('import',data);$('importDialog').close();await refresh();view('transactions');notice(I18n.tpl`${r.added} Buchungen importiert, ${r.skipped} bereits vorhandene übersprungen. Monat oben ggf. anpassen.`)}catch(e){$('importError').textContent=e.message}finally{button.disabled=false}};
async function boot(){const session=await api('session');csrf=session.csrf;$('appVersion').textContent='Kassensturz '+session.version;
$('migrationBox').hidden=!session.needs_migration;$('passwordForm').hidden=!session.user;
$('userIdentity').textContent=session.user?'Angemeldet als '+session.user.username:I18n.t('Bisheriges App-Passwort · Bitte unter Einstellungen ein Benutzerkonto anlegen.');
$('adminBox').hidden=!session.user?.is_admin;
$('shortcutKeysUnavailable').hidden=!!session.user;$('shortcutKeys').hidden=!session.user;if(session.user)await loadShortcutKeys();
if(session.user?.is_admin)await loadUsers();await refresh();
if(session.needs_migration)notice(I18n.t('Bitte unter Einstellungen die bestehenden Daten einem Benutzerkonto zuordnen.'));}
async function loadUsers(){const data=await api('users');$('userList').textContent=data.users.map(u=>u.username+(u.is_admin?' (Administrator)':'')).join(', ')}
for(const [id,path,redirect] of [['migrationForm','users/migrate',true],['passwordForm','users/password',true],['userForm','users',false]]){
$(id).onsubmit=async event=>{event.preventDefault();const form=event.currentTarget;const data=Object.fromEntries(new FormData(form));
if(data.password!==data.confirm){notice(I18n.t('Passwörter stimmen nicht überein.'));return}delete data.confirm;
const button=form.querySelector('button');button.disabled=true;
try{await api(path,data);form.reset();if(redirect)window.location.replace('/login');else{await loadUsers();notice(I18n.t('Benutzer angelegt.'))}}catch(e){notice(e.message)}finally{button.disabled=false}};
}
$('logout').onclick=async()=>{try{await api('logout',{});window.location.replace('/login')}catch(e){notice(e.message)}};
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&!$('editor').open&&!$('importDialog').open&&!$('groupDialog').open)refresh().catch(e=>notice(e.message))});
boot().catch(e=>notice(e.message));

function graphMonth(value){return new Intl.DateTimeFormat(I18n.locale,{month:'short',year:'2-digit'}).format(new Date(value+'-01T12:00:00'))}
function graphRange(){
  if($('graphRange').value==='custom')return;
  const current=today().slice(0,7),dates=state.transactions.map(t=>t.date.slice(0,7)).sort();
  const last=dates.length&&dates[dates.length-1]>current?dates[dates.length-1]:current;
  let first;
  if($('graphRange').value==='all')first=dates[0]||current;
  else{const [year,month]=last.split('-').map(Number),index=year*12+month-Number($('graphRange').value);first=I18n.tpl`${Math.floor(index/12)}-${String(index%12+1).padStart(2,'0')}`}
  $('graphFrom').value=first;$('graphTo').value=last;
}
function graphTable(rows,label=I18n.t('Monat')){
  return I18n.tpl`<details class="graph-data"><summary>Werte anzeigen</summary><div class="tablewrap"><table><thead><tr><th>${esc(label)}</th><th class="right">Betrag</th></tr></thead><tbody>${rows.map(([name,value])=>I18n.tpl`<tr><td>${esc(name)}</td><td class="right">${euro(value)}</td></tr>`).join('')}</tbody></table></div></details>`;
}
function graphBars(rows){
  if(!rows.length)return I18n.t('<p class="empty">Keine Werte im gewählten Zeitraum.</p>');
  const max=Math.max(...rows.map(([,value])=>Math.abs(value)),1);
  return rows.map(([name,value])=>I18n.tpl`<div class="categoryrow"><div class="categoryline"><span>${esc(name)}</span><b>${euro(value)}</b></div><div class="bar"><span class="${value<0?'negative':''}" data-width="${Math.abs(value)/max*100}"></span></div></div>`).join('');
}
function graphSVG(rows,series=null){
  const values=series?series.flatMap(s=>s.values.map(([,value])=>value)):rows.map(([,value])=>value);
  if(!values.some(value=>value!==0))return I18n.t('<p class="empty">Keine Werte im gewählten Zeitraum.</p>');
  const width=Math.max(320,Math.min(720,$('monthlyGraph').clientWidth||720)),height=290,left=90,right=16,top=20,bottom=50,plotWidth=width-left-right,plotHeight=height-top-bottom;
  let min=Math.min(0,...values),max=Math.max(0,...values);if(max===min)max=min+1;
  const y=value=>top+(max-value)/(max-min)*plotHeight,step=plotWidth/rows.length,x=i=>left+step*(i+.5);
  let svg=I18n.tpl`<svg class="report-svg" viewBox="0 0 ${width} ${height}" role="img" aria-label="${series?I18n.t('Kategorien im Verlauf'):I18n.t('Monatlicher Verlauf')}"><title>${series?I18n.t('Kategorien im Verlauf'):I18n.t('Monatlicher Verlauf')}</title>`;
  for(let i=0;i<=4;i++){const value=min+(max-min)*i/4,pos=y(value);svg+=I18n.tpl`<line class="graph-gridline" x1="${left}" x2="${width-right}" y1="${pos}" y2="${pos}"/><text class="graph-axis" x="${left-10}" y="${pos+4}" text-anchor="end">${esc(euro(Math.round(value)))}</text>`}
  svg+=I18n.tpl`<line class="graph-zero" x1="${left}" x2="${width-right}" y1="${y(0)}" y2="${y(0)}"/>`;
  rows.forEach(([month,value],i)=>{
    if(i%Math.ceil(rows.length/(width<480?4:8))===0)svg+=I18n.tpl`<text class="graph-axis" x="${x(i)}" y="${height-18}" text-anchor="middle">${esc(graphMonth(month))}</text>`;
    if(!series){const barWidth=Math.max(1,step*.65);svg+=I18n.tpl`<rect class="graph-column ${value<0?'negative':''}" x="${x(i)-barWidth/2}" y="${Math.min(y(value),y(0))}" width="${barWidth}" height="${Math.abs(y(value)-y(0))}" tabindex="0" role="img" aria-label="${esc(graphMonth(month)+': '+euro(value))}"><title>${esc(graphMonth(month)+': '+euro(value))}</title></rect>`}
  });
  if(series)series.forEach((s,j)=>{svg+=I18n.tpl`<polyline class="graph-line graph-color-${j}" points="${s.values.map(([,v],i)=>I18n.tpl`${x(i)},${y(v)}`).join(' ')}"/>`;s.values.forEach(([month,value],i)=>{svg+=I18n.tpl`<circle class="graph-dot graph-color-${j}" cx="${x(i)}" cy="${y(value)}" r="4" tabindex="0" role="img" aria-label="${esc(s.name+' · '+graphMonth(month)+': '+euro(value))}"><title>${esc(s.name+' · '+graphMonth(month)+': '+euro(value))}</title></circle>`})});
  return svg+'</svg>';
}
function renderGraphs(){
  const selected=$('graphCategory').value;
  $('graphCategory').innerHTML='<option value="">Alle Kategorien</option>'+state.categories.map(c=>I18n.tpl`<option value="${esc(c)}">${esc(c)}</option>`).join('');
  $('graphCategory').value=state.categories.includes(selected)?selected:'';
  if($('graphRange').value!=='custom')graphRange();
  const report=KassensturzReports.aggregate(KassensturzReports.personalView(state.transactions,state.accounts||[],$('graphBasis').value==='effective'),{from:$('graphFrom').value,to:$('graphTo').value,category:$('graphCategory').value,metric:$('graphMetric').value});
  $('graphError').textContent=report.months.length?'':I18n.t('Bitte einen gültigen Zeitraum von höchstens 20 Jahren wählen.');
  $('graphExpenses').textContent=euro(report.expenses);$('graphCredits').textContent=euro(report.credits);$('graphIncome').textContent=euro(report.income);$('graphNet').textContent=euro(report.net);
  $('monthlyGraph').innerHTML=graphSVG(report.monthly)+graphTable(report.monthly.map(([month,value])=>[graphMonth(month),value]));
  $('categoryGraph').innerHTML=graphBars(report.categories);
  $('merchantGraph').innerHTML=graphBars(report.merchants.slice(0,10));
  $('trendGraph').innerHTML=graphSVG(report.monthly,report.series)+(report.series.length?I18n.tpl`<div class="graph-legend">${report.series.map((s,i)=>I18n.tpl`<span class="graph-color-${i}">${esc(s.name)}</span>`).join('')}</div><details class="graph-data"><summary>Werte anzeigen</summary>${report.series.map(s=>I18n.tpl`<h3>${esc(s.name)}</h3>${graphTable(s.values.map(([month,value])=>[graphMonth(month),value]))}`).join('')}</details>`:'');
  const graphView=$('graphView').value;document.querySelectorAll('[data-graph]').forEach(panel=>panel.hidden=graphView!=='all'&&panel.dataset.graph!==graphView);
  document.querySelectorAll('#graphs [data-width]').forEach(el=>el.style.width=el.dataset.width+'%');
}
for(const id of ['graphRange','graphCategory','graphMetric','graphView','graphBasis'])$(id).onchange=renderGraphs;
for(const id of ['graphFrom','graphTo'])$(id).onchange=()=>{$('graphRange').value='custom';renderGraphs()};

let graphResize;window.addEventListener('resize',()=>{clearTimeout(graphResize);graphResize=setTimeout(()=>{if(currentView==='graphs')renderGraphs()},150)});

function openGroup(group){
  $('groupTitle').textContent=group.group_name;
  const purchases=group.members.reduce((sum,tx)=>sum+Math.max(tx.amount,0),0),contributions=group.members.reduce((sum,tx)=>sum+Math.max(-tx.amount,0),0);
  $('groupSummary').textContent=I18n.tpl`Ausgaben: ${euro(purchases)} · Beiträge: ${euro(contributions)} · Effektiv: ${euro(group.amount)}`;
  $('groupScope').textContent=($('month').value?'Buchungen im gewählten Monat. ':'Alle Buchungen. ')+'Kategorie der ersten Ausgabe: '+group.category;
  $('groupRows').innerHTML=group.members.map(tx=>I18n.tpl`<tr data-id="${tx.source_id??tx.id}" tabindex="0" role="button" aria-label="${esc(tx.merchant)} bearbeiten"><td>${esc(tx.merchant)}${contributionNotes(tx)?I18n.tpl`<div class="entry-note">${esc(contributionNotes(tx))}</div>`:''}${tx.notes?I18n.tpl`<div class="entry-note">${esc(tx.notes.length>140?tx.notes.slice(0,140)+'…':tx.notes)}</div>`:''}${tx.payment_method?I18n.tpl`<div class="payment-tag">${esc(tx.payment_method)}</div>`:''}</td><td>${tx.date.split('-').reverse().join('.')}</td><td class="right">${euro(tx.amount)}</td></tr>`).join('');
  $('groupRows').querySelectorAll('tr').forEach(row=>{row.onclick=()=>{$('groupDialog').close();openEditor(state.transactions.find(tx=>tx.id===Number(row.dataset.id)))};row.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();row.click()}}});
  $('groupDialog').showModal();
}
$('closeGroup').onclick=()=>$('groupDialog').close();

function paymentOptions(selected=''){return '<option value="">Nicht angegeben</option>'+(state.payment_methods||[]).map(name=>I18n.tpl`<option value="${esc(name)}" ${name===selected?'selected':''}>${esc(name)}</option>`).join('')}
async function renameCategory(oldName){const name=prompt(I18n.t('Neuer Kategoriename:'),oldName);if(name===null||name.trim()===oldName)return;try{await api('category-rename',{old_name:oldName,name});await refresh();notice(I18n.t('Kategorie und gespeicherte Zuordnungen aktualisiert.'))}catch(e){notice(e.message)}}
function paymentFields(){const bank=$('paymentKind').value==='bank';$('bankFields').hidden=!bank;$('bankFields').disabled=!bank}
function editPayment(name=''){const entry=(state.payment_details||[]).find(p=>p.name===name);const bank=(state.accounts||[]).find(a=>a.payment_method===name);$('paymentName').value=name;$('paymentName').readOnly=!!name;$('paymentKind').value=entry?.kind||'other';$('accountIban').value=bank?.iban||'';$('accountShare').value=bank?bank.share_bp/100:100;$('accountIncome').checked=bank?!!bank.share_income:true;paymentFields()}
$('paymentKind').onchange=paymentFields;$('newPayment').onclick=()=>editPayment();
$('paymentForm').onsubmit=async e=>{e.preventDefault();const button=e.submitter;const name=$('paymentName').value;const kind=$('paymentKind').value;if(kind!=='bank'&&(state.accounts||[]).some(a=>a.payment_method===name)&&!confirm(I18n.t('Bankkonto in ein anderes Zahlungsmittel umwandeln? IBAN, Kontoanteil und zugehörige Umbuchungszuordnungen werden entfernt. Dies wirkt auch auf bisherige Auswertungen. Buchungen bleiben erhalten.')))return;button.disabled=true;try{const data={name,kind};if(kind==='bank')Object.assign(data,{iban:$('accountIban').value,share_percent:$('accountShare').value,share_income:$('accountIncome').checked});await api('payment',data);await refresh();editPayment(name);notice(I18n.t('Zahlungsmittel gespeichert.'))}catch(e){notice(e.message)}finally{button.disabled=false}};


function updateIncomeForm(){updateContribution();const income=$('transactionKind').value==='income';$('amountHint').textContent=income?I18n.t('Einnahmen als positiven Betrag eingeben.'):I18n.t('Geld zurückbekommen? Mit +/− den Betrag als Erstattung oder Beitrag negativ setzen.');$('amountSign').hidden=income;document.querySelectorAll('.item-sign').forEach(button=>button.hidden=income)}
$('transactionKind').onchange=()=>{if($('transactionKind').value==='income'){if($('amount').value)$('amount').value=(Math.abs(parseAmount($('amount').value))/100).toFixed(2);document.querySelectorAll('.itemamount').forEach(input=>{if(input.value)input.value=(Math.abs(parseAmount(input.value))/100).toFixed(2)})}updateIncomeForm();balance()};

function showReceipt(t){$('receiptLink').hidden=!t?.has_receipt;$('receiptPreview').hidden=true;$('receiptPreview').removeAttribute('src');$('removeReceipt').hidden=!t?.has_receipt;$('receiptStatus').textContent=t?.has_receipt?I18n.t('Gespeicherter Beleg vorhanden.'):'';if(t?.has_receipt){const url='/api/receipt/'+t.id+'?dataset='+encodeURIComponent(dataset);$('receiptLink').href=url}}
$('receiptLink').onclick=e=>{e.preventDefault();$('receiptPreview').src=$('receiptLink').href;$('receiptPreview').hidden=!$('receiptPreview').hidden};
$('removeReceipt').onclick=()=>{receiptImage=null;removeReceipt=true;$('photo').value='';$('receiptPreview').hidden=true;$('receiptPreview').removeAttribute('src');$('receiptLink').hidden=true;$('removeReceipt').hidden=true;$('receiptStatus').textContent=I18n.t('Beleg wird beim Speichern entfernt.')};

function renderAccounts(){
  $('paymentMethods').innerHTML=(state.payment_details||[]).map(p=>I18n.tpl`<button type="button" data-payment="${esc(p.name)}">${esc(p.name)} · ${{cash:I18n.t('Bargeld'),bank:I18n.t('Bankkonto'),other:I18n.t('PayPal / Sonstiges')}[p.kind]} <span aria-hidden="true">✎</span></button>`).join('');
  $('paymentMethods').querySelectorAll('[data-payment]').forEach(button=>button.onclick=()=>editPayment(button.dataset.payment));
  paymentFields();
  const describe=id=>{const tx=state.transactions.find(t=>t.id===id);return tx?I18n.tpl`${tx.payment_method}: ${tx.merchant} · ${tx.date} · ${euro(tx.amount)}`:''};
  const confirmed=(state.transfer_links||[]).map(pair=>I18n.tpl`<div class="transfer-row"><b>Bestätigte Umbuchung</b><p>${esc(describe(pair.outgoing_id))}<br>${esc(describe(pair.incoming_id))}</p><button data-out="${pair.outgoing_id}" data-in="${pair.incoming_id}" data-action="transfer-reject">Als normale Buchungen behandeln</button></div>`);
  const candidates=(state.transfer_candidates||[]).map(pair=>I18n.tpl`<div class="transfer-row"><b>Mögliche Umbuchung</b><p>${esc(describe(pair.outgoing_id))}<br>${esc(describe(pair.incoming_id))}</p><button data-out="${pair.outgoing_id}" data-in="${pair.incoming_id}" data-action="transfer-confirm">Gegenbuchungen bestätigen</button> <button data-out="${pair.outgoing_id}" data-in="${pair.incoming_id}" data-action="transfer-reject">Kein Zusammenhang</button></div>`);
  const rejected=(state.transfer_rejected||[]).map(pair=>I18n.tpl`<div class="transfer-row"><b>Ignorierte Zuordnung</b><p>${esc(describe(pair.outgoing_id))}<br>${esc(describe(pair.incoming_id))}</p><button data-out="${pair.outgoing_id}" data-in="${pair.incoming_id}" data-action="transfer-reconsider">Erneut prüfen</button></div>`);
  $('transferList').innerHTML=confirmed.concat(candidates,rejected).join('')||I18n.t('<p class="muted">Keine passenden Gegenbuchungen.</p>');
  $('transferList').querySelectorAll('[data-action]').forEach(button=>button.onclick=async()=>{button.disabled=true;try{await api(button.dataset.action,{outgoing_id:Number(button.dataset.out),incoming_id:Number(button.dataset.in)});await refresh()}catch(e){notice(e.message);button.disabled=false}});
}



$('backupFile').onchange=async()=>{
  const file=$('backupFile').files[0],targetDataset=dataset;if(!file)return;
  try{
    if(file.size>544000000)throw Error(I18n.t('Sicherung zu groß (maximal 544 MB).'));
    const summary=await api('backup-preview',file);
    if(dataset!==targetDataset)throw Error(I18n.t('Datensatz wurde gewechselt. Bitte erneut auswählen.'));
    const source=summary.dataset==='demo'?'Demo':summary.dataset==='private'?I18n.t('Privat'):I18n.t('nicht angegeben');
    if(!confirm(I18n.tpl`Sicherung: ${summary.entries} Buchungen, ${summary.receipts} Belege.\nQuelle: ${source}${summary.created_at?' · '+summary.created_at:''}\n\nAlle Buchungen, Einstellungen und Belege in ${targetDataset==='demo'?'Demo':I18n.t('Privat')} ersetzen? Vorher eine eigene ZIP-Sicherung herunterladen. Anmeldung und andere Benutzer bleiben erhalten.`))return;
    await api('backup-restore',file,{'X-Backup-Confirm':targetDataset});
    await refresh();notice(I18n.t('Sicherung wiederhergestellt.'));
  }catch(error){notice(error.message)}finally{$('backupFile').value=''}
};


async function loadShortcutKeys(){
  const result=await api('shortcut-tokens');
  $('shortcutKeyList').innerHTML=result.tokens.map(key=>I18n.tpl`<div class="account-row"><b>${esc(key.label)}</b> · ${key.dataset==='demo'?'Demo':I18n.t('Privat')} · ${key.active?I18n.t('Aktiv'):I18n.t('Inaktiv')} ${key.active?I18n.tpl`<button type="button" data-key="${key.id}">Widerrufen</button>`:''}</div>`).join('')||I18n.t('<p class="muted">Noch keine Schlüssel.</p>');
  $('shortcutKeyList').querySelectorAll('[data-key]').forEach(button=>button.onclick=async()=>{
    if(!confirm(I18n.t('Diesen Schlüssel widerrufen? Der zugehörige Kurzbefehl kann danach keine Ausgaben mehr anlegen.')))return;
    try{await api('shortcut-tokens/revoke',{id:Number(button.dataset.key)});await loadShortcutKeys();notice(I18n.t('Schlüssel widerrufen.'))}catch(error){notice(error.message)}
  });
}
$('shortcutKeyForm').onsubmit=async event=>{
  event.preventDefault();const button=event.submitter;button.disabled=true;
  try{const key=await api('shortcut-tokens',{label:$('shortcutKeyLabel').value,dataset:$('shortcutKeyDataset').value});$('shortcutKeyValue').value=key.token;$('shortcutKeyCreated').hidden=false;await loadShortcutKeys()}catch(error){notice(error.message)}finally{button.disabled=false}
};
$('hideShortcutKey').onclick=()=>{$('shortcutKeyValue').value='';$('shortcutKeyCreated').hidden=true};
$('copyShortcutKey').onclick=async()=>{
  const field=$('shortcutKeyValue');field.focus();field.select();
  try{if(navigator.clipboard?.writeText)await navigator.clipboard.writeText(field.value);else if(!document.execCommand('copy'))throw Error();notice(I18n.t('Schlüssel kopiert.'))}catch{notice(I18n.t('Schlüssel ist markiert. Bitte über das Kopiermenü kopieren.'))}
};
function showShortcutSource(tx){
  const details=$('shortcutSource');details.hidden=!tx?.has_shortcut_source;details.open=false;$('shortcutSourceText').textContent='';
  details.ontoggle=async()=>{if(!details.open||!tx?.has_shortcut_source||$('shortcutSourceText').textContent)return;$('shortcutSourceText').textContent=I18n.t('Laden …');try{const source=await api('shortcut-source/'+tx.id);if(editing===tx.id&&$('editor').open)$('shortcutSourceText').textContent=JSON.stringify(source.payload,null,2)}catch(error){if(editing===tx.id)$('shortcutSourceText').textContent=error.message}};
}

$('undoCsv').onclick=async()=>{const selected=dataset;const button=$('undoCsv');button.disabled=true;try{const p=await api('import-undo-preview',{});if(selected!==dataset)return;if(!p.token){notice(I18n.t('Kein rückgängig machbarer CSV-Import in diesem Datensatz.'));return}if(!confirm(I18n.tpl`Letzten CSV-Import (${p.created_at}) im Datensatz ${dataset==='demo'?'Demo':I18n.t('Privat')} rückgängig machen?\n\n${p.count} noch vorhandene importierte Buchungen werden gelöscht, einschließlich späterer Änderungen, Positionen und Belege. Bereits vorher vorhandene Buchungen bleiben erhalten. Dies kann nicht rückgängig gemacht werden.`))return;if(selected!==dataset)return;const r=await api('import-undo',{token:p.token});await refresh();notice(I18n.tpl`${r.removed} importierte Buchungen entfernt.`)}catch(e){notice(e.message)}finally{button.disabled=false}};
