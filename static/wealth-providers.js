window.WealthProviders=(()=>{
 const t=s=>I18n.t(s);
 const node=(tag,value,parent)=>{const e=document.createElement(tag);e.textContent=value;parent?.append(e);return e;};
 const button=(parent,title,action)=>{const e=node('button',t(title),parent);e.type='button';e.onclick=action;return e;};
 function field(parent,title,value='',type='text'){const label=node('label',t(title),parent),input=document.createElement('input');input.type=type;input.value=value;label.append(input);return input;}
 function select(parent,title,entries,selected){const label=node('label',t(title),parent),input=document.createElement('select');input.setAttribute('aria-label',t(title));for(const [value,title]of entries){const option=node('option',title,input);option.value=value;}input.value=selected??entries[0]?.[0]??'';label.append(input);return input;}
 async function open(source=null){
  const dialog=document.createElement('dialog');document.body.append(dialog);node('h2',t('Anbieter und Bestandsübernahme'),dialog);dialog.showModal();
  const container=document.createElement('div');dialog.append(container);let csv='',mapping={},busy=false;
  const error=node('p','',dialog);button(dialog,'Schließen',()=>{if(!busy)dialog.close();});dialog.addEventListener('cancel',e=>{if(busy)e.preventDefault();});dialog.onclose=()=>dialog.remove();
  try{
   const response=await api('wealth-providers');const providers=response.providers;
   const provider=select(container,'Anbieter',providers.map(p=>[p.id,t(p.name)]),source?'bank':'smartbroker');
   const note=node('p','',container),portal=node('a',t('Anbieterinformationen'),container);portal.target='_blank';portal.rel='noopener';
   const kind=select(container,'Produktart',[['brokerage',t('Depot')],['building',t('Bausparvertrag')],['insurance',t('Versicherung')]],source?.mode==='balance'?'building':'brokerage');
   const assets=state.wealth?.assets||[];
   const target=select(container,'Zielanlage',[['0',t('Neue Anlage')],...assets.map(a=>[String(a.id),a.name])]);
   const name=field(container,'Anlagename',source?.name||'');const ref=field(container,'Vertrags-/Depotkennung (optional)',source?.source_ref||'');
   const date=field(container,'Bestandsdatum',source?.date||today(),'date');
   const valuation=select(container,'Wertart',[['holdings',t('Depotpositionen')],['balance',t('Aktuelles Guthaben')],['surrender',t('Rückkaufswert')],['contract_value',t('Aktueller Vertragswert')]]);
   const value=field(container,'Bestandswert in EUR',source?.value||'');
   const locale=select(container,'Zahlenformat',[['de','1.234,56'],['en','1,234.56']],I18n.language==='de'?'de':'en');
   const delimiter=select(container,'CSV-Trennzeichen',[[';',';'],[',',','],['\t',t('Tabulator')]]);
   const file=field(container,'CSV oder Dokument (PDF/Bild)','','file');file.accept='.csv,text/csv,application/pdf,.pdf,image/*';
   const documentText=document.createElement('textarea');documentText.rows=8;documentText.readOnly=true;documentText.hidden=true;container.append(documentText);
   const mapped=document.createElement('div');container.append(mapped);
   node('p',t('Nur EUR. Dokumententext dient zur Prüfung; Wert und Stichtag selbst prüfen. Kein automatischer Anbieter-Login.'),container);
   const ackLabel=node('label',t('Ich habe aktuellen Wert, EUR, Stichtag und vollständigen Bestand geprüft; keine Versicherungs-/Bausparsumme oder Ablaufprognose.'),container);
   const ack=document.createElement('input');ack.type='checkbox';ackLabel.prepend(ack);
   const result=document.createElement('div');dialog.append(result);
   function update(){const p=providers.find(p=>p.id===provider.value);note.textContent=t(p.note);portal.href=p.portal||'#';portal.hidden=!p.portal;for(const option of kind.options)option.disabled=!p.kinds.includes(option.value);if(!p.kinds.includes(kind.value))kind.value=p.kinds[0];
    const k=kind.value;valuation.value=k==='brokerage'?'holdings':k==='building'?'balance':'surrender';value.parentElement.hidden=k==='brokerage';
    for(const option of valuation.options)option.disabled=!(k==='brokerage'?['holdings']:k==='building'?['balance']:['surrender','contract_value']).includes(option.value);
    if(p.id==='bank'&&!source)buttonOnce();ack.checked=false;result.replaceChildren();}
   let bankLink=null;function buttonOnce(){if(bankLink)return;bankLink=button(container,'FinTS-Verbindungen öffnen',()=>{dialog.close();view('banking');});}
   provider.onchange=update;kind.onchange=update;target.onchange=()=>{const old=assets.find(a=>a.id===Number(target.value));if(old)name.value=old.name;ack.checked=false;result.replaceChildren();};
   async function headers(){mapped.replaceChildren();mapping={};if(!csv)return;const data=await api('wealth-provider-headers',{csv,delimiter:delimiter.value});
    const defaults={name:['name','bezeichnung','wertpapier'],isin:['isin'],units:['stückzahl','stück','bestand','quantity','units'],price:['kurs','preis','marktpreis','price'],value:['wert','kurswert','marktwert','value'],currency:['währung','currency'],date:['datum','kursdatum','date']};
    for(const [key,title]of Object.entries({name:'Wertpapiername',isin:'ISIN',units:'Stückzahl',price:'Kurs',value:'Positions-/Vertragswert',currency:'Währung',date:'Kursdatum'})){
     const input=select(mapped,title,[['',t('Nicht zugeordnet')],...data.headers.map(h=>[h,h])],data.headers.find(h=>defaults[key].includes(h.toLowerCase()))||'');mapping[key]=input;
    }
    node('p',String(data.count)+' '+t('Datenzeilen'),mapped);
   }
   delimiter.onchange=()=>headers().catch(e=>error.textContent=e.message);
   file.onchange=async()=>{if(!file.files[0])return;busy=true;error.textContent='';result.replaceChildren();ack.checked=false;try{const selected=file.files[0];if(selected.size>12_000_000)throw Error(t('Beleg ist zu groß. Maximal 12 MB.'));
    if(selected.name.toLowerCase().endsWith('.csv')){let raw=new TextDecoder('utf-8').decode(await selected.arrayBuffer());if(raw.includes('\ufffd'))raw=new TextDecoder('windows-1252').decode(await selected.arrayBuffer());csv=raw;documentText.hidden=true;await headers();}
    else{csv='';mapped.replaceChildren();const image=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=reject;reader.readAsDataURL(selected);});const data=await api('wealth-provider-document',{image});documentText.value=data.text;documentText.hidden=false;}
   }catch(e){error.textContent=e.message;}finally{busy=false;}};
   update();if(source){provider.disabled=true;kind.disabled=true;date.disabled=true;value.disabled=true;file.parentElement.hidden=true;delimiter.parentElement.hidden=true;}
   button(dialog,'Vorschau prüfen',async()=>{if(busy)return;error.textContent='';result.replaceChildren();try{if(!ack.checked)throw Error(t('Bestandsangaben zuerst bestätigen.'));busy=true;
    const payload={provider:provider.value,kind:kind.value,id:Number(target.value),name:name.value,source_ref:ref.value,date:date.value,valuation:valuation.value,value:value.value,decimal:locale.value,currency:'EUR',source:documentText.hidden?'manual':'document'};
    if(csv)Object.assign(payload,{csv,delimiter:delimiter.value,mapping:Object.fromEntries(Object.entries(mapping).map(([k,v])=>[k,v.value])),source:'file'});
    if(source)Object.assign(payload,{source:'fints',connection_id:source.connection_id,account_index:source.account_index});
    const preview=await api('wealth-provider-preview',payload);const summary=preview.summary;
    node('p',summary.provider+' · '+summary.name+' · '+summary.date+' · '+wealthMoney(summary.value)+' · '+summary.positions+' '+t('Positionen'),result);
    node('p',t('Übernahme ersetzt den bestätigten Bestand. Depot-Verrechnungsguthaben bleibt erhalten. Keine Einnahme/Ausgabe oder Handelsorder. Vorher sichern.'),result);
    const apply=button(result,'Bestand übernehmen',async()=>{if(busy)return;busy=true;apply.disabled=true;try{await api('wealth',preview.command);wealthForecast=null;dialog.close();await refresh();notice(t('Anbieterbestand übernommen.'));}catch(e){error.textContent=e.message;apply.disabled=false;}finally{busy=false;}});
   }catch(e){error.textContent=e.message;}finally{busy=false;}});
  }catch(e){error.textContent=e.message;}
 }
 return {open};
})();
