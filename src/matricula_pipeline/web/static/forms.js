document.querySelectorAll("[data-extra-editor]").forEach((editor) => {
  editor.addEventListener("click", (event) => {
    const target = event.target;
    if (!(target instanceof Element)) return;
    if (target.closest("[data-add-extra]")) {
      const template = editor.querySelector("[data-extra-template]");
      if (template instanceof HTMLTemplateElement) {
        const row = template.content.cloneNode(true);
        editor.querySelector("[data-extra-list]").appendChild(row);
        editor.querySelector("[data-extra-list]").lastElementChild.querySelector("input").focus();
      }
    }
    if (target.closest("[data-remove-extra]")) {
      target.closest("[data-extra-row]").remove();
      editor.dispatchEvent(new CustomEvent("extra-removed", {bubbles:true}));
    }
  });
});

// Group visibility and disabled state must agree, including after relative-form changes.
function refreshDateVisibility(root = document) {
  root.querySelectorAll('[data-date-editor]').forEach((editor) => {
    const qualifier = editor.querySelector('[data-date-qualifier]');
    const end = editor.querySelector('[data-date-end]');
    const show = qualifier.value === 'range';
    end.hidden = !show;
    end.querySelectorAll('input').forEach((input) => {
      input.disabled = !show || Boolean(editor.closest('[hidden]'));
    });
  });
}
function refreshDivorceVisibility(root = document) {
  root.querySelectorAll('form').forEach((form) => {
    const select = form.elements.divorced;
    const fields = form.querySelector('[data-divorce-fields]');
    if (!select || !fields) return;
    fields.hidden = select.value !== 'true';
    fields.querySelectorAll('input,select').forEach((input) => {input.disabled = fields.hidden;});
  });
  refreshDateVisibility(root);
}
document.querySelectorAll('[data-date-qualifier]').forEach((select) => {
  select.addEventListener('change', () => refreshDateVisibility());
});
document.querySelectorAll('[name=divorced]').forEach((select) => {
  select.addEventListener('change', () => refreshDivorceVisibility());
});
refreshDivorceVisibility();

