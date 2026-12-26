/* Local ledger adoption only; never send a bank payment or render bank text as HTML. */
window.BankAdoption=(()=>{
 const t=s=>I18n.t(s);
 const node=(tag,value,parent)=>{const e=document.createElement(tag);e.textContent=value;parent?.append(e);return e;};
 const button=(parent,title,action)=>{const e=node('button',t(title),parent);e.type='button';e.onclick=action;return e;};
 const money=cents=>new Intl.NumberFormat(I18n.locale,{style:'currency',currency:'EUR'}).format(cents/100);
 function field(parent,title,value='',multiline=false){const label=node('label',t(title),parent),input=document.createElement(multiline?'textarea':'input');if(multiline)input.rows=3;input.value=value;input.maxLength=multiline?10000:200;input.setAttribute('aria-label',t(title));label.append(input);return input;}
 function select(parent,title,entries,value=''){const label=node('label',t(title),parent),input=document.createElement('select');input.setAttribute('aria-label',t(title));for(const [key,title]of entries){const option=node('option',title,input);option.value=key;}input.value=value;label.append(input);return input;}
 const accountName=a=>a.payment_method??a.name;
 const normalizedIban=s=>String(s||'').replace(/\s/g,'').toUpperCase();
 let opened=false;
 async function open(connection,accountIndex){
  if(opened)return;opened=true;
  const dialog=document.createElement('dialog');dialog.id='bankAdoptionDialog';document.body.append(dialog);dialog.showModal();
  node('h2',t('Bankumsätze übernehmen'),dialog);
  const form=document.createElement('form');dialog.append(form);form.onsubmit=e=>e.preventDefault();
  const error=node('p','',form);error.className='error';error.setAttribute('role','alert');
  const content=document.createElement('div');form.append(content);
  let busy=false,preview=null,models=[],ledger=null;
  const cancel=button(form,'Abbrechen',()=>{if(!busy)dialog.close();});
  dialog.addEventListener('cancel',e=>{if(busy)e.preventDefault();});
  dialog.addEventListener('close',()=>{opened=false;dialog.remove();},{once:true});
  try{
   ledger=await api('data');
   if(!dialog.isConnected)return;
   const account=connection.snapshot.accounts[accountIndex];
   node('p',connection.config.label+' · '+(account.iban||account.account_number||''),content);
   node('p',t('Die Vorschau verändert noch keine Buchungen. Nach der Bestätigung ist die Übernahme im Verlauf rückgängig zu machen.'),content);
   const ownAccounts=ledger.accounts||[];
   if(!ownAccounts.length){node('p',t('Zuerst unter Einstellungen ein Zahlungsmittel vom Typ Bankkonto anlegen. Dort auch den eigenen Anteil und bei Bedarf die IBAN einstellen.'),content);return;}
   const matched=ownAccounts.find(a=>normalizedIban(a.iban)&&normalizedIban(a.iban)===normalizedIban(account.iban));
   const mapped=ownAccounts.some(a=>accountName(a)===account.adoption_payment_method)?account.adoption_payment_method:matched?accountName(matched):'';
   const payment=select(content,'Bankkonto in Kassensturz',[['',t('Bitte Konto auswählen')],...ownAccounts.map(a=>[accountName(a),accountName(a)])],mapped);
   node('p',t('Diese Zuordnung wird mit der Übernahme gespeichert. Die Einstellungen für Gemeinschaftskonten bleiben erhalten.'),content);
   const result=document.createElement('div');form.insertBefore(result,cancel);
   const summary=node('p','',result);summary.setAttribute('aria-live','polite');
   const filter=select(result,'Anzeigen',[['all',t('Alle Umsätze')],['pending',t('Nur offene Entscheidungen')]],'all');filter.parentElement.hidden=true;
   const rows=document.createElement('div');result.append(rows);
   const more=button(result,'Weitere Umsätze anzeigen',()=>renderRows(false));more.hidden=true;
   const apply=button(form,'Geprüfte Umsätze übernehmen',async()=>{
    if(busy||!preview)return;
    error.textContent='';
    const pending=models.filter(unresolved);
    if(pending.length){error.textContent=t('Bitte alle offenen Entscheidungen und Gutschriften prüfen.');filter.value='pending';renderRows();return;}
    const count=models.filter(m=>m.choice.action!=='skip').length;
    if(!count){error.textContent=t('Keine Umsätze zur Übernahme ausgewählt.');return;}
    if(!confirm(t('Ausgewählte Umsätze und angezeigte Änderungen jetzt in die Übersicht übernehmen?')))return;
    setBusy(true);
    try{
     await api('fints/adoption-apply',{connection_id:connection.id,account_index:accountIndex,payment_method:payment.value,expected_hash:preview.state_hash,choices:models.map(m=>({...m.choice}))});
     dialog.close();await refresh();notice(t('Bankumsätze übernommen. Rückgängig ist im Übernahmeverlauf möglich.'));
    }catch(e){error.textContent=e.message;}finally{setBusy(false);}
   });apply.className='primary';apply.hidden=true;
   const check=button(content,'Vorschau prüfen',async()=>{
    if(busy)return;error.textContent='';preview=null;models=[];rows.replaceChildren();summary.textContent='';apply.hidden=true;filter.parentElement.hidden=true;more.hidden=true;
    if(!payment.value){error.textContent=t('Bitte Konto auswählen');return;}
    setBusy(true);
    try{
     preview=await api('fints/adoption-preview',{connection_id:connection.id,account_index:accountIndex,payment_method:payment.value});
     models=preview.rows.map(row=>({row,choice:{key:row.key,action:row.status==='duplicate'?'skip':row.status==='review'?'':'new',merchant:row.merchant,notes:row.notes||'',category:row.category||ledger.default_category,kind:row.amount>0?'expense':''}}));
     filter.value='all';filter.parentElement.hidden=false;apply.hidden=false;renderRows();
    }catch(e){error.textContent=e.message;}finally{setBusy(false);}
   });
   payment.onchange=()=>{preview=null;models=[];rows.replaceChildren();summary.textContent='';apply.hidden=true;filter.parentElement.hidden=true;more.hidden=true;};
   filter.onchange=()=>renderRows();
   function setBusy(value){busy=value;cancel.disabled=value;payment.disabled=value;check.disabled=value;apply.disabled=value;filter.disabled=value;more.disabled=value;for(const e of rows.querySelectorAll('input,textarea,select'))e.disabled=value||e.dataset.locked==='true';if(preview)updateSummary();}
   function unresolved(m){const c=m.choice;if(c.action==='skip')return false;if(!c.action)return true;if(c.action==='existing'&&!c.existing_id)return true;if(!c.kind||!c.merchant.trim())return true;return c.kind==='transfer'&&!c.transfer_id;}
   function updateSummary(){
    const pending=models.filter(unresolved).length,selected=models.filter(m=>m.choice.action&&m.choice.action!=='skip').length,duplicates=models.filter(m=>m.row.status==='duplicate').length;
    summary.textContent=String(models.length)+' '+t('Umsätze')+' · '+selected+' '+t('ausgewählt')+' · '+duplicates+' '+t('bereits vorhanden')+' · '+pending+' '+t('offene Entscheidungen');
    apply.disabled=busy||!selected||!!pending;
   }
   let displayed=0;
   function renderRows(reset=true){if(reset){rows.replaceChildren();displayed=0;}const visible=models.filter(m=>filter.value!=='pending'||unresolved(m));const end=Math.min(displayed+50,visible.length);for(const m of visible.slice(displayed,end))renderRow(m);displayed=end;more.hidden=displayed>=visible.length;updateSummary();}
   function existing(id){return (preview.existing_entries||ledger.transactions).find(e=>Number(e.id)===Number(id));}
   function entryLabel(entry){return entry?entry.date+' · '+entry.merchant+' · '+(entry.payment??entry.payment_method??'')+' · '+money(-entry.amount):'#'+t('Buchung');}
   function renderRow(m){
    const row=m.row,c=m.choice,details=document.createElement('details');details.className='card';rows.append(details);
    const heading=node('summary','',details);
    const status=()=>{heading.textContent=row.date+' · '+money(-row.amount)+' · '+c.merchant+' · '+t(row.status==='duplicate'?'Bereits vorhanden':unresolved(m)?'Prüfen':'Bereit');};status();
    node('p',t('Banktext')+': '+row.merchant+(row.notes?' · '+row.notes:''),details);
    if(row.status==='duplicate'){node('p',t('Dieser Bankumsatz wurde bereits übernommen und wird übersprungen.'),details);return;}
    if(row.identity_ambiguous||row.ambiguous_count)node('p',t('Identische Umsätze sind nicht eindeutig zuzuordnen. Überspringen oder die richtige vorhandene Buchung auswählen; keine neue Kopie anlegen.'),details);
    const actionOptions=[['',t('Entscheidung auswählen')],...(!row.identity_ambiguous&&!row.ambiguous_count&&row.amount!==0?[['new',t('Als neue Buchung übernehmen')]]:[]),['skip',t('Überspringen')],...(row.duplicate_ids||[]).map(id=>['existing:'+id,t('Vorhandene Buchung verwenden')+': '+entryLabel(existing(id))])];
    const action=select(details,'Übernahmeaktion',actionOptions,c.action==='existing'?'existing:'+c.existing_id:c.action);
    const fields=document.createElement('div');details.append(fields);fields.className='formgrid';
    const merchant=field(fields,'Händler / Beschreibung',c.merchant);
    const category=select(fields,'Kategorie',(preview.categories||ledger.categories).map(s=>[s,s]),c.category);
    const kindEntries=[['',t('Buchungstyp auswählen')],...(row.amount>0?[['expense',t('Ausgabe')]]:[['income',t('Einnahme')],['reimbursement',t('Erstattung / Kostenbeitrag')]]),...((row.transfer_candidates||[]).length?[['transfer',t('Eigene Umbuchung')]]:[])];
    const kind=select(fields,'Buchungstyp',kindEntries,c.kind);
    const notes=field(fields,'Notizen (optional)',c.notes,true);
    const pairBox=document.createElement('div');details.append(pairBox);
    const pair=select(pairBox,'Vorhandene Gegenbuchung',[['',t('Gegenbuchung auswählen')],...(row.transfer_candidates||[]).map(p=>[String(p.id),entryLabel(existing(p.id))+(p.evidence?' · '+t('Kontohinweis vorhanden'):'')])],String(c.transfer_id||''));
    const pairMerchant=field(pairBox,'Text der vorhandenen Gegenbuchung',c.counterpart_merchant||'');
    const pairNotes=field(pairBox,'Notizen der vorhandenen Gegenbuchung',c.counterpart_notes||'',true);
    node('p',t('Nach Bestätigung werden beide Buchungen als Umbuchung verbunden. Eine bisherige Einnahme wird als Gegenbuchung eingeordnet. Änderungen an ihrem Text gehören zu dieser Übernahme.'),pairBox);
    function controls(){fields.hidden=c.action==='skip'||!c.action;pairBox.hidden=fields.hidden||c.kind!=='transfer';status();updateSummary();}
    action.onchange=()=>{
     delete c.existing_id;c.action=action.value.startsWith('existing:')?'existing':action.value;
     if(c.action==='existing'){
      c.existing_id=Number(action.value.split(':')[1]);const old=existing(c.existing_id);
      if(old){c.merchant=old.merchant;c.notes=old.notes||'';c.category=old.category;c.kind=row.amount>0?'expense':old.kind==='income'?'income':'reimbursement';merchant.value=c.merchant;notes.value=c.notes;category.value=c.category;kind.value=c.kind;}
     }
     controls();
    };
    merchant.oninput=()=>{c.merchant=merchant.value;status();updateSummary();};notes.oninput=()=>c.notes=notes.value;category.onchange=()=>c.category=category.value;
    kind.onchange=()=>{c.kind=kind.value;if(c.kind!=='transfer'){delete c.transfer_id;delete c.counterpart_merchant;delete c.counterpart_notes;pair.value='';}controls();};
    pair.onchange=()=>{delete c.transfer_id;delete c.counterpart_merchant;delete c.counterpart_notes;const old=existing(pair.value);if(old){c.transfer_id=Number(pair.value);c.counterpart_merchant=old.merchant;c.counterpart_notes=old.notes||'';}pairMerchant.value=c.counterpart_merchant||'';pairNotes.value=c.counterpart_notes||'';updateSummary();status();};
    pairMerchant.oninput=()=>c.counterpart_merchant=pairMerchant.value;pairNotes.oninput=()=>c.counterpart_notes=pairNotes.value;
    controls();
   }
  }catch(e){error.textContent=e.message;}
 }
 async function history(parent){
  const section=document.createElement('article');section.className='card';parent.append(section);node('h2',t('Übernahmeverlauf'),section);
  try{
   const data=await api('fints/adoptions');if(!section.isConnected)return;
   if(!data.batches.length){node('p',t('Noch keine Bankumsätze übernommen.'),section);return;}
   for(const batch of data.batches){
    const card=document.createElement('div');section.append(card);node('h3',(batch.bank_label||batch.payment_method||t('Bankübernahme'))+' · '+batch.created_at,card);
    node('p',(batch.payment_method||'')+' · '+(batch.created_count??0)+' '+t('neue Buchungen')+' · '+(batch.updated_count??0)+' '+t('geänderte Buchungen'),card);
    if(batch.undone||batch.undone_at){node('p',t('Rückgängig gemacht'),card);continue;}
    const error=node('p','',card);error.className='error';error.setAttribute('role','alert');
    const undo=button(card,'Übernahme rückgängig machen',async()=>{
     if(opened||!confirm(t('Diese Übernahme rückgängig machen? Neue Buchungen werden entfernt und vorherige Texte und Zuordnungen wiederhergestellt. Spätere Änderungen werden bei Konflikten geschützt.')))return;
     opened=true;undo.disabled=true;error.textContent='';
     try{await api('fints/adoption-undo',{batch_id:batch.id});await refresh();notice(t('Bankübernahme rückgängig gemacht.'));}catch(e){error.textContent=e.message;undo.disabled=false;}finally{opened=false;}
    });
   }
  }catch(e){if(section.isConnected)node('p',e.message,section);}
 }
 return {open,history,busy:()=>opened};
})();
