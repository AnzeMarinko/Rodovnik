// Keep interaction state scoped to this tree and browser tab.
const viewport = document.querySelector('[data-tree-viewport]');
if (viewport) {
  const scene = viewport.querySelector('[data-tree-scene]');
  const label = document.querySelector('[data-zoom-label]');
  const focus = scene.querySelector(`[data-person="${viewport.dataset.focus}"]`);
  let scale = 1, x = 0, y = 0, drag = null, moved = false;
  // Mouse previews stay independent of selection, touch navigation and graph zoom.
  const preview=viewport.querySelector('[data-person-hover]');
  const mousePreview=window.matchMedia('(hover: hover) and (pointer: fine)');
  const hidePreview=()=>{preview.hidden=true;preview.replaceChildren();};
  viewport.addEventListener('pointermove',(event)=>{
    const node=event.target.closest('.person-node');
    if(!mousePreview.matches||event.pointerType!=='mouse'||drag||!node){hidePreview();return;}
    if(preview.dataset.person!==node.dataset.person||preview.hidden){
      const template=viewport.querySelector(`[data-hover-person="${node.dataset.person}"]`);
      preview.replaceChildren(template.content.cloneNode(true));preview.dataset.person=node.dataset.person;preview.hidden=false;
    }
    const width=preview.offsetWidth,height=preview.offsetHeight;
    const left=event.clientX+16+width>innerWidth-12?event.clientX-width-16:event.clientX+16;
    preview.style.left=Math.max(12,left)+'px';
    preview.style.top=Math.max(12,Math.min(event.clientY+16,innerHeight-height-12))+'px';
  });
  viewport.addEventListener('pointerleave',hidePreview);
  viewport.addEventListener('pointerdown',hidePreview);
  viewport.addEventListener('wheel',hidePreview,{passive:true});
  viewport.addEventListener('keydown',hidePreview);
  const key = 'tree-view:' + viewport.dataset.tree;
  function draw() {
    scene.style.transform = `translate(${x}px, ${y}px) scale(${scale})`;
    label.textContent = Math.round(scale * 100) + ' %';
    const detailLevel=scale < .35 ? 'initials' : scale < .7 ? 'text' : 'full';
    scene.dataset.detailLevel=detailLevel;
    scene.querySelectorAll('.marriage-date-label').forEach((date)=>{
      date.textContent=detailLevel==='full' ? date.dataset.fullDate : date.dataset.yearDate;
      const preferredSize=detailLevel==='text' ? 16 : 10;
      date.style.fontSize=preferredSize+'px';
      const measured=date.getComputedTextLength();
      const available=Number(date.dataset.maxWidth);
      if(measured>available) date.style.fontSize=Math.max(6,preferredSize*available/measured)+'px';
    });
    scene.querySelectorAll('.person-node').forEach((node)=>{
      const name=node.querySelector('.node-name');
      name.setAttribute('x',Number(node.dataset.x)+(detailLevel==='full'?48:12));
      name.setAttribute('y',Number(node.dataset.y)+(detailLevel==='text'?28:25));
      if(detailLevel==='text') {
        if(!name.dataset.textName) {
          let text=name.dataset.fullName;
          name.textContent=text;
          while(name.getComputedTextLength()>166 && text.length>1) {
            text=text.slice(0,-1);name.textContent=text+'…';
          }
          name.dataset.textName=name.textContent;
        } else name.textContent=name.dataset.textName;
      } else name.textContent=name.dataset.defaultName;
    });
    scene.querySelectorAll('[data-profile-thumb]').forEach((photo) => {
      photo.style.display=scale < .7 ? 'none' : '';
      if(scale >= .7) {
        const source=scale < 1.8 ? photo.dataset.profileThumb : photo.dataset.profileFull;
        if(photo.getAttribute('href')!==source) photo.setAttribute('href',source);
      }
    });
    try { sessionStorage.setItem(key, JSON.stringify({scale,x,y,focus:viewport.dataset.focus})); } catch { /* Navigation still works without browser storage. */ }
  }
  function zoom(factor, px=viewport.clientWidth/2, py=viewport.clientHeight/2) {
    const next = Math.min(3, Math.max(.08, scale * factor));
    x = px - (px-x) * next/scale; y = py - (py-y) * next/scale;
    scale = next; draw();
  }
  function center() {
    const nx = focus ? Number(focus.dataset.x) + 95 : scene.width.baseVal.value/2;
    const ny = focus ? Number(focus.dataset.y) + 35 : scene.height.baseVal.value/2;
    x = viewport.clientWidth/2 - nx*scale; y = viewport.clientHeight/2 - ny*scale; draw();
  }
  try {
    const saved=JSON.parse(sessionStorage.getItem(key));
    if (saved && Number.isFinite(saved.scale) && Number.isFinite(saved.x) && Number.isFinite(saved.y)) {
      scale=Math.min(3,Math.max(.08,saved.scale));
      if(saved.focus===viewport.dataset.focus) {x=saved.x;y=saved.y;draw();} else center();
    } else center();
  } catch { center(); }
  document.querySelector('[data-zoom-in]').onclick=()=>zoom(1.25);
  document.querySelector('[data-zoom-out]').onclick=()=>zoom(.8);
  document.querySelector('[data-fit-tree]').onclick=()=>{
    scale=Math.min(1.3, Math.max(.08,Math.min((viewport.clientWidth-60)/scene.width.baseVal.value,(viewport.clientHeight-60)/scene.height.baseVal.value)));
    x=(viewport.clientWidth-scene.width.baseVal.value*scale)/2;
    y=(viewport.clientHeight-scene.height.baseVal.value*scale)/2;draw();
  };
  viewport.addEventListener('wheel',(event)=>{
    event.preventDefault();const bounds=viewport.getBoundingClientRect();
    zoom(Math.exp(-event.deltaY*.0015),event.clientX-bounds.left,event.clientY-bounds.top);
  },{passive:false});
  viewport.addEventListener('pointerdown',(event)=>{
    if(event.button!==0) return;
    drag={id:event.pointerId,startX:event.clientX,startY:event.clientY,x,y};moved=false;
  });
  viewport.addEventListener('pointermove',(event)=>{
    if(!drag || drag.id!==event.pointerId) return;
    const dx=event.clientX-drag.startX,dy=event.clientY-drag.startY;
    if(Math.hypot(dx,dy)>5) {
      moved=true;viewport.setPointerCapture(event.pointerId);
      viewport.classList.add('dragging');x=drag.x+dx;y=drag.y+dy;draw();
    }
  });
  const stop=()=>{drag=null;viewport.classList.remove('dragging');};
  viewport.addEventListener('pointerup',stop);viewport.addEventListener('pointercancel',stop);
  viewport.addEventListener('click',(event)=>{if(moved){event.preventDefault();event.stopPropagation();moved=false;}},true);
  viewport.addEventListener('keydown',(event)=>{
    if(event.target!==viewport) return;
    const delta={ArrowUp:[0,70],ArrowDown:[0,-70],ArrowLeft:[70,0],ArrowRight:[-70,0]}[event.key];
    if(delta){event.preventDefault();x+=delta[0];y+=delta[1];draw();}
    if(event.key==='+' || event.key==='=')zoom(1.25);
    if(event.key==='-')zoom(.8);
  });
  window.addEventListener('resize',center);
}
document.querySelectorAll('[data-relative-form]').forEach((form) => {
  const relation = form.querySelector('[data-relation]');
  const existing = form.querySelector('[data-existing]');
  const sex = form.elements.sex;
  const surname = form.elements.surname;
  const parent = form.elements.other_parent;
  const title = document.querySelector('[data-relative-title]');
  const status = form.querySelector('[data-parent-default-status]');
  let sequence = 0;
  let timer;
  function suggestSurname() {
    if (form.elements.surname_manual.value === 'yes') return;
    let value = '';
    if (relation.value === 'parent' && sex.value === 'male') value = form.dataset.focusSurname;
    if (relation.value === 'child') {
      if (form.dataset.focusSex === 'male') value = form.dataset.focusSurname;
      else if (parent.selectedOptions[0]?.dataset.sex === 'male') value = parent.selectedOptions[0].dataset.surname;
    }
    surname.value = value;
  }
  async function suggestParent() {
    const version = ++sequence;
    suggestSurname();
    if (relation.value !== 'child' || existing.value) return;
    const params = new URLSearchParams({relation:'child'});
    for (const [key,value] of new FormData(form)) if (key.startsWith('birth_')) params.set(key,value);
    try {
      const response = await fetch(form.dataset.defaultsUrl + '?' + params);
      const result = await response.json();
      if (version !== sequence) return;
      if (!response.ok) {status.textContent=result.error;return;}
      if (form.elements.other_parent_manual.value !== 'yes') parent.value = result.other_parent === null ? '' : String(result.other_parent);
      status.textContent = form.elements.other_parent_manual.value === 'yes'
        ? 'Upoštevana je tvoja ročna izbira drugega starša.'
        : result.other_parent === null ? 'Datumi ne omogočajo enolične izbire. Drugega starša lahko izbereš ročno.'
        : 'Drugi starš je predlagan glede na poroko in datume smrti.';
      suggestSurname();
      if (form.elements.surname_manual.value !== 'yes' && form.elements.other_parent_manual.value !== 'yes') surname.value=result.surname;
    } catch {
      if (version === sequence) status.textContent='Predloga ni bilo mogoče pridobiti. Drugega starša lahko izbereš ročno.';
    }
  }
  function update() {
    ++sequence;
    for (const [selector,visible] of [['[data-spouse-fields]',relation.value==='spouse'],['[data-child-fields]',relation.value==='child'],['[data-parent-fields]',relation.value!=='spouse'],['[data-new-relative]',!existing.value]]) {
      form.querySelectorAll(selector).forEach((group) => {
        group.hidden=!visible;
        group.querySelectorAll('input,textarea,select').forEach((input) => {input.disabled=!visible;});
      });
    }
    refreshDateVisibility(form);
    title.textContent = relation.value === 'child' ? 'Dodaj otroka' : relation.value === 'parent' ? 'Dodaj starše' : form.dataset.focusSex === 'female' ? 'Dodaj moža' : 'Dodaj ženo';
    suggestSurname();
    suggestParent();
  }
  document.querySelectorAll('[data-add-relation]').forEach((button) => {
    button.addEventListener('click', () => {
      if (relation.value !== button.dataset.addRelation) {
        relation.value=button.dataset.addRelation;
        sex.value=relation.value==='parent' ? 'male' : relation.value==='spouse' ? (form.dataset.focusSex==='female' ? 'male' : 'female') : '';
        parent.value='';form.elements.other_parent_manual.value='';
      }
      document.querySelector('[data-relative-editor]').hidden=false;
      document.querySelector('[data-relative-editor]').open=true;
      update();
    });
  });
  surname.addEventListener('input', () => {form.elements.surname_manual.value='yes';});
  parent.addEventListener('change', () => {form.elements.other_parent_manual.value='yes';++sequence;suggestSurname();status.textContent='Upoštevana je tvoja ročna izbira drugega starša.';});
  sex.addEventListener('change',suggestSurname);
  form.addEventListener('input', (event) => {
    if (event.target.name.startsWith('birth_')) {++sequence;clearTimeout(timer);timer=setTimeout(suggestParent,180);}
  });
  form.addEventListener('change', (event) => {
    if (event.target.name.startsWith('birth_')) {clearTimeout(timer);suggestParent();}
  });
  existing.addEventListener('change',update);
  update();
});
// Opening a marriage from the table reveals its editing section.
if(location.hash.startsWith('#marriage-')) {
 const marriage=document.getElementById(location.hash.slice(1));
 if(marriage){const section=marriage.closest('details');if(section)section.open=true;marriage.scrollIntoView({block:'nearest'});}
}