// Each field has its own queue; unrelated fields never share stale record snapshots.
document.querySelectorAll('form[data-autosave], form[data-record-autosave]').forEach((form) => {
  const endpoint = form.dataset.autosave || form.dataset.recordAutosave;
  const stateNode = form.querySelector('[data-snapshot]');
  const state = stateNode ? JSON.parse(stateNode.textContent) : {};
  const queues = {};
  const generations = {};
  const resolving = new Set();
  const active = new Set();
  const status = form.querySelector('[data-save-status]');
  const failures = new Map();
  const showSaved = () => {status.textContent=failures.size ? [...failures.values()].join(' · ') : active.size ? 'Shranjujem …' : 'Shranjeno';};
  form.querySelectorAll('[data-original]').forEach((input) => { state[input.name] = JSON.parse(input.dataset.original); });
  const display = (value) => {
    if (value === null) return 'Neuvedeno';
    if (typeof value === 'boolean') return value ? 'Da' : 'Ne';
    if (Array.isArray(value)) return value.map((item) => typeof item === 'string' ? item : item.label + ': ' + item.value).join('\n');
    if (typeof value === 'object') {
      const part = (p) => p ? [p.day,p.month,p.year].filter((x) => x !== null).join('.') : '';
      return ({exact:'',about:'Okoli ',before:'Pred ',after:'Po ',range:''}[value.qualifier] || '') + part(value.start) + (value.end ? '–' + part(value.end) : '');
    }
    return value;
  };
  function read(field) {
    if (field === 'name_variants') return form.elements.name_variants.value.split('\n').map((x) => x.trim()).filter(Boolean);
    if (field === 'extra_fields') return [...form.querySelectorAll('[data-extra-row]')].map((row) => ({label:row.querySelector('[name=extra_label]').value.trim(), value:row.querySelector('[name=extra_value]').value.trim()})).filter((row) => row.label || row.value);
    if (field === 'date' || field === 'divorce_date') {
      const part = (prefix) => {
        const result = {};
        for (const key of ['year','month','day']) {
          const text = form.elements[prefix + key].value.trim();
          if (text && !/^\d+$/.test(text)) throw new Error('Datum vnesi s celimi številkami.');
          result[key] = text ? Number(text) : null;
        }
        return result;
      };
      const prefix = field === 'divorce_date' ? 'divorce_date_' : 'date_';
      const qualifier = form.elements[prefix + 'qualifier'].value;
      const start = part(prefix);
      if (!start.year && !start.month && !start.day && qualifier === 'exact') return null;
      return {qualifier,start,end:qualifier === 'range' ? part(prefix + 'end_') : null};
    }
    if (field === 'divorced') return form.elements[field].value === 'true';
    return form.elements[field].value.trim();
  }
  function assign(field,value) {
    if (field === 'name_variants') form.elements.name_variants.value = value.join('\n');
    else if (field === 'date' || field === 'divorce_date') {
      const prefix = field === 'divorce_date' ? 'divorce_date_' : 'date_';
      form.elements[prefix + 'qualifier'].value = value ? value.qualifier : 'exact';
      for (const [part,suffix] of [['start',''],['end','end_']]) {
        for (const key of ['year','month','day']) form.elements[prefix+suffix+key].value = value && value[part] ? (value[part][key] ?? '') : '';
      }
      form.elements[prefix + 'qualifier'].dispatchEvent(new Event('change'));
    } else if (field === 'extra_fields') {
      const editor=form.querySelector('[data-extra-editor]');
      const list=editor.querySelector('[data-extra-list]');list.replaceChildren();
      for (const item of value) {
        const fragment=editor.querySelector('[data-extra-template]').content.cloneNode(true);
        fragment.querySelector('[name=extra_label]').value=item.label;
        fragment.querySelector('[name=extra_value]').value=item.value;list.append(fragment);
      }
    } else {
      form.elements[field].value = String(value ?? '');
      if (field === 'divorced') refreshDivorceVisibility();
    }
  }
  function resolve(field,expected,current,proposed) {
    return new Promise((done) => {
      const dialog=document.createElement('dialog');dialog.className='conflict-dialog';
      const title=document.createElement('h2');title.textContent='Razreši konflikt';dialog.append(title);
      for (const [label,value] of [['Ob začetku urejanja',expected],['Trenutno shranjeno',current],['Tvoj predlog',proposed]]) {
        const text=document.createElement('p');text.style.whiteSpace='pre-wrap';text.textContent=label+': '+display(value);dialog.append(text);
      }
      const finish=(value)=>{dialog.close();dialog.remove();done(value);};
      for (const [text,choice] of [
        ['Ohrani trenutno vrednost',{keep:true,value:current}],
        ['Uporabi moj predlog',{value:proposed}],
        ['Ročno uskladi v obrazcu',{manual:true}]
      ]) {
        const button=document.createElement('button');button.type='button';button.textContent=text;button.onclick=()=>finish(choice);dialog.append(button);
      }
      dialog.addEventListener('cancel',(event)=>{event.preventDefault();finish({cancel:true});});document.body.append(dialog);dialog.showModal();
    });
  }
  const canonical=(value)=>Array.isArray(value)?value.map(canonical):value&&typeof value==='object'?Object.fromEntries(Object.keys(value).sort().map(key=>[key,canonical(value[key])])):value;
  const sameValue=(left,right)=>JSON.stringify(canonical(left))===JSON.stringify(canonical(right));
  async function save(field,proposed) {
    if (sameValue(proposed,state[field])) return;
    active.add(field);showSaved();
    let expected=state[field];
    while (true) {
      const response=await fetch(endpoint,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({field,expected,value:proposed})});
      const result=await response.json();
      if(result.expired)throw new Error(result.error);
      if (response.status===409) {
        status.textContent='Konflikt';
        resolving.add(field);
        const choice=await resolve(field,expected,result.current,proposed);
        resolving.delete(field);
        if (choice.cancel) {generations[field]=(generations[field] || 0)+1;active.delete(field);failures.set(field,'Ni shranjeno: konflikt ni razrešen.');showSaved();return;}
        expected=result.current;
        if (choice.manual) {generations[field]=(generations[field] || 0)+1;active.delete(field);state[field]=result.current;failures.set(field,'Ročno uskladi podatek v obrazcu in ga ponovno shrani.');showSaved();return;}
        if (choice.keep) {generations[field]=(generations[field] || 0)+1;active.delete(field);state[field]=result.current;assign(field,result.current);failures.delete(field);showSaved();return;}
        proposed=choice.value;continue;
      }
      if (!response.ok) throw new Error(result.error || 'Shranjevanje ni uspelo.');
      state[field]=result.value;
      if (sameValue(read(field),proposed)) assign(field,result.value);
      const hidden=form.elements._snapshot;if(hidden) hidden.value=JSON.stringify(state);
      active.delete(field);failures.delete(field);showSaved();
      form.dispatchEvent(new CustomEvent('record-saved',{detail:{field,before:result.before,after:result.value}}));return;
    }
  }
  function schedule(input) {
    let field=input.name;
    if (field==='extra_label' || field==='extra_value') field='extra_fields';
    if (field.startsWith('date_') && ('date' in state)) field='date';
    if (field.startsWith('divorce_date_') && ('divorce_date' in state)) field='divorce_date';
    if (!(field in state) || resolving.has(field)) return;
    try {
      const proposed=read(field);
      const generation=(generations[field] || 0)+1;generations[field]=generation;
      queues[field]=(queues[field] || Promise.resolve()).then(()=>generation===generations[field] ? save(field,proposed) : undefined).catch((error)=>{active.delete(field);failures.set(field,'Ni shranjeno: '+error.message);showSaved();});
    } catch (error) {failures.set(field,'Ni shranjeno: '+error.message);showSaved();}
  }
  form.addEventListener('extra-removed',()=>schedule({name:'extra_fields'}));
  form.addEventListener('focusout',(event)=>{if(event.target.name) schedule(event.target);});
  form.addEventListener('change',(event)=>{if(event.target.tagName==='SELECT')schedule(event.target);});
  form.rodSave=async()=>{
    form.querySelectorAll('input:not(:disabled),textarea:not(:disabled),select:not(:disabled)').forEach(schedule);
    await Promise.all(Object.values(queues));
    return failures.size===0&&active.size===0&&resolving.size===0;
  };
  form.addEventListener('submit',async(event)=>{event.preventDefault();if(await form.rodSave())window.RodWorkspace?.flashSaved(form);});
});

// Reusing a source only needs its new associations, not another metadata entry.
document.querySelectorAll('[data-source-entry]').forEach((form) => {
  const choice = form.querySelector('[data-source-choice]');
  const fields = form.querySelector('[data-new-source-fields]');
  if (!choice) return;
  const update = () => {
    fields.hidden = Boolean(choice.value);
    fields.querySelectorAll('input,textarea,select').forEach((input) => {input.disabled = fields.hidden;});
  };
  choice.addEventListener('change', update);
  update();
});

// Keep emblem choices in the currently selected palette color.
if(!window.rodTreeStyleListener){
window.rodTreeStyleListener=true;
document.addEventListener('change',event=>{
  if(!event.target.matches('.tree-style-picker input[name="color"]'))return;
  const picker=event.target.closest('.tree-style-picker');
  for(const icon of picker.querySelectorAll('.tree-emblem')){
    for(const name of [...icon.classList])if(name.startsWith('tree-color-'))icon.classList.remove(name);
    icon.classList.add('tree-color-'+event.target.value);
  }
});

}
