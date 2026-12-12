(() => {
  if(window.RodWorkspace)return;
  const originalFetch=window.fetch.bind(window);
  const history=[];
  let busy=false, pending=0, invalidated=false, historyOpen=false;
  const labels={people:'Oseba',person_standard:'Podatki osebe',person_details:'Dodatni podatki',person_events:'Dogodek',marriages:'Zakon',family_links:'Sorodstvena vez',sources:'Vir',citations:'Navedba vira',media_items:'Gradivo',media_links:'Povezava gradiva',profile_photos:'Profilna fotografija',given_name:'Ime',surname:'Priimek',description:'Opis',sex:'Spol',occupation:'Poklic',residence:'Kraj bivanja',preferred_name:'Prikazno ime',name_variants_json:'Različice imen',extra_json:'Dodatni podatki',date_json:'Datum',divorce_date_json:'Datum ločitve',divorced:'Ločitev',place:'Kraj',title:'Naslov',date_text:'Datum ali obdobje',state:'Stanje',kind:'Vrsta',parish:'Župnija',book:'Knjiga',page:'Stran',url:'Povezava',note:'Opomba',first_id:'Prvi partner',second_id:'Drugi partner',person_id:'Oseba',parent_id:'Starš/skrbnik',child_id:'Otrok',target_id:'Povezan zapis',source_id:'Vir',event_id:'Dogodek',marriage_id:'Zakon',media_id:'Fotografija',x1:'Levi rob',x2:'Desni rob',y1:'Zgornji rob',y2:'Spodnji rob',field:'Podatek',crop_path:'Izrezek',event_type:'Dogodek',qualifier:'Vrsta datuma',start:'Začetek',end:'Konec',year:'Leto',month:'Mesec',day:'Dan',label:'Naziv',value:'Vrednost'};
  const words={male:'Moški',female:'Ženski',active:'V zbirki',trash:'V košu',birth:'Rojstvo',death:'Smrt',image:'Slika',document:'Dokument',audio:'Zvok',video:'Video',biological:'Biološka vez',adoptive:'Posvojitev',guardian:'Skrbništvo',foster:'Rejništvo',exact:'Točno',about:'Približno',before:'Pred',after:'Po',range:'Razpon'};
  const root=()=>'/trees/'+document.body.dataset.treeId;
  const epoch=()=>document.body.dataset.generation;
  function update(){const button=document.querySelector('[data-undo]');if(button){button.disabled=invalidated||busy;button.textContent='Razveljavi ('+history.length+'/10)';}}
  function add(change){if(!invalidated&&change?.rows?.length&&!change.rows.some(row=>row.table==='people'&&row.before===null)&&change.generation===epoch()){history.push(structuredClone(change));if(history.length>10)history.shift();update();}}
  function expire(){invalidated=true;history.length=0;update();if(!document.querySelector('[data-expired]')){const note=document.createElement('p');note.dataset.expired='';note.className='form-error';note.textContent='Drevo je bilo obnovljeno. Za nadaljevanje ponovno naloži stran.';document.querySelector('main').prepend(note);}}
  window.fetch=async(input,options={})=>{
    const url=new URL(typeof input==='string'?input:input.url,location.href);
    const headers=new Headers(options.headers || (input instanceof Request?input.headers:undefined));
    const owned=url.origin===location.origin&&url.pathname.startsWith(root()+'/');
    if(owned&&epoch())headers.set('X-Tree-Generation',epoch());
    const writing=owned&&['POST','PATCH','DELETE'].includes((options.method||'GET').toUpperCase());
    if(writing){pending++;update();}
    try{
    const response=await originalFetch(input,{...options,headers});
    if(owned&&response.headers.get('Content-Type')?.includes('application/json')){
      const data=await response.clone().json();if(data.expired)expire();if(response.ok)add(data.change);
    }
    return response;
    }finally{if(writing){pending--;update();}}
  };
  async function refresh(url=location.href){
    const response=await fetch(url);if(!response.ok)throw Object.assign(new Error('Prikaza ni mogoče osvežiti.'),{status:response.status});
    const copy=new DOMParser().parseFromString(await response.text(),'text/html');
    if(copy.body.dataset.generation!==epoch()){expire();return;}
    document.querySelector('main').replaceWith(copy.querySelector('main'));
    document.querySelector('header').replaceWith(copy.querySelector('header'));
    document.title=copy.title;window.history.replaceState(null,'',url);
    const sources=['forms.js','media.js'];if(document.querySelector('[data-tree-viewport]'))sources.push('tree.js');
    for(const source of sources){const script=await originalFetch('/static/'+source);new Function(await script.text())();}
    update();
  }
  function show(value){
    if(value===null)return 'Ni zapisa';if(value===true)return 'Da';if(value===false)return 'Ne';
    if(Array.isArray(value))return value.map(item=>item&&typeof item==='object'&&'label' in item?item.label+': '+show(item.value):show(item)).join(', ');
    if(value&&typeof value==='object'&&value.qualifier&&value.start){const part=p=>p?[p.day,p.month,p.year].filter(item=>item!==null&&item!==undefined).join('.'):'';return ({exact:'',about:'Okoli ',before:'Pred ',after:'Po ',range:''}[value.qualifier]||'')+part(value.start)+(value.end?'–'+part(value.end):'');}
    if(typeof value==='object')return Object.entries(value).map(([key,item])=>(labels[key]||key)+': '+show(item)).join('; ');
    if(typeof value==='string'){try{if(value.startsWith('{')||value.startsWith('['))return show(JSON.parse(value));}catch{}return words[value]||value||'Prazno';}
    return String(value);
  }
  const sourceKinds={baptism:'Krstna knjiga',marriage:'Poročna knjiga',death:'Mrliška knjiga',oral:'Ustno pričevanje',other:'Drug vir'};
  function fieldValue(row,column,value){if(column==='kind'&&row.table==='sources')return sourceKinds[value]||show(value);if(column==='divorced'&&value!==null)return value?'Da':'Ne';return show(value);}
  function dialog(title,build){
    return new Promise(resolve=>{const box=document.createElement('dialog');box.className='conflict-dialog recovery-dialog';const heading=document.createElement('h2');heading.textContent=title;box.append(heading);const finish=value=>{box.close();box.remove();resolve(value);};build(box,finish);box.addEventListener('cancel',event=>{event.preventDefault();finish(null);});document.body.append(box);box.showModal();if(box.hasAttribute('data-restore-differences')){heading.tabIndex=-1;heading.focus({preventScroll:true});box.scrollTop=0;}});
  }
  function button(box,label,action,style=''){const node=document.createElement('button');node.type='button';node.textContent=label;if(style)node.className=style;node.onclick=action;box.append(node);return node;}
  function paragraph(box,text){const node=document.createElement('p');node.textContent=text;box.append(node);}
  const hiddenColumns=new Set(['id','tree_id','path','version','metadata']);
  function removeEntry(entry){const index=history.indexOf(entry);if(index>=0)history.splice(index,1);}
  function entryCard(box,entry){
    const card=document.createElement('section');card.className='history-entry';card.dataset.historyEntry='';
    const deleted=entry.rows.find(row=>row.table==='people'&&row.before&&row.after===null);
    if(deleted){const heading=document.createElement('h3');heading.textContent='Povrni osebo: '+(deleted.context?.person_name||deleted.before.given_name);card.append(heading);}
    for(const row of entry.rows){
      const values=row.columns.filter(column=>!hiddenColumns.has(column));
      const shown=deleted?values.filter(column=>{const value=row.before?.[column];return value!==null&&value!==undefined&&value!==''&&value!=='[]'&&value!=='{}';}):values;
      if(!shown.length)continue;
      if(!deleted||row.table!=='people')paragraph(card,row.context?.label||labels[row.table]);
      for(const column of shown){
        const before=row.before?fieldValue(row,column,row.before[column]):'Brez podatka';
        const after=row.after?fieldValue(row,column,row.after[column]):'Odstranjeno';
        paragraph(card,(labels[column]||'Podatek')+': '+(deleted?before:after+' → '+before));
      }
    }
    box.append(card);return card;
  }
  async function requestHistory(){
    const form=document.activeElement?.closest('form');
    document.activeElement?.blur();
    if(form?.rodSave)await form.rodSave();
    else for(const item of document.querySelectorAll('form'))if(item.rodSave)await item.rodSave();
    await showHistory();
  }
  async function showHistory(){
    if(historyOpen||busy||invalidated)return;
    historyOpen=true;
    try{
      const choice=await dialog('Zadnjih deset sprememb',(box,finish)=>{
        box.dataset.changeHistory='';
        paragraph(box,'Izberi katerokoli spremembo. Seznam ostane samo v tej odprti strani; osvežitev ga pozabi.');
        if(!history.length)paragraph(box,'Ni nedavnih shranjenih sprememb.');
        [...history].reverse().forEach(entry=>{
          const card=entryCard(box,entry);button(card,'Razveljavi',()=>finish({entry}));
        });
        button(box,'Zapri',()=>finish(null),'quiet-button');
      });
      historyOpen=false;
      if(choice){await undo(choice.entry);if(!invalidated)await showHistory();}
    }finally{historyOpen=false;}
  }
  async function undo(entry){
    if(busy||!history.includes(entry))return;busy=true;update();
    try{
      const response=await fetch(root()+'/undo',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({change:entry,confirm:true})});
      const data=await response.json();if(!response.ok)throw new Error(data.error);
      removeEntry(entry);try{await refresh(location.href);}catch(error){if(error.status!==404)throw error;await refresh(root()+'/graph?mode=edit');}
    }catch(error){alert(error.message);}finally{busy=false;update();}
  }
  let flashTimer,manualSaving=false;
  function flashSaved(form=null){
    document.querySelector('[data-save-flash]')?.remove();
    const notice=document.createElement('div');notice.dataset.saveFlash='';notice.className='save-flash';notice.setAttribute('role','status');notice.textContent='Shranjeno';document.body.append(notice);
    if(form?.isConnected){form.classList.remove('saved-flash');void form.offsetWidth;form.classList.add('saved-flash');}
    clearTimeout(flashTimer);flashTimer=setTimeout(()=>notice.remove(),1600);
  }
  async function manualSave(){
    if(manualSaving||invalidated)return;
    const active=document.activeElement,opened=active?.closest('dialog');
    if(opened){opened.querySelector('[data-save-value]')?.click();return;}
    const form=active?.closest('form');
    if(form&&!form.rodSave&&(form.method.toLowerCase()==='post'||form.matches('[data-profile-editor],[data-media-upload]'))){
      if(form.matches('[data-restore-archive]')||form.action.endsWith('/delete'))return;
      if(!form.reportValidity())return;
      form.dataset.manualSave='true';form.requestSubmit();return;
    }
    manualSaving=true;
    try{
      const forms=form?.rodSave?[form]:[...document.querySelectorAll('form')].filter(item=>item.rodSave);
      let ok=true;for(const item of forms)if(!await item.rodSave())ok=false;
      if(ok&&!invalidated)flashSaved(form);else if(!ok)alert('Ni vse shranjeno. Preveri označene podatke ali razreši konflikt.');
    }finally{manualSaving=false;}
  }
  document.addEventListener('keydown',event=>{
    if(!(event.ctrlKey||event.metaKey)||event.altKey||event.shiftKey)return;
    const key=event.key.toLowerCase();if(key!=='z'&&key!=='s')return;
    event.preventDefault();if(event.repeat)return;
    if(key==='s'){void manualSave();return;}
    if(document.querySelector('dialog[open]'))return;
    void requestHistory();
  });
  document.addEventListener('click',async event=>{
    const undoButton=event.target.closest('[data-undo]');if(undoButton){event.preventDefault();await requestHistory();return;}
    const eventRemove=event.target.closest('[data-delete-event]');
    if(eventRemove){event.preventDefault();try{
      const response=await fetch(eventRemove.dataset.deleteEvent);const data=await response.json();if(!response.ok)throw new Error(data.error);
      const yes=await dialog('Izbriši dogodek',(box,finish)=>{paragraph(box,show(data.event.event_type)+': '+show(data.event.date_json)+' · '+show(data.event.place));paragraph(box,'Odstranjene navedbe vira pri dogodku: '+data.citations.length+'. Oseba, viri in datoteke ostanejo.');button(box,'Prekliči',()=>finish(false),'quiet-button');button(box,'Potrdi brisanje dogodka',()=>finish(true),'tree-delete-submit');});if(!yes)return;
      const saved=await fetch(eventRemove.dataset.deleteEvent,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({expected:data,confirm:true})});const result=await saved.json();if(!saved.ok)throw new Error(result.error);await refresh(result.location);
    }catch(error){alert(error.message);}return;}
    const remove=event.target.closest('[data-delete-person]');if(!remove)return;event.preventDefault();
    try{
      while(true){
        const response=await fetch(remove.dataset.deletePerson);const data=await response.json();if(!response.ok)throw new Error(data.error);
        const yes=await dialog('Izbriši osebo '+show(data.person.given_name)+' '+show(data.person.surname),(box,finish)=>{
          paragraph(box,'Odstranjenih osebnih dogodkov: '+data.events.length+'; sorodstvenih vezi: '+data.links.length+'; povezav gradiva: '+data.material_links.length+'.');
          for(const event of data.events)paragraph(box,show(event.event_type)+': '+show(event.date_json)+' · '+show(event.place)+' · '+show(event.description)+' · '+show(event.extra_json));
          for(const link of data.links)paragraph(box,'Vez: '+show(link.kind)+' ('+data.related_people[link.parent_id]+' → '+data.related_people[link.child_id]+')');
          for(const marriage of data.marriages)paragraph(box,'Zakon '+marriage.id+': '+show(marriage.date_json)+' · '+show(marriage.place)+' · '+show(marriage.description)+(data.removed_marriages.includes(marriage.id)?'. Zakon brez partnerja bo odstranjen.':'. Zakon s preostalim partnerjem ostane.'));
          paragraph(box,'Odstranjene navedbe pri osebi ali dogodkih: '+data.snapshot.citations.length+'; profilne izbire: '+data.snapshot.profile_photos.length+'.');
          paragraph(box,'Sorodniki in datoteke ostanejo. Gradivo bo po potrebi nepovezano.');
          button(box,'Prekliči',()=>finish(false),'quiet-button');button(box,'Potrdi brisanje osebe',()=>finish(true),'tree-delete-submit');
        });if(!yes)return;
        const saved=await fetch(remove.dataset.deletePerson,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({expected:data.snapshot,confirm:true})});const result=await saved.json();if(saved.status===409)continue;if(!saved.ok)throw new Error(result.error);await refresh(result.location);return;
      }
    }catch(error){alert(error.message);}
  });
  // Ordinary confirmed forms stay in this document so successful actions can be undone.
  document.addEventListener('submit',async event=>{
    const form=event.target;if(!(form instanceof HTMLFormElement)||form.method.toLowerCase()!=='post'||form.matches('[data-media-upload],[data-restore-archive]')||form.dataset.autosave||form.dataset.recordAutosave||form.dataset.profileEditor)return;
    if(!new URL(form.action).pathname.startsWith(root()+'/')||form.action.endsWith('/delete')&&!form.action.includes('/people/'))return;
    event.preventDefault();if(!form.reportValidity())return;
    try{const response=await fetch(form.action,{method:'POST',headers:{'X-Workspace':'1'},body:new FormData(form)});if(!response.ok){const text=await response.text();if(response.headers.get('Content-Type')?.includes('json'))throw new Error(JSON.parse(text).error);const copy=new DOMParser().parseFromString(text,'text/html');alert(copy.querySelector('.form-error')?.textContent||'Sprememba ni shranjena.');return;}const data=await response.json();if(data.location){const destination=new URL(data.location,location.href);if(destination.pathname!==root()&&!destination.pathname.startsWith(root()+'/')){location.assign(destination.href);return;}if(data.change?.rows.some(row=>row.table==='people'&&row.before===null))destination.searchParams.set('mode','edit');await refresh(destination.href);}if(form.dataset.manualSave==='true')flashSaved();}catch(error){alert(error.message);}
  });
  function restoreValue(value){
    if(value===null)return 'Ni vneseno';if(typeof value==='string')return value||'Prazno';
    if(Array.isArray(value))return value.map(item=>item&&typeof item==='object'&&'label' in item?item.label+': '+restoreValue(item.value):restoreValue(item)).join(', ');
    return show(value);
  }
  async function compareRestore(data){
    return dialog('Razlike pred obnovitvijo',(box,finish)=>{
      box.dataset.restoreDifferences='';for(const warning of data.warnings||[])paragraph(box,'Opozorilo: '+warning);paragraph(box,data.tree+' · '+data.differences.length+' sprememb. + dodano · − odstranjeno · ~ spremenjeno. Trenutno → Iz kopije.');
      if(!data.differences.length)paragraph(box,'Vsebina kopije je enaka trenutnemu drevesu.');
      const entries=[];
      for(const [index,item] of data.differences.entries()){
        const card=document.createElement('section');card.className='restore-difference restore-difference-'+item.status;card.dataset.difference=item.status;card.hidden=index>=10;
        const heading=document.createElement('h3');heading.textContent=({added:'+',removed:'−',changed:'~'}[item.status])+' '+item.label;heading.title=item.title;card.append(heading);
        for(const field of item.fields){
          const line=document.createElement('div');line.className='restore-field restore-field-'+field.status;
          const label=document.createElement('strong');label.textContent=field.label;line.append(label);
          const values=document.createElement('div');values.className='restore-values';
          const valueBox=(label,value,preview)=>{const frame=document.createElement('div');frame.className='restore-value';const caption=document.createElement('small');caption.textContent=label;caption.className='visually-hidden';const text=document.createElement('p');text.textContent=restoreValue(value);frame.append(caption,text);if(preview){const image=document.createElement('img');image.src=preview;image.alt=label+' fotografija';image.loading='lazy';frame.append(image);}return frame;};
          if(field.status!=='added')values.append(valueBox('Trenutno',field.before,field.before_preview));
          if(field.status==='changed'){const arrow=document.createElement('span');arrow.className='restore-arrow';arrow.textContent='→';arrow.setAttribute('aria-label','se spremeni v');values.append(arrow);}
          if(field.status!=='removed')values.append(valueBox('Iz kopije',field.after,field.after_preview));
          line.append(values);card.append(line);
        }
        entries.push(card);box.append(card);
      }
      if(entries.length>10){let expanded=false;const expand=button(box,'Razširi — še '+(entries.length-10)+' sprememb',()=>{expanded=!expanded;entries.forEach((card,index)=>{card.hidden=!expanded&&index>=10;});expand.textContent=expanded?'Prikaži le prvih 10':'Razširi — še '+(entries.length-10)+' sprememb';expand.setAttribute('aria-expanded',String(expanded));},'quiet-button');expand.setAttribute('aria-expanded','false');}
      button(box,'Prekliči',()=>finish(false),'quiet-button');button(box,'Naprej na predogled obnovitve',()=>finish(true));
    });
  }
  async function downloadOverwritten(result,panel){
    for(const warning of result.warnings||[])paragraph(panel,'Opozorilo: '+warning);
    const heading=document.createElement('h3');heading.textContent='STARA POVOŽENA RAZLIČICA';
    const timestamp=new Date(result.overwritten_at).toLocaleString('sl-SI',{timeZone:'Europe/Ljubljana'});paragraph(panel,'Stanje pred obnovitvijo: '+timestamp);panel.append(heading);
    const link=document.createElement('a');link.href=result.overwritten_backup_url;link.download=result.overwritten_filename;link.textContent='Prenesi '+result.overwritten_filename;link.className='text-link';panel.append(link);
    try{
      const response=await fetch(result.overwritten_backup_url);if(!response.ok)throw new Error('Prenos ni uspel.');
      const blob=await response.blob(),url=URL.createObjectURL(blob),download=document.createElement('a');download.href=url;download.download=result.overwritten_filename;download.hidden=true;document.body.append(download);download.click();download.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);
      paragraph(panel,'Samodejni prenos stare različice je sprožen. Povezavo lahko uporabiš tudi za ponovni prenos.');
    }catch{paragraph(panel,'Drevo je obnovljeno. Za prenos stare različice uporabi zgornjo povezavo.');}
    const open=document.createElement('a');open.href=result.location;open.className='text-link';open.textContent='Odpri obnovljeno drevo';panel.append(document.createElement('br'),open);
  }
  document.addEventListener('submit',async event=>{
    const form=event.target;if(!form.matches('[data-restore-archive]'))return;event.preventDefault();
    if(form.dataset.busy==='true')return;form.dataset.busy='true';const submit=form.querySelector('button');submit.disabled=true;
    const status=form.querySelector('[role=status]');status.textContent='Preverjanje kopije …';
    try{
      const response=await fetch(root()+'/restore/preview',{method:'POST',body:new FormData(form)});const data=await response.json();if(!response.ok)throw new Error(data.error);
      const cancel=async()=>{await fetch(root()+'/restore/cancel',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:data.token})});status.textContent='Obnovitev preklicana.';};
      if(!await compareRestore(data)){await cancel();return;}
      const yes=await dialog('Obnovi drevo '+data.tree,(box,finish)=>{paragraph(box,'Trenutno drevo bo nadomeščeno: '+data.counts.people+' oseb, '+data.counts.connections+' povezav, '+data.counts.media+' gradiv. Ob uveljavitvi se trenutno stanje samodejno izvozi kot STARA POVOŽENA RAZLIČICA z datumom. Obnovitve ni mogoče razveljaviti.');const link=document.createElement('a');link.href=root()+'/backup';link.textContent='Prenesi trenutno kopijo že zdaj';link.className='text-link';link.download='';box.append(link);button(box,'Prekliči',()=>finish(false),'quiet-button');button(box,'Potrdi obnovitev drevesa '+data.tree,()=>finish(true),'tree-delete-submit');});
      if(!yes){await cancel();return;}
      status.textContent='Izvoz stare različice in obnovitev …';
      const saved=await fetch(root()+'/restore',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:data.token,expected:data.expected,confirm:true})});const result=await saved.json();if(!saved.ok)throw new Error(result.error);
      history.length=0;document.body.dataset.generation=result.generation;invalidated=false;document.querySelector('[data-expired]')?.remove();update();
      form.hidden=true;const panel=document.createElement('section');panel.className='restore-result';panel.dataset.restoreResult='';paragraph(panel,'Drevo je uspešno obnovljeno.');form.parentElement.append(panel);await downloadOverwritten(result,panel);
    }catch(error){status.textContent=error.message;}finally{form.dataset.busy='false';submit.disabled=false;}
  });
  setInterval(async()=>{if(!epoch()||document.hidden)return;try{const response=await originalFetch(root()+'/generation');if(response.ok&&(await response.json()).generation!==epoch())expire();}catch{}},5000);
  document.addEventListener('click',async event=>{
    const link=event.target.closest('a');if(!link||new URL(link.href,location.href).pathname!==root()+'/backup')return;
    event.preventDefault();
    try{const response=await fetch(link.href);if(!response.ok){const data=await response.json();throw new Error(data.error);}
      const count=Number(response.headers.get('X-Backup-Missing-Files')||0);
      if(count)alert('Opozorilo: manjka '+count+' datotek gradiva. Kopija vsebuje vse dostopne podatke in datoteke ter poročilo o manjkajočem gradivu.');
      const url=URL.createObjectURL(await response.blob()),download=document.createElement('a');download.href=url;download.download=decodeURIComponent(response.headers.get('X-Backup-Filename')||'kopija-rodovnika.zip');download.click();setTimeout(()=>URL.revokeObjectURL(url),60000);
    }catch(error){alert(error.message);}
  });
  window.RodWorkspace={refresh,add,history,showHistory,flashSaved};update();
})();
