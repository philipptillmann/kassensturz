/* Bank messages are data: render with textContent, never insert challenge HTML. */
window.FinTSView=(()=>{
 let active=null, generation=0;
 const text=(tag,value,parent)=>{const e=document.createElement(tag);e.textContent=value;parent?.append(e);return e;};
 const say=s=>I18n.t(s);
 const money=(amount,currency)=>new Intl.NumberFormat(I18n.locale,{style:'currency',currency}).format(Number(amount));
 function field(parent,title,value='',type='text'){const label=text('label',say(title),parent),input=document.createElement('input');input.type=type;input.value=value;input.autocomplete='off';label.append(input);return input;}
 function button(parent,title,action){const b=text('button',say(title),parent);b.type='button';b.onclick=action;return b;}
 async function load(){const root=document.getElementById('bankingContent');if(!root)return;const ticket=++generation;root.replaceChildren();try{const data=await api('fints/connections');if(ticket!==generation)return;
  text('p',say('Nur Kontostände und gebuchte Umsätze. Keine Überweisungen oder Zahlungsaufträge. Die PIN wird nicht gespeichert.'),root);
  text('p',say('Abrufen verändert die Übersicht nicht. Umsätze erst nach Prüfung übernehmen; jede Übernahme lässt sich im Verlauf rückgängig machen. Profile und Abrufstände sind nicht in ZIP-Sicherungen enthalten.'),root);
  if(data.demo){text('p',say('Live-Bankabrufe sind im Demo-Datensatz deaktiviert.'),root);return;}
  button(root,'Bankverbindung hinzufügen',()=>edit());
  for(const item of data.connections){const card=document.createElement('article');card.className='card';root.append(card);text('h2',item.config.label,card);text('p',item.config.bank_code+' · '+item.config.endpoint,card);
   if(item.active_job)button(card,'Abruf fortsetzen',()=>start(item,item.active_job));else button(card,'Abrufen',()=>start(item));button(card,'Bearbeiten',()=>edit(item));button(card,'Entfernen',async()=>{if(!confirm(say('Bankverbindung und lokalen Abrufstand entfernen?')))return;try{await api('fints/remove',{id:item.id});await load();}catch(e){notice(e.message);}});
   const snapshot=item.snapshot;if(!snapshot){text('p',say('Noch kein Abruf gespeichert.'),card);continue;}text('p',say('Letzter Abruf: ')+snapshot.updated_at+' · '+snapshot.start_date+' – '+snapshot.end_date,card);
   for(const [accountIndex,account] of snapshot.accounts.entries()){text('h3',account.iban||account.account_number,card);if(account.balance)text('p',say('Gebuchter Kontostand: ')+money(account.balance.amount,account.balance.currency)+' · '+account.balance.date,card);
    if(account.holdings){for(const p of account.holdings)text('p',p.name+' · '+p.isin+' · '+p.units+' × '+money(p.price,p.currency)+' · '+p.date,card);}
    if(['holdings','balance'].includes(snapshot.mode))button(card,'In Vermögen übernehmen',()=>{if(account.balance&&account.balance.currency!=='EUR'||account.holdings?.some(p=>p.currency!=='EUR')){notice(say('Vermögensimport unterstützt nur EUR; keine automatische Währungsumrechnung.'));return;}WealthProviders.open({connection_id:item.id,account_index:accountIndex,mode:snapshot.mode,name:item.config.label+' · '+account.account_number,source_ref:account.account_number,date:snapshot.mode==='balance'?account.balance.date:snapshot.as_of,value:account.balance?new Intl.NumberFormat(I18n.locale,{minimumFractionDigits:2,useGrouping:false}).format(Number(account.balance.amount)):''});});
    if((!snapshot.mode||snapshot.mode==='accounts')&&account.transactions.length)button(card,'Umsätze übernehmen',()=>BankAdoption.open(item,accountIndex));
    const details=document.createElement('details');card.append(details);text('summary',say('Umsätze')+' ('+account.transactions.length+')',details);
    let shown=0;const more=button(details,'Weitere Umsätze anzeigen',batch);more.hidden=true;
    function batch(){const end=Math.min(shown+250,account.transactions.length);for(const row of account.transactions.slice(shown,end)){const p=document.createElement('p');details.insertBefore(p,more);text('b',row.booking_date+' · '+money(row.amount,row.currency),p);text('span',' · '+row.counterparty+' · '+row.description,p);}shown=end;more.hidden=shown>=account.transactions.length;}
    details.ontoggle=()=>{if(details.open&&shown===0)batch();};
   }
  }
  if(ticket===generation)await BankAdoption.history(root);
 }catch(e){if(ticket===generation)text('p',e.message,root);}}
 function modal(title){const dialog=document.createElement('dialog');document.body.append(dialog);text('h2',say(title),dialog);dialog.showModal();return dialog;}
 function edit(item){const dialog=modal('Bankverbindung'), form=document.createElement('form');dialog.append(form);const config=item?.config||{};const fields={};
  for(const [key,title] of Object.entries({label:'Name',bank_code:'BLZ',endpoint:'FinTS-Adresse (HTTPS)',user_id:'Benutzerkennung',customer_id:'Kundenkennung (optional)',product_id:'Produktregistrierung (oder Servervorgabe)',tan_medium:'TAN-Medium (optional)'}))fields[key]=field(form,title,config[key]||'');
  const modeLabel=text('label',say('Abrufart'),form),mode=document.createElement('select');for(const [value,title]of [['accounts','Konten und Umsätze'],['holdings','Depotbestand'],['balance','Vertrags-/Kontostand']]){const option=text('option',say(title),mode);option.value=value;}mode.value=config.read_mode||'accounts';modeLabel.append(mode);fields.account_number=field(form,'Konto-/Depotnummer (optional)',config.account_number||'');
  text('p',say('Die FinTS-Adresse und Zugangsdaten müssen von deiner Bank stammen. Auf dem Server muss der Bank-Hostname in FINTS_ALLOWED_HOSTS freigegeben sein.'),form);
  const error=text('p','',form);button(form,'Abbrechen',()=>dialog.close());const save=button(form,'Speichern',async()=>{try{save.disabled=true;await api('fints/connections',{id:item?.id,config:{...Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,v.value])),read_mode:mode.value}});dialog.close();await load();}catch(e){error.textContent=e.message;}finally{save.disabled=false;}});
  form.onsubmit=e=>{e.preventDefault();save.click();};dialog.addEventListener('close',()=>dialog.remove(),{once:true});
 }
 function start(item,resumeId=null){if(active)return;const dialog=modal('Bankdaten abrufen');text('p',item.config.label,dialog);const startDate=field(dialog,'Von',new Date(Date.now()-30*86400000).toISOString().slice(0,10),'date'),endDate=field(dialog,'Bis',today(),'date'),pin=field(dialog,'Bank-PIN','','password');
  const output=document.createElement('div');dialog.append(output);let id=resumeId,closed=false,timer;
  dialog.addEventListener('cancel',e=>{e.preventDefault();close();});
  async function close(){closed=true;clearTimeout(timer);pin.value='';if(id){try{await api('fints/cancel',{job_id:id});}catch{}}active=null;dialog.close();dialog.remove();}
  button(dialog,'Abbrechen',close);
  async function poll(){if(closed)return;try{const state=await api('fints/status/'+encodeURIComponent(id));if(closed)return;
   if(state.state==='working'){output.replaceChildren();text('p',say('Bankabruf läuft …'),output);timer=setTimeout(poll,1200);return;}
   if(state.state==='done'){active=null;closed=true;dialog.close();dialog.remove();await load();return;}
   if(state.state==='error'||state.state==='cancelled'){active=null;output.replaceChildren();text('p',say(state.error||'Bankabruf abgebrochen.'),output);return;}
   output.replaceChildren();let input;
   if(state.state==='method'){text('p',say('TAN-Verfahren auswählen'),output);input=document.createElement('select');output.append(input);for(const [code,label]of Object.entries(state.choices)){const option=text('option',label,input);option.value=code;}}
   else{text('p',state.text,output);if(state.image){const img=document.createElement('img');img.src=state.image;img.alt=say('TAN-Freigabe');img.style.maxWidth='100%';output.append(img);}if(state.flicker_code)text('p',say('Manueller TAN-Code: ')+state.flicker_code,output);if(!state.decoupled)input=field(output,'TAN','','password');}
   const error=text('p','',output);const confirm=button(output,state.decoupled?'Freigabe prüfen':'Bestätigen',async()=>{confirm.disabled=true;try{await api('fints/answer',{job_id:id,prompt_id:state.prompt_id,value:input?.value||''});if(input?.tagName==='INPUT')input.value='';poll();}catch(e){error.textContent=e.message;confirm.disabled=false;}});
  }catch(e){active=null;output.replaceChildren();text('p',e.message,output);}}
  if(resumeId){active=resumeId;for(const input of [startDate,endDate,pin])input.parentElement.hidden=true;poll();return;}
  if(item.config.read_mode&&item.config.read_mode!=='accounts')for(const input of [startDate,endDate])input.parentElement.hidden=true;
  const run=button(dialog,'Abrufen',async()=>{run.disabled=true;try{const result=await api('fints/start',{id:item.id,pin:pin.value,start_date:startDate.value,end_date:endDate.value});pin.value='';id=result.job_id;if(closed){await api('fints/cancel',{job_id:id});return;}pin.disabled=true;active=id;poll();}catch(e){pin.value='';text('p',e.message,output);run.disabled=false;}});
 }
 return {load,edit,busy:()=>!!active||BankAdoption.busy()};
})();
